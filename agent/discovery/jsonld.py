"""Read public JobPosting metadata before opening a browser.

Only known career-site hosts are fetched. The HTML is untrusted data and never
becomes an instruction to the agent. A partial posting falls back to the normal
browser path instead of being treated as a complete vacancy.
"""

from __future__ import annotations

import json
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from agent.discovery.ats_feeds import _plain

MAX_HTML_BYTES = 3 * 1024 * 1024
CAREER_HOSTS = (
    "gupy.io", "inhire.app", "vagas.solides.com.br", "myworkdayjobs.com",
    "jobs.smartrecruiters.com", "apply.workable.com", "boards.greenhouse.io",
    "job-boards.greenhouse.io", "jobs.lever.co", "jobs.ashbyhq.com",
)


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return (parts.scheme == "https" and not parts.username and not parts.password
            and any(host == domain or host.endswith("." + domain)
                    for domain in CAREER_HOSTS))


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if not _allowed(newurl):
            raise ValueError("Career page redirected outside approved hosts")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


class _Scripts(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_json = False
        self.parts: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.in_json = tag == "script" and attrs.get("type", "").lower() == "application/ld+json"
        if self.in_json:
            self.parts = []

    def handle_data(self, data):
        if self.in_json:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.in_json:
            self.scripts.append("".join(self.parts))
            self.in_json = False


def _postings(value):
    if isinstance(value, list):
        for item in value:
            yield from _postings(item)
    elif isinstance(value, dict):
        kinds = value.get("@type", [])
        if isinstance(kinds, str):
            kinds = [kinds]
        if any(isinstance(kind, str) and
               (kind == "JobPosting" or kind.endswith("/JobPosting")) for kind in kinds):
            yield value
        yield from _postings(value.get("@graph", []))


def extract_jobposting(html: str, *, expected_title: str = "") -> dict | None:
    parser = _Scripts()
    parser.feed(html)
    for script in parser.scripts:
        try:
            payload = json.loads(script)
        except (ValueError, TypeError):
            continue
        for posting in _postings(payload):
            title = _plain(str(posting.get("title") or ""))
            description = _plain(str(posting.get("description") or ""))
            if not title or not description:
                continue
            if expected_title and expected_title.casefold() not in title.casefold() \
                    and title.casefold() not in expected_title.casefold():
                continue
            expires = str(posting.get("validThrough") or "")[:10]
            if expires:
                try:
                    if date.fromisoformat(expires) < date.today():
                        continue
                except ValueError:
                    pass
            if len(description.split()) < 25:
                continue
            employer = posting.get("hiringOrganization") or {}
            if isinstance(employer, dict):
                employer = employer.get("name", "")
            places = posting.get("jobLocation") or []
            if isinstance(places, dict):
                places = [places]
            location = ""
            for place in places:
                if not isinstance(place, dict):
                    continue
                address = place.get("address") or {}
                if isinstance(address, dict):
                    location = ", ".join(str(address.get(key, "")) for key in
                                          ("addressLocality", "addressRegion", "addressCountry")
                                          if address.get(key))
                if location:
                    break
            if posting.get("jobLocationType") == "TELECOMMUTE":
                location = (location + " (Remoto)").strip()
            return {"title": title, "company": str(employer or ""),
                    "description": description, "location": location,
                    "date_posted": posting.get("datePosted", ""),
                    "valid_through": expires}
    return None


def fetch_jobposting(url: str, *, expected_title: str = "", reader=None) -> dict | None:
    if not _allowed(url):
        return None
    if reader is None:
        request = Request(url, headers={"Accept": "text/html", "User-Agent": "VagaFlow/0.1"})
        with build_opener(_SafeRedirect()).open(request, timeout=12) as response:
            raw = response.read(MAX_HTML_BYTES + 1)
        if len(raw) > MAX_HTML_BYTES:
            return None
        html = raw.decode("utf-8", errors="replace")
    else:
        html = reader(url)
    return extract_jobposting(html, expected_title=expected_title)


def browser_description(session, job: dict) -> str:
    """Last resort for a public ATS page that has no usable structured text."""
    if session is None or not _allowed(job.get("url", "")):
        return ""
    page = session.page
    try:
        if hasattr(session, "navigate"):
            session.navigate(job["url"])
        else:
            page.goto(job["url"], wait_until="domcontentloaded", timeout=15000)
        main = page.locator("main, article, [role=main]").first
        text = main.inner_text(timeout=5000) if main.count() else ""
        title = job.get("title", "")
        if title.casefold() not in text.casefold() or len(text.split()) < 50:
            return ""
        return text[:20000]
    except Exception:
        return ""
