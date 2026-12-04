"""Read published jobs from official Greenhouse, Lever and Ashby feeds.

Board names are explicitly configured. This module never submits applications
or sends candidate information to a board.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from agent.browser.search import matches_target_location
from agent.config import SearchConfig

MAX_RESPONSE_BYTES = 8 * 1024 * 1024
LEVER_PAGE_SIZE = 50
LEVER_MAX_PAGES = 10
BOARD_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,100}$")
NOISE = {"a", "an", "and", "da", "das", "de", "do", "dos", "e", "em", "for",
         "of", "the", "to", "sr", "senior", "pleno", "sênior"}
ALIASES = {
    "coordinator": "coordenador", "coordenadora": "coordenador",
    "manager": "gerente", "management": "gestao", "gestor": "gerente",
    "it": "ti", "technology": "tecnologia", "information": "informacao",
    "infrastructure": "infraestrutura", "operations": "operacoes",
    "systems": "sistemas", "support": "suporte", "project": "projetos",
    "projects": "projetos", "software": "software",
}
DATE_WINDOWS = {"past-24h": 1, "past-week": 7, "past-month": 30}


class _PlainText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"br", "p", "li", "div", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _plain(value: str) -> str:
    parser = _PlainText()
    parser.feed(unescape(unescape(value or "")))
    return re.sub(r"[ \t]+", " ", "".join(parser.parts)).strip()


def _terms(value: str) -> set[str]:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    normalized = "".join(c for c in normalized if not unicodedata.combining(c))
    words = re.findall(r"[a-z0-9]+", normalized)
    return {ALIASES.get(w, w) for w in words if w not in NOISE}


def matches_title(title: str, targets: list[str]) -> bool:
    """Conservative title gate; the later CV match handles actual requirements."""
    found = _terms(title)
    for target in targets:
        wanted = _terms(target)
        if wanted and len(found & wanted) >= min(2, len(wanted)):
            return True
    return False


def _read_json(url: str) -> dict | list:
    request = Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "VagaFlow/0.1 (read-only public job discovery)",
    })
    with urlopen(request, timeout=15) as response:
        data = response.read(MAX_RESPONSE_BYTES + 1)
    if len(data) > MAX_RESPONSE_BYTES:
        raise ValueError("ATS board response exceeded 8 MB")
    return json.loads(data)


def _endpoint(provider: str, board: str) -> str:
    if not BOARD_PATTERN.fullmatch(board):
        raise ValueError(f"Invalid {provider} board name")
    slug = quote(board, safe="")
    if provider == "greenhouse":
        return f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
    if provider == "lever":
        return f"https://api.lever.co/v0/postings/{slug}?mode=json"
    if provider == "ashby":
        return f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    raise ValueError(f"Unsupported ATS provider: {provider}")


def infer_boards(jobs: list) -> dict[str, dict[str, str]]:
    """Recover public board names from job URLs already saved in the local funnel."""
    found: dict[str, dict[str, str]] = {}
    hosts = {
        "boards.greenhouse.io": "greenhouse", "job-boards.greenhouse.io": "greenhouse",
        "jobs.lever.co": "lever", "jobs.eu.lever.co": "lever",
        "jobs.ashbyhq.com": "ashby",
    }
    for job in jobs:
        parts = urlsplit(getattr(job, "url", "") or "")
        provider = hosts.get((parts.hostname or "").casefold())
        segments = parts.path.strip("/").split("/")
        if (parts.scheme != "https" or not provider or len(segments) < 2
                or not BOARD_PATTERN.fullmatch(segments[0])):
            continue
        if provider == "greenhouse" and segments[1] != "jobs":
            continue
        company = getattr(job, "company", "") or segments[0]
        found.setdefault(provider, {}).setdefault(segments[0], company)
    return found


def _workplace_label(workplace: str) -> str:
    kind = (workplace or "").casefold().replace("-", "")
    if kind == "remote":
        return "Remoto"
    if kind == "hybrid":
        return "Híbrido"
    return ""


def _recent_enough(item: dict, provider: str, date_posted: str) -> bool:
    """Use publication dates when supplied; an absent date remains unknown."""
    days = DATE_WINDOWS.get(date_posted)
    if not days:
        return True
    value = item.get("publishedAt" if provider == "ashby" else "first_published")
    if not value or not isinstance(value, str):
        return True
    try:
        published = datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return True
    return date.today() - timedelta(days=days) <= published <= date.today()


def _normalize(provider: str, board: str, company: str, item: dict) -> dict | None:
    if provider == "greenhouse":
        identity = item.get("id")
        url = item.get("absolute_url", "")
        title = item.get("title", "")
        location = (item.get("location") or {}).get("name", "")
        description = _plain(item.get("content", ""))
        workplace = ""
        published = item.get("first_published", "")
        updated = item.get("updated_at", "")
        date_note = (f"published {published}" if published else
                     f"updated {updated}" if updated else "")
    elif provider == "lever":
        identity = item.get("id")
        url = item.get("hostedUrl", "")
        title = item.get("text", "")
        location = (item.get("categories") or {}).get("location", "")
        description = item.get("descriptionPlain") or _plain(item.get("description", ""))
        workplace = item.get("workplaceType", "")
        date_note = ""
    elif provider == "ashby":
        if item.get("isListed") is False:
            return None
        url = item.get("jobUrl", "")
        identity = url.rsplit("/", 1)[-1].split("?", 1)[0]
        title = item.get("title", "")
        location = item.get("location", "")
        description = item.get("descriptionPlain") or _plain(item.get("descriptionHtml", ""))
        workplace = item.get("workplaceType", "")
        published = item.get("publishedAt", "")
        date_note = f"published {published}" if published else ""
    else:
        raise ValueError(f"Unsupported ATS provider: {provider}")
    if (not identity or not isinstance(url, str) or not url.startswith("https://")
            or not isinstance(title, str) or not title
            or not isinstance(location, str) or not location):
        return None
    label = _workplace_label(workplace)
    if label and label.casefold() not in location.casefold():
        location = f"{location} ({label})"
    return {
        "job_id": f"{provider}:{board}:{identity}",
        "title": title,
        "company": company,
        "location": location,
        "url": url,
        "description": description,
        "source": f"ats_{provider}",
        "apply_type": "external",
        "notes": "; ".join(x for x in (f"Published {provider} board {board}", date_note) if x),
    }


def fetch_board(provider: str, board: str, company: str, search: SearchConfig,
                *, read_json=None) -> list[dict]:
    """Return only listed, geographically suitable jobs from one public board."""
    reader = read_json or _read_json
    endpoint = _endpoint(provider, board)
    matches: list[dict] = []

    def add(items: list) -> None:
        for item in items:
            if not isinstance(item, dict):
                continue
            job = _normalize(provider, board, company, item)
            if not job or not matches_title(job["title"], search.titles):
                continue
            location = job["location"]
            workplace = "remote" if "remoto" in location.casefold() else (
                "hybrid" if "híbrido" in location.casefold() else "on_site"
            )
            if not getattr(search, workplace) or not matches_target_location(location, search):
                continue
            if provider == "greenhouse":
                try:
                    detail = reader(f"{endpoint}/{item['id']}")
                except (OSError, ValueError, TypeError):
                    continue
                if not isinstance(detail, dict):
                    continue
                if not _recent_enough(detail, provider, search.date_posted):
                    continue
                job = _normalize(provider, board, company, detail)
                if not job:
                    continue
            elif provider == "ashby" and not _recent_enough(
                    item, provider, search.date_posted):
                continue
            matches.append(job)
            if len(matches) >= search.max_jobs_per_search:
                break

    if provider == "lever":
        for page in range(LEVER_MAX_PAGES):
            items = reader(f"{endpoint}&limit={LEVER_PAGE_SIZE}&skip={page * LEVER_PAGE_SIZE}")
            if not isinstance(items, list):
                raise ValueError(f"Unexpected response from {provider} board {board}")
            add(items)
            if len(items) < LEVER_PAGE_SIZE or len(matches) >= search.max_jobs_per_search:
                break
    else:
        payload = reader(endpoint)
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise ValueError(f"Unexpected response from {provider} board {board}")
        add(payload["jobs"])
    return matches
