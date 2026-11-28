"""APPLY phase: generate docs and submit, honoring SUBMIT_MODE + DRY_RUN."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Optional

from rich.console import Console
from sqlalchemy import select

from agent.browser.job_page import is_linkedin_job_url
from agent.browser.search import matches_target_location
from agent.browser.easy_apply import easy_apply
from agent.browser.external_apply import external_apply
from agent.browser.session import LoggedOutError
from agent.config import Settings, SubmitMode
from agent.db import Database
from agent.llm.provider import LLMClient
from agent.models import Job, Status, TERMINAL_STATUSES
from agent.pipeline.generate import (
    finalize_resume_for_upload,
    generate_documents,
    master_resume_for_upload,
)

console = Console()


def run_apply(
    session,
    settings: Settings,
    db: Database,
    llm: LLMClient | None,
    only_approved: bool = False,
    job_ids: list[str] | None = None,
    regenerate: bool = False,
    skip_generate: bool = False,
    should_stop: Optional[Callable[[], bool]] = None,
    progress: Optional[Callable[[str], None]] = None,
) -> dict:
    selected = list(dict.fromkeys(job_ids or []))
    if selected:
        retried = db.resolve_human_review_for(selected)
        if retried and progress:
            progress(f"Retrying {retried} selected job(s) from human review")
    elif only_approved:
        retried = db.resolve_approved_human_review()
        if retried and progress:
            progress(f"Retrying {retried} approved job(s) from human review")

    candidates = list(db.pending_for_apply())
    if selected:
        wanted = set(selected)
        candidates = [j for j in candidates if j.job_id in wanted]
    elif only_approved:
        candidates = [j for j in candidates if j.approved]
    if not selected and not settings.skip_score_check:
        candidates = [
            j for j in candidates
            if j.approved and j.match_score is not None
            and j.match_score >= settings.match_threshold
        ]

    stats = {"applied": 0, "already_applied": 0, "human_review": 0, "errors": 0, "generated": 0,
             "skipped": 0, "closed": 0, "stopped": False, "targeted": len(selected)}
    submitted = 0

    if not candidates:
        msg = _explain_no_candidates(db, settings, only_approved, selected)
        stats["message"] = msg
        console.log(f"[yellow]{msg}[/]")
        db.log_run("apply", notes=msg)
        return stats

    if progress:
        progress(f"Applying to {len(candidates)} job(s) — watch the Chrome window the tool opened")
    if skip_generate and progress:
        progress("Skipping legacy DOCX drafting; using published or existing resume files")
    if settings.dry_run and progress:
        progress("DRY_RUN is on: forms fill but final submit is skipped")

    try:
        for job in candidates:
            # Stop BEFORE touching the next job so we never submit after a stop.
            if should_stop and should_stop():
                stats["stopped"] = True
                console.log("[yellow]Stop requested - halting before next application.[/]")
                break
            # Abort cleanly if the LinkedIn session ended (don't fail each job).
            if session is not None and session.logged_out():
                raise LoggedOutError(
                    "LinkedIn session ended mid-run (logged out / auth wall). "
                    "Re-run `linkedin-apply login`, then try again.")
            if submitted >= settings.max_applies_per_run:
                console.log(f"Reached MAX_APPLIES_PER_RUN ({settings.max_applies_per_run}).")
                break

            label = f"{job.title} @ {job.company}".strip(" @")
            if progress:
                progress(f"Opening job: {label}")
            _process_one(session, settings, db, llm, job, regenerate, stats,
                         skip_generate=skip_generate, should_stop=should_stop)
            if stats.get("stopped"):
                break
            if stats.pop("_just_submitted", False):
                submitted += 1
    finally:
        notes = [f"{stats['closed']} closed"] if stats["closed"] else []
        if stats["stopped"]:
            notes.append("stopped early")
        db.log_run(
            "apply", applied=stats["applied"], review=stats["human_review"],
            errors=stats["errors"], notes=", ".join(notes))

    return stats


def _process_one(session, settings, db, llm, job, regenerate, stats, *, skip_generate=False,
                 should_stop=None) -> None:
    """Generate (if needed), route, submit, and record outcome for one job."""
    if not matches_target_location(job.location or "", settings.search):
        _park_for_review(db, job, "Location outside required city or not confirmed.", [])
        stats["human_review"] += 1
        return
    if settings.require_job_resume_version and not job.resume_version_id:
        _park_for_review(db, job, "No job-specific LaTeX resume has been published.", [])
        stats["human_review"] += 1
        return
    versioned_upload = None
    if job.resume_version_id:
        from agent.resume.repository import ResumeRepository

        repo = ResumeRepository(
            db, settings.db_file.parent / "resume_repository",
            settings.db_file.parent.parent / "profile" / "ats",
        )
        try:
            versioned_upload = repo.verify_binding(job)
        except (ValueError, FileNotFoundError) as exc:
            _park_for_review(db, job, f"Published resume unavailable: {exc}", [])
            stats["human_review"] += 1
            return
    role_resume = None if versioned_upload else settings.resume_for_role(job.title or "")
    # 1) Reuse already-generated docs (preserving manual edits); else draft now.
    resume_path = str(versioned_upload) if versioned_upload else (job.resume_path or "")
    if role_resume is not None:
        resume_path = str(role_resume)
        db.update(job.job_id, resume_path=resume_path)
    has_docs = bool(resume_path) and Path(resume_path).exists()
    if skip_generate or role_resume is not None or versioned_upload is not None:
        regenerate = False
    elif (not has_docs or regenerate) and llm is not None:
        resume_path, cover_path = generate_documents(settings, llm, job)
        db.update(job.job_id, resume_path=resume_path, cover_letter_path=cover_path,
                  status=Status.generated.value)
        stats["generated"] += 1

    use_master = False if versioned_upload else (
        job.use_master_resume or (skip_generate and not has_docs)
    )
    upload = versioned_upload or role_resume or (
        master_resume_for_upload(settings)
        if use_master
        else _resume_for_upload(settings, resume_path)
    )
    if use_master and upload is None:
        reason = (
            "master resume file not found (scheduled apply skips draft generation)."
            if skip_generate and not job.use_master_resume
            else "use_master_resume set but master resume file not found."
        )
        _park_for_review(db, job, reason, [])
        stats["human_review"] += 1
        console.log(f"[yellow]Human review[/]: {job.title} @ {job.company} - "
                    "master resume missing")
        return

    apply_type = job.apply_type or "unknown"
    job_url = job.url or ""
    linkedin_job = is_linkedin_job_url(job_url)

    if settings.submit_mode == SubmitMode.review:
        _park_for_review(db, job, "review mode: documents drafted, submit manually.", [])
        stats["human_review"] += 1
        return

    # apply_type is detected at discovery time but can be stale/wrong. LinkedIn jobs
    # always try Easy Apply first — many tagged "external" are still Easy Apply.
    def _go_external() -> tuple:
        if settings.submit_mode == SubmitMode.easy_only:
            _park_for_review(
                db, job, "easy_only mode: external application queued for you.", [])
            return "_parked", "", []
        return external_apply(
            session, settings, job.as_row(), settings.intake, llm, upload)

    result = None

    if apply_type == "post":
        result = _go_external()
    elif linkedin_job or apply_type in ("easy", "unknown", "external"):
        result = easy_apply(
            session, settings, job.as_row(), settings.intake, llm, upload,
            should_stop=should_stop)
        if result[0] == "not_easy":
            result = _go_external()
    else:
        result = easy_apply(
            session, settings, job.as_row(), settings.intake, llm, upload,
            should_stop=should_stop)
        if result[0] == "not_easy":
            result = _go_external()

    status, notes, needs_input = result[:3]
    receipt = result[3] if len(result) > 3 else ""

    if status == "stopped":
        stats["stopped"] = True
        console.log("[yellow]Stop requested - halting during application.[/]")
        return

    if status == "_parked":
        stats["human_review"] += 1
        return

    # Job is closed (no longer accepting applications) -> terminal, never retry.
    if status == Status.closed.value:
        db.update(job.job_id, status=Status.closed.value,
                  notes=notes or "No longer accepting applications.")
        stats["closed"] += 1
        console.log(f"[dim]Closed[/]: {job.title} @ {job.company} - "
                    "no longer accepting applications")
        return

    if status == Status.already_applied.value:
        db.record_previous_submission(job.job_id, evidence=notes)
        stats["already_applied"] += 1
        return

    # Record outcome.
    if status == Status.human_review.value:
        _park_for_review(db, job, notes, needs_input)
        stats["human_review"] += 1
        console.log(f"[yellow]Human review[/]: {job.title} @ {job.company} - {notes}")
        return

    if status == Status.applied.value:
        if receipt and db.record_submission(job.job_id, receipt=receipt, notes=notes):
            stats["applied"] += 1
            stats["_just_submitted"] = True
            console.log(f"[green]Applied[/]: {job.title} @ {job.company}")
        else:
            _park_for_review(db, job, "Submission claimed without a verifiable receipt.", [])
            stats["human_review"] += 1
    else:
        db.update(job.job_id, status=status, notes=notes)
        stats["errors"] += 1
        console.log(f"[red]Error[/]: {job.title} @ {job.company} - {notes}")


def _park_for_review(db: Database, job, notes: str, needs_input: list[dict]) -> None:
    """Leave a job in human_review with structured questions, awaiting the user.

    review_resolved is reset to False so the job is skipped on future runs until
    the user resolves it (via `linkedin-apply review` or the sheet)."""
    db.update(
        job.job_id,
        status=Status.human_review.value,
        notes=notes,
        needs_input=json.dumps(needs_input) if needs_input else "",
        review_resolved=False,
    )


def _resume_for_upload(settings: Settings, generated: str) -> Path | None:
    # Render the final upload file from the (possibly edited) generated docx.
    upload = finalize_resume_for_upload(settings, generated)
    if upload is not None:
        return upload
    master = settings.resolve_master_resume()
    return master if master.exists() else None


def _explain_no_candidates(
    db: Database,
    settings: Settings,
    only_approved: bool,
    job_ids: list[str] | None = None,
) -> str:
    if job_ids:
        return (
            f"None of the {len(job_ids)} selected job(s) are eligible "
            "(already applied/skipped/closed, or still blocked in human review)."
        )
    if not only_approved:
        if not settings.skip_score_check:
            return (
                "No jobs passed bulk apply filters (status, approval, "
                "and match score threshold)."
            )
        return "No jobs matched apply filters (status)."
    with db.session() as s:
        approved = list(
            s.execute(select(Job).where(Job.approved.is_(True))).scalars().all()
        )
    terminal = {st.value for st in TERMINAL_STATUSES}
    active = [j for j in approved if j.status not in terminal]
    if not active:
        return "No approved jobs to apply to — approve jobs in the grid first."
    return "No eligible approved jobs right now (check status filters)."
