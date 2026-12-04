"""Optional Brave Search discovery; only structured, verified job pages enter the DB."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from itertools import zip_longest
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from agent.browser.search import matches_target_location
from agent.config import SearchConfig
from agent.discovery.ats_feeds import matches_title
from agent.discovery.jsonld import fetch_jobposting
from agent.discovery.search_queries import ATS_DOMAINS
from agent.job_identity import canonical_job_key

ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
WINDOWS = {"past-24h": ("pd", 1), "past-week": ("pw", 7), "past-month": ("pm", 31)}


def queries(search: SearchConfig) -> list[str]:
    domains = [domain for pair in zip_longest(ATS_DOMAINS["brasil"],
                                             ATS_DOMAINS["global"]) for domain in pair
               if domain]
    scopes = []
    if search.on_site or search.hybrid:
        scopes.append(f'"{search.required_city or "Brasil"}"')
    if search.remote:
        scopes.append('("remoto" OR "remote") "Brasil"')
    return [f'site:{domain} "{title}" {scope}' for domain in domains
            for title in search.titles[:4] for scope in scopes][:search.brave_max_queries]


def _read(query: str, key: str, freshness: str) -> dict:
    params = {"q": query, "count": 20, "country": "BR", "search_lang": "pt"}
    if freshness:
        params["freshness"] = freshness
    request = Request(ENDPOINT + "?" + urlencode(params), headers={
        "Accept": "application/json", "X-Subscription-Token": key,
    })
    with urlopen(request, timeout=15) as response:
        raw = response.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("Search response too large")
    return json.loads(raw)


def discover_brave(search: SearchConfig, key: str, *, reader=None, fetcher=None) -> list[dict]:
    if not key:
        raise ValueError("BRAVE_SEARCH_API_KEY is required when Brave discovery is enabled")
    reader = reader or _read
    fetcher = fetcher or fetch_jobposting
    freshness, days = WINDOWS.get(search.date_posted, ("", None))
    found = {}
    for query in queries(search):
        payload = reader(query, key, freshness)
        results = (payload.get("web") or {}).get("results") or []
        for result in results:
            url = result.get("url", "")
            try:
                post = fetcher(url)
            except (OSError, ValueError, TypeError):
                continue
            if not post or not matches_title(post["title"], search.titles):
                continue
            location = post.get("location") or ""
            if not location or not matches_target_location(location, search):
                continue
            remote = "remoto" in location.casefold()
            if (remote and not search.remote) or (not remote and not (search.on_site or search.hybrid)):
                continue
            published = str(post.get("date_posted") or "")[:10]
            if days and published:
                try:
                    when = datetime.fromisoformat(published).date()
                    if not date.today() - timedelta(days=days) <= when <= date.today():
                        continue
                except ValueError:
                    pass
            identity = canonical_job_key(url) or hashlib.sha256(url.encode()).hexdigest()[:20]
            found.setdefault(identity, {"job_id": "brave:" + identity,
                                        "title": post["title"], "company": post.get("company") or "",
                                        "location": location, "url": url,
                                        "description": post["description"], "source": "brave_jsonld",
                                        "apply_type": "external",
                                        "notes": f"Brave Search; JobPosting published {published or 'unknown'}"})
    return list(found.values())[:search.max_jobs_per_search]
