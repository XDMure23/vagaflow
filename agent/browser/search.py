"""Build LinkedIn job-search URLs, paginate, and scrape job cards.

LinkedIn's DOM changes often; selectors are written defensively with fallbacks
and centralised here so they are easy to update.
"""

from __future__ import annotations

import re
import time
import unicodedata
from urllib.parse import urlencode

from typing import Callable, Optional

from agent.browser.finders import human_delay
from agent.config import SearchConfig, Settings

BASE = "https://www.linkedin.com/jobs/search/"

_EXP_MAP = {
    "internship": "1",
    "entry": "2",
    "associate": "3",
    "mid-senior": "4",
    "director": "5",
    "executive": "6",
}
_DATE_MAP = {
    "past-24h": "r86400",
    "past-week": "r604800",
    "past-month": "r2592000",
    "any": "",
}


def build_url(title: str, location: str, sc: SearchConfig) -> str:
    params: dict[str, str] = {"keywords": _keywords(title, sc), "location": location}
    nationwide_remote = _nationwide_remote_search(location, sc)
    if not nationwide_remote and sc.required_city.casefold() == 'são paulo':
        # Radius zero can return recommendations instead of search results.
        # City ID observed by selecting São Paulo, São Paulo, Brasil in LinkedIn.
        # Enforce exact city on cards to exclude nearby municipalities.
        params['geoId'] = '104746682'
        params.pop('location', None)

    exp = [_EXP_MAP[e] for e in sc.experience_levels if e in _EXP_MAP]
    if exp:
        params["f_E"] = ",".join(exp)

    tpr = _DATE_MAP.get(sc.date_posted, "")
    if tpr:
        params["f_TPR"] = tpr

    wt = []
    if nationwide_remote:
        wt.append("2")
    else:
        if sc.on_site:
            wt.append("1")
        if sc.remote and not _has_nationwide_remote_search(sc):
            wt.append("2")
        if sc.hybrid:
            wt.append("3")
    if wt:
        params["f_WT"] = ",".join(wt)

    if sc.easy_apply_only:
        params["f_AL"] = "true"

    params["sortBy"] = "DD"  # most recent
    return f"{BASE}?{urlencode(params)}"


def _keywords(title: str, sc: SearchConfig) -> str:
    return f"{title} {sc.keywords}".strip() if sc.keywords else title


def matches_required_city(location: str, required_city: str) -> bool:
    if not required_city:
        return True

    def normalize(value: str) -> str:
        return " ".join("".join(
            c for c in unicodedata.normalize("NFKD", value.casefold())
            if not unicodedata.combining(c)
        ).split())

    city = re.split(r"[,|(]", location, maxsplit=1)[0].strip()
    return bool(city) and normalize(city) == normalize(required_city)


def is_remote_location(location: str) -> bool:
    return bool(re.search(r"\b(?:remoto|remota|remote)\b", location, flags=re.IGNORECASE))


def _nationwide_remote_search(location: str, sc: SearchConfig) -> bool:
    return sc.remote and location.strip().casefold() in {"brasil", "brazil"}


def _has_nationwide_remote_search(sc: SearchConfig) -> bool:
    return any(_nationwide_remote_search(location, sc) for location in sc.locations)


def matches_search_scope(job_location: str, search_location: str, sc: SearchConfig) -> bool:
    """Keep city-based on-site jobs and Brazil-wide remote jobs in separate searches."""
    if _nationwide_remote_search(search_location, sc):
        return is_remote_location(job_location) and matches_target_location(job_location, sc)
    if not matches_required_city(job_location, sc.required_city):
        return False
    if is_remote_location(job_location):
        return sc.remote and not _has_nationwide_remote_search(sc)
    return True


def matches_target_location(job_location: str, sc: SearchConfig) -> bool:
    """Final location gate before an application, independent of search source."""
    if is_remote_location(job_location):
        if not sc.remote:
            return False
        if not sc.required_city:
            return True
        return bool(re.search(r"\b(?:brasil|brazil)\b", job_location, re.IGNORECASE)
                    or matches_required_city(job_location, sc.required_city))
    return matches_required_city(job_location, sc.required_city)


def _job_id_from_url(url: str) -> str:
    m = re.search(r"/jobs/view/(\d+)", url) or re.search(r"currentJobId=(\d+)", url)
    return m.group(1) if m else url


def _semantic_card_fields(card_text: str) -> tuple[str, str, str]:
    """Read LinkedIn's newer search card, which has a button instead of a link."""
    lines = [line.strip() for line in card_text.splitlines() if line.strip()]
    if lines and (lines[0].startswith("Selecionada,") or
                  re.search(r"\(vaga verificada\)$", lines[0], re.IGNORECASE)):
        lines.pop(0)
    return tuple((lines + ["", "", ""])[:3])


def scrape_search(
    session,
    settings: Settings,
    title: str,
    location: str,
    should_stop: Optional[Callable[[], bool]] = None,
) -> list[dict]:
    """Scrape one (title, location) search. Returns a list of job dicts."""
    def _stop() -> bool:
        return bool(should_stop and should_stop())

    sc = settings.search
    page = session.page
    url = build_url(title, location, sc)
    if hasattr(session, "navigate"):
        session.navigate(url, progress=getattr(session, "_progress", None))
    else:
        page.goto(url, wait_until="domcontentloaded")
        human_delay(settings.min_delay_ms, settings.max_delay_ms)

    found: dict[str, dict] = {}
    seen: set[str] = set()
    target = sc.max_jobs_per_search
    stagnant = 0
    pages = 1

    while len(found) < target:
        if _stop():
            break
        previous_count = len(seen)
        cards = page.locator(
            "div.job-card-container, li.jobs-search-results__list-item, "
            "[role='button'][componentkey^='job-card-component-ref-']"
        )
        count = cards.count()
        for i in range(count):
            if _stop():
                break
            try:
                card = cards.nth(i)
                component_key = card.get_attribute("componentkey") or ""
                if component_key.startswith("job-card-component-ref-"):
                    job_id = component_key.removeprefix("job-card-component-ref-")
                    if job_id in seen:
                        continue
                    seen.add(job_id)
                    title_txt, company, loc = _semantic_card_fields(card.inner_text())
                    if not title_txt or not company or not matches_search_scope(loc, location, sc):
                        continue
                    found[job_id] = {
                        "job_id": job_id,
                        "title": title_txt,
                        "company": company,
                        "location": loc,
                        "url": f"https://www.linkedin.com/jobs/view/{job_id}/",
                        "source": "search",
                    }
                    continue
                link = card.locator("a.job-card-container__link, a.job-card-list__title").first
                href = link.get_attribute("href") or ""
                if not href:
                    continue
                if href.startswith("/"):
                    href = "https://www.linkedin.com" + href
                job_id = _job_id_from_url(href)
                if job_id in seen:
                    continue
                seen.add(job_id)
                title_txt = (link.inner_text() or "").strip().split("\n")[0]
                company = _safe(card, "span.job-card-container__primary-description, "
                                     "div.artdeco-entity-lockup__subtitle")
                loc = _safe(card, "li.job-card-container__metadata-item, "
                                  "div.artdeco-entity-lockup__caption")
                if not matches_search_scope(loc, location, sc):
                    continue
                found[job_id] = {
                    "job_id": job_id,
                    "title": title_txt,
                    "company": company,
                    "location": loc,
                    "url": href.split("?")[0],
                    "source": "search",
                }
            except Exception:
                continue

        if _stop():
            break
        stagnant = stagnant + 1 if len(seen) == previous_count else 0
        if stagnant < 3:
            _scroll_list(page)
            page.wait_for_timeout(800)
            continue
        if pages >= 8 or not _go_next_page(page, settings):
            break
        pages += 1
        stagnant = 0

    return list(found.values())[:target]


_DESC_SELECTORS = (
    "div.jobs-description__content",
    "article.jobs-description__container",
    "div#job-details",
    "div.jobs-box__html-content",
    "div.show-more-less-html__markup",
    "section.description",
)

# The "...more" control that expands the truncated description. These are all
# BUTTONS / aria-labelled controls on purpose: the description body itself often
# contains real "Learn more" anchors (e.g. to the company site), and clicking one
# of those would navigate us away from the job. Never match plain <a> "more".
_EXPAND_SELECTORS = (
    "button[aria-label='Click to see more description']",
    "button[aria-label*='see more description' i]",
    "button[aria-label*='see more' i]",
    "button.jobs-description__footer-button",
    "button.show-more-less-html__button--more",
    "button.show-more-less-html__button:has-text('more')",
    "button:has-text('Show more')",
    "button:has-text('See more')",
)


def _expand_description(page) -> bool:
    """Click the description's expand ('...more') button if present. Returns True
    if something was clicked. Scoped to real buttons so we never follow a
    'Learn more' link inside the description text."""
    for sel in _EXPAND_SELECTORS:
        try:
            loc = page.locator(sel).first
            if loc.count() == 0 or not loc.is_visible():
                continue
            loc.click(timeout=1500)
            return True
        except Exception:
            continue
    return False


def fetch_description(session, settings: Settings, job: dict) -> dict:
    """Open a job's detail page and capture the FULL description + apply type.

    We always click the '...more' expander first so the stored description is the
    complete text, not LinkedIn's truncated preview."""
    page = session.page
    try:
        if hasattr(session, "navigate"):
            session.navigate(job["url"], progress=getattr(session, "_progress", None))
        else:
            page.goto(job["url"], wait_until="domcontentloaded")
            human_delay(settings.min_delay_ms, settings.max_delay_ms)
        # Never attach a description to a card until the visible header agrees.
        def canonical(text):
            return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', text).casefold()).strip()

        deadline = time.monotonic() + 12
        identity_ok = False
        while time.monotonic() < deadline:
            try:
                top = canonical(page.locator('main').inner_text(timeout=1500)[:800])
                identity_ok = (canonical(job['title']) in top
                               and canonical(job['company']) in top)
                if identity_ok:
                    break
            except Exception:
                pass
            page.wait_for_timeout(300)
        if not identity_ok:
            job['description'] = ''
            job['notes'] = 'Visible job title/company did not match the search card; not scored.'
            return job
        # The job detail pane renders after the initial DOM; wait for any known
        # description container (best-effort, never fatal).
        try:
            page.locator(", ".join(s + ':visible' for s in _DESC_SELECTORS) +
                         ", h2:visible:has-text('Sobre a vaga'), h2:visible:has-text('About the job')").first.wait_for(
                state="visible", timeout=8000
            )
        except Exception:
            pass

        # Expand the truncated description, then give the DOM a moment to render
        # the full text before we read it.
        expanded = _expand_description(page)
        if expanded:
            try:
                page.wait_for_timeout(400)
            except Exception:
                pass

        desc = ""
        # Prefer the visible job section. Hidden legacy containers can retain
        # text belonging to a previously visited job.
        for name in ("Sobre a vaga", "About the job"):
            try:
                heading = page.get_by_role("heading", name=name, exact=True).first
                if heading.count():
                    parent = heading.locator("..")
                    for _ in range(4):
                        text = (parent.inner_text(timeout=2000) or "").strip()
                        if len(text) > len(name) + 80:
                            desc = text
                            break
                        parent = parent.locator("..")
                if desc:
                    break
            except Exception:
                continue
        if not desc:
            for sel in _DESC_SELECTORS:
                desc = _safe(page, sel + ':visible')
                if desc:
                    break
        job["description"] = desc
        job["apply_type"] = _detect_apply_type(page)
        if not desc:
            job["notes"] = "description container not found (LinkedIn DOM may have changed)"
        elif not expanded:
            job["notes"] = "captured description (no expander found; may be truncated)"
    except Exception as exc:
        job["description"] = ""
        job["notes"] = f"description fetch failed: {exc}"
    return job


def _detect_apply_type(page) -> str:
    """Classify the apply path. Easy Apply is detected by its distinctive button;
    a plain Apply (often opening an external site) is "external"."""
    try:
        if page.locator(
            "button:has-text('Candidatura simplificada'), "
            "button.jobs-apply-button:has-text('Easy Apply'), "
            "button[aria-label*='Easy Apply'], button:has-text('Easy Apply')"
        ).count() > 0:
            return "easy"
        if page.locator(
            "button:text-is('Candidatar-se'), a:text-is('Candidatar-se'), "
            "button.jobs-apply-button, button[aria-label*='Apply'], "
            "a:has-text('Apply'), button:has-text('Apply')"
        ).count() > 0:
            return "external"
    except Exception:
        pass
    return "unknown"


def _safe(scope, selector: str) -> str:
    try:
        loc = scope.locator(selector).first
        if loc.count() == 0:
            return ""
        return (loc.inner_text(timeout=2000) or "").strip()
    except Exception:
        return ""


def _scroll_list(page) -> None:
    try:
        cards = page.locator(
            "div.job-card-container, li.jobs-search-results__list-item, "
            "[role='button'][componentkey^='job-card-component-ref-']"
        )
        if cards.count() and cards.first.evaluate('''e => {
            for (let node=e.parentElement; node; node=node.parentElement) {
                if (node.scrollHeight > node.clientHeight + 30 &&
                    ['auto','scroll'].includes(getComputedStyle(node).overflowY)) {
                    node.scrollTop += Math.max(600,node.clientHeight);
                    return true;
                }
            }
            return false;
        }'''):
            return
    except Exception:
        pass
    for selector in ('div.jobs-search-results-list', 'div.scaffold-layout__list'):
        try:
            pane = page.locator(selector).first
            if pane.count():
                pane.evaluate('e => { e.scrollTop += Math.max(600, e.clientHeight); }')
                return
        except Exception:
            continue
    try:
        page.mouse.wheel(0, 2500)
    except Exception:
        pass


def _go_next_page(page, settings: Settings) -> bool:
    from agent.browser.finders import try_click

    human_delay(settings.min_delay_ms, settings.max_delay_ms)
    if try_click(page, "button[aria-label='View next page'], "
                       "button[aria-label='Ver próxima página'], "
                       "button.artdeco-pagination__button--next, "
                       "button[aria-label='Avançar'], "
                       "button[aria-label='Next'], "
                       "button[aria-label*='Próxima página'], "
                       "button[aria-label*='Próximo'], "
                       "button:text-is('Próxima')"):
        return True
    try:
        current = page.locator("li.artdeco-pagination__indicator--number.active").first
        if current.count():
            following = current.locator('xpath=following-sibling::li[1]//button')
            if following.count():
                following.click(timeout=3000)
                page.wait_for_timeout(1000)
                return True
    except Exception:
        pass
    return False
