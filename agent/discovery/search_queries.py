"""Small Boolean search plans for finding new ATS company boards."""

from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import quote_plus

from agent.config import SearchConfig

ATS_DOMAINS = {
    "brasil": ("gupy.io", "inhire.app", "vagas.solides.com.br",
               "pandape.com.br", "vagas.com.br"),
    "global": ("boards.greenhouse.io", "job-boards.greenhouse.io",
               "jobs.lever.co", "jobs.ashbyhq.com", "apply.workable.com",
               "myworkdayjobs.com", "jobs.smartrecruiters.com"),
}


def boolean_queries(search: SearchConfig, *, days: int = 7,
                    today: date | None = None) -> list[dict[str, str]]:
    """Generate URLs for exploratory searches; dates still need ATS verification."""
    if not 1 <= days <= 30:
        raise ValueError("days must be between 1 and 30")
    if not search.titles:
        return []
    since = (today or date.today()) - timedelta(days=days)
    scopes = []
    if search.on_site or search.hybrid:
        city = search.required_city or (search.locations[0] if search.locations else "Brasil")
        scopes.append(("local", f'"{city}"'))
    if search.remote:
        scopes.append(("remoto", '("Brasil" OR "Brazil") ("remoto" OR "remote")'))
    result = []
    for group, domains in ATS_DOMAINS.items():
        sites = "(" + " OR ".join(f"site:{domain}" for domain in domains) + ")"
        for index in range(0, len(search.titles), 2):
            titles = search.titles[index:index + 2]
            names = "(" + " OR ".join(f'"{title}"' for title in titles) + ")"
            for scope, location in scopes:
                query = f"{sites} {names} {location} -estágio -júnior after:{since.isoformat()}"
                result.append({
                    "group": group, "scope": scope, "query": query,
                    "url": "https://www.google.com/search?q=" + quote_plus(query),
                })
    return result
