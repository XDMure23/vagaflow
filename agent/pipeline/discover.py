"""FIND phase: public ATS boards, LinkedIn and hiring posts."""

from __future__ import annotations

from typing import Callable, Optional

from rich.console import Console

from agent.browser import hiring_posts, search
from agent.browser.session import LoggedOutError
from agent.config import Settings
from agent.db import Database
from agent.discovery.ats_feeds import fetch_board, infer_boards
from agent.discovery.brave import discover_brave
from agent.discovery.employers import load_registry
from agent.discovery.jsonld import browser_description, fetch_jobposting

console = Console()


def discover(
    session,
    settings: Settings,
    db: Database,
    should_stop: Optional[Callable[[], bool]] = None,
    progress: Optional[Callable[[str], None]] = None,
) -> dict:
    sc = settings.search
    known = db.known_job_ids()
    collected: dict[str, dict] = {}

    def _stop() -> bool:
        return bool(should_stop and should_stop())

    def _guard() -> None:
        if session is not None and session.logged_out():
            raise LoggedOutError(
                "LinkedIn session ended mid-run (logged out / auth wall). "
                "Re-run `linkedin-apply login`, then try again.")

    stopped = False
    new_count = seen_count = 0
    ats_checked = ats_failed = 0
    jsonld_hits = browser_hits = 0
    ats_results: dict[str, int] = {}
    ats_errors: dict[str, str] = {}
    try:
        board_sources = {provider: boards.copy() for provider, boards in sc.ats_boards.items()}
        if sc.use_employer_registry:
            from agent.config import PROJECT_ROOT

            for provider, boards in load_registry(PROJECT_ROOT / "employers.yaml").items():
                for board, company in boards.items():
                    board_sources.setdefault(provider, {}).setdefault(board, company)
        if sc.auto_discover_ats_boards:
            for provider, boards in infer_boards(db.all_jobs()).items():
                for board, company in boards.items():
                    board_sources.setdefault(provider, {}).setdefault(board, company)
        for provider, names in sc.ats_excluded_boards.items():
            for board in names:
                board_sources.get(provider, {}).pop(board, None)
        for provider, boards in board_sources.items():
            for board, company in boards.items():
                if _stop():
                    stopped = True
                    break
                msg = f"Searching {provider} board: {company}"
                console.log(msg)
                if progress:
                    progress(msg)
                source_name = f"{provider}/{board}"
                ats_checked += 1
                try:
                    board_jobs = fetch_board(provider, board, company, sc)
                    ats_results[source_name] = len(board_jobs)
                    for job in board_jobs:
                        collected.setdefault(job["job_id"], job)
                except (OSError, ValueError, TypeError) as exc:
                    ats_failed += 1
                    ats_errors[source_name] = str(exc)
                    console.log(f"[yellow]{provider}/{board} search failed: {exc}[/]")
            if stopped:
                break

        if sc.brave_enabled and not stopped:
            try:
                for job in discover_brave(sc, settings.brave_api_key):
                    collected.setdefault(job["job_id"], job)
            except (OSError, ValueError, TypeError) as exc:
                ats_errors["brave"] = str(exc)
                console.log(f"[yellow]Brave discovery failed: {exc}[/]")

        for title in (sc.titles if sc.linkedin_enabled and not stopped else []):
            if _stop():
                stopped = True
                break
            for location in sc.locations:
                if _stop():
                    stopped = True
                    break
                _guard()
                msg = f"Searching LinkedIn: {title} in {location}"
                console.log(msg)
                if progress:
                    progress(msg)
                try:
                    for job in search.scrape_search(
                        session, settings, title, location, should_stop=should_stop,
                    ):
                        collected.setdefault(job["job_id"], job)
                except Exception as exc:
                    console.log(f"[yellow]search failed for {title}/{location}: {exc}[/]")

            if not stopped and settings.enable_hiring_posts:
                _guard()
                console.log(f"Scanning hiring posts for: '{title}'")
                try:
                    for post in hiring_posts.scrape_hiring_posts(
                        session, settings, title, should_stop=should_stop,
                    ):
                        collected.setdefault(post["job_id"], post)
                except Exception as exc:
                    console.log(f"[yellow]hiring-post scan failed for {title}: {exc}[/]")

        # Fetch descriptions for new search jobs AND for previously-known jobs whose
        # description fetch failed before (so a transient failure isn't permanent).
        # Hiring posts already carry their text, so they're never re-fetched here.
        # Skip jobs that are already scored — apply opens the job page anyway, and
        # re-fetching dozens of stale empty descriptions blocks scheduled runs for hours.
        missing_desc = db.job_ids_missing_description()
        already_scored = db.scored_job_ids()
        desc_fetches = 0
        desc_cap = max(20, settings.search.max_jobs_per_search)
        for jid, job in collected.items():
            if _stop():
                stopped = True
                break
            if job.get("description"):
                continue
            if jid in known and jid not in missing_desc:
                continue
            if jid in already_scored:
                continue
            if desc_fetches >= desc_cap:
                console.log(
                    f"[yellow]Description fetch cap ({desc_cap}) reached; "
                    "skipping remaining jobs this run.[/]"
                )
                break
            _guard()
            label = job.get("title") or jid
            msg = f"Fetching description: {label}"
            console.log(msg)
            if progress:
                progress(msg)
            if job.get("source") == "search":
                search.fetch_description(session, settings, job)
                browser_hits += bool(job.get("description"))
            else:
                try:
                    structured = fetch_jobposting(job.get("url", ""), expected_title=label)
                except (OSError, ValueError, TypeError):
                    structured = None
                if structured:
                    job["description"] = structured["description"]
                    jsonld_hits += 1
                else:
                    job["description"] = browser_description(session, job)
                    browser_hits += bool(job["description"])
            desc_fetches += 1
    finally:
        # Persist whatever we collected, even on an early stop or logout (partial).
        new_count, seen_count = db.upsert_discovered(collected.values())
        db.log_run("discover", discovered=new_count,
                   notes=f"{len(collected)} seen, {seen_count} known; "
                         f"ATS {ats_checked - ats_failed}/{ats_checked} boards succeeded"
                         f"; descriptions JSON-LD {jsonld_hits}, browser {browser_hits}"
                         + (", stopped early" if stopped else ""))

    console.log(
        f"Discovered {len(collected)} jobs ({new_count} new, {seen_count} already known)."
        + (" (stopped early)" if stopped else ""))
    return {
        "total": len(collected), "new": new_count, "seen": seen_count,
        "stopped": stopped, "ats_checked": ats_checked, "ats_failed": ats_failed,
        "ats_results": ats_results, "ats_errors": ats_errors,
        "jsonld_hits": jsonld_hits, "browser_hits": browser_hits,
    }
