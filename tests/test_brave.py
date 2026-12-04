from agent.config import SearchConfig
from agent.discovery.brave import discover_brave, queries


def test_brave_queries_and_verified_posting_only():
    search = SearchConfig(titles=["Coordenador de TI"], required_city="São Paulo",
                          brave_max_queries=1, on_site=True)
    assert len(queries(search)) == 1
    seen = []
    def read(query, key, freshness):
        seen.append((query, freshness))
        return {"web": {"results": [{"url": "https://empresa.gupy.io/jobs/123"},
                                    {"url": "https://example.com/unknown"}]}}
    def fetch(url):
        return ({"title": "Coordenador de TI", "company": "Empresa",
                 "location": "São Paulo, SP", "description": "Descrição completa"}
                if "gupy" in url else None)
    jobs = discover_brave(search, "fake-test-key", reader=read, fetcher=fetch)
    assert len(jobs) == 1
    assert jobs[0]["source"] == "brave_jsonld"
    assert seen[0][1] == "pw"
