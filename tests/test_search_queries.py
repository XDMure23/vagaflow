"""Boolean searches should cover current ATS domains without candidate data."""

from datetime import date

from agent.config import SearchConfig
from agent.discovery.search_queries import boolean_queries


def test_boolean_plan_splits_titles_and_local_remote_scopes():
    search = SearchConfig(
        titles=["Coordenador de TI", "Gerente de Infraestrutura", "IT Manager"],
        required_city="São Paulo", on_site=True, hybrid=True, remote=True,
    )

    queries = boolean_queries(search, days=7, today=date(2026, 12, 4))

    assert len(queries) == 8
    assert all("after:2026-11-27" in item["query"] for item in queries)
    assert any("site:inhire.app" in item["query"] for item in queries)
    assert any("site:job-boards.greenhouse.io" in item["query"] for item in queries)
    assert any('"São Paulo"' in item["query"] for item in queries)
    assert any('("remoto" OR "remote")' in item["query"] for item in queries)
    assert all(item["url"].startswith("https://www.google.com/search?q=") for item in queries)
