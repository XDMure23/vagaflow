"""Public ATS feeds should yield relevant jobs without candidate data."""

from datetime import date, timedelta
from types import SimpleNamespace

from agent.config import SearchConfig, Settings
from agent.db import Database
from agent.discovery.ats_feeds import fetch_board, infer_boards, matches_title
from agent.pipeline import discover as discover_mod


def _search():
    return SearchConfig(
        titles=["Coordenador de Infraestrutura de TI", "Gerente de Projetos de TI"],
        required_city="São Paulo", remote=True, hybrid=True, on_site=True,
    )


def test_greenhouse_feed_extracts_description_and_filters_title_and_city():
    payload = {"jobs": [
        {"id": 42, "title": "Coordenador de Infraestrutura de TI",
         "location": {"name": "São Paulo, SP"},
         "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/42",
         "content": "&lt;p&gt;Liderar redes e segurança&lt;/p&gt;"},
        {"id": 43, "title": "Gerente de Vendas",
         "location": {"name": "São Paulo, SP"},
         "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/43"},
        {"id": 44, "title": "Coordenador de Infraestrutura de TI",
         "location": {"name": "Porto Alegre, RS"},
         "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/44"},
    ]}
    seen = []
    def read(url):
        seen.append(url)
        return payload["jobs"][0] if url.endswith("/42") else payload

    jobs = fetch_board("greenhouse", "acme", "Acme", _search(), read_json=read)

    assert seen == ["https://boards-api.greenhouse.io/v1/boards/acme/jobs",
                    "https://boards-api.greenhouse.io/v1/boards/acme/jobs/42"]
    assert [job["job_id"] for job in jobs] == ["greenhouse:acme:42"]
    assert jobs[0]["description"] == "Liderar redes e segurança"
    assert jobs[0]["apply_type"] == "external"


def test_lever_and_ashby_remote_brazil_and_unlisted_filter():
    lever = [{
        "id": "12345678-1234-1234-1234-123456789abc",
        "text": "IT Infrastructure Manager",
        "categories": {"location": "Brazil"}, "workplaceType": "remote",
        "descriptionPlain": "Lead infrastructure.",
        "hostedUrl": "https://jobs.lever.co/acme/12345678-1234-1234-1234-123456789abc",
    }]
    ashby = {"jobs": [
        {"title": "Coordenador de Infraestrutura de TI", "location": "Brazil",
         "workplaceType": "Remote", "isListed": True,
         "jobUrl": "https://jobs.ashbyhq.com/acme/12345678-1234-1234-1234-123456789abd"},
        {"title": "Coordenador de Infraestrutura de TI", "location": "Brazil",
         "workplaceType": "Remote", "isListed": False,
         "jobUrl": "https://jobs.ashbyhq.com/acme/12345678-1234-1234-1234-123456789abe"},
    ]}
    lever_jobs = fetch_board("lever", "acme", "Acme", _search(),
                             read_json=lambda _: lever)
    ashby_jobs = fetch_board("ashby", "acme", "Acme", _search(),
                             read_json=lambda _: ashby)

    assert len(lever_jobs) == len(ashby_jobs) == 1
    assert lever_jobs[0]["location"] == "Brazil (Remoto)"
    assert ashby_jobs[0]["source"] == "ats_ashby"
    assert matches_title("IT Infrastructure Manager", _search().titles)


def test_invalid_board_name_is_rejected_without_fetching():
    try:
        fetch_board("greenhouse", "../private", "Acme", _search(),
                    read_json=lambda _: None)
    except ValueError as exc:
        assert "Invalid" in str(exc)
    else:
        raise AssertionError("board traversal was accepted")


def test_saved_job_urls_can_supply_board_names_without_candidate_data():
    jobs = [
        SimpleNamespace(url="https://jobs.ashbyhq.com/example/12345678-1234-1234-1234-123456789abd",
                        company="Example"),
        SimpleNamespace(url="https://job-boards.greenhouse.io/demo/jobs/42", company="Demo"),
        SimpleNamespace(url="https://evil.example/jobs.ashbyhq.com/demo/42", company="Evil"),
    ]
    assert infer_boards(jobs) == {
        "ashby": {"example": "Example"}, "greenhouse": {"demo": "Demo"},
    }


def test_optional_workplace_type_can_be_null():
    payload = {"jobs": [{
        "title": "Coordenador de Infraestrutura de TI", "location": "São Paulo, SP",
        "workplaceType": None, "isListed": True,
        "jobUrl": "https://jobs.ashbyhq.com/acme/12345678-1234-1234-1234-123456789abd",
    }]}
    jobs = fetch_board("ashby", "acme", "Acme", _search(),
                       read_json=lambda _: payload)
    assert len(jobs) == 1


def test_published_ashby_job_respects_recency_filter():
    payload = {"jobs": [{
        "title": "Coordenador de Infraestrutura de TI", "location": "São Paulo, SP",
        "isListed": True,
        "jobUrl": "https://jobs.ashbyhq.com/acme/12345678-1234-1234-1234-123456789abd",
        "publishedAt": (date.today() - timedelta(days=40)).isoformat(),
    }]}
    assert not fetch_board("ashby", "acme", "Acme", _search(),
                           read_json=lambda _: payload)
    search = _search().model_copy(update={"date_posted": "any"})
    assert len(fetch_board("ashby", "acme", "Acme", search,
                           read_json=lambda _: payload)) == 1


def test_one_greenhouse_detail_failure_does_not_discard_other_jobs():
    payload = {"jobs": [{
        "id": job_id, "title": "Coordenador de Infraestrutura de TI",
        "location": {"name": "São Paulo, SP"},
        "absolute_url": f"https://job-boards.greenhouse.io/acme/jobs/{job_id}",
    } for job_id in (42, 43)]}

    def read(url):
        if url.endswith("/42"):
            raise OSError("temporary failure")
        return payload["jobs"][1] if url.endswith("/43") else payload

    jobs = fetch_board("greenhouse", "acme", "Acme", _search(), read_json=read)
    assert [job["job_id"] for job in jobs] == ["greenhouse:acme:43"]


def test_lever_paginates_large_board_until_a_matching_job():
    first = [{"id": str(i), "text": "Sales Representative",
              "categories": {"location": "Brazil"},
              "hostedUrl": f"https://jobs.lever.co/acme/{i}"} for i in range(50)]
    second = [{"id": "12345678-1234-1234-1234-123456789abc",
               "text": "IT Infrastructure Manager",
               "categories": {"location": "Brazil"}, "workplaceType": "remote",
               "hostedUrl": "https://jobs.lever.co/acme/12345678-1234-1234-1234-123456789abc"}]
    seen = []

    def read(url):
        seen.append(url)
        return second if "skip=50" in url else first

    jobs = fetch_board("lever", "acme", "Acme", _search(), read_json=read)

    assert len(jobs) == 1
    assert len(seen) == 2


def test_discovery_can_run_ats_only_and_persist_results(tmp_path, monkeypatch):
    db = Database(tmp_path / "jobs.db")
    settings = Settings(search=SearchConfig(
        titles=["Coordenador de TI"], required_city="São Paulo",
        linkedin_enabled=False,
        ats_boards={"greenhouse": {"acme": "Acme"}},
    ))
    calls = []
    monkeypatch.setattr(discover_mod, "fetch_board", lambda provider, board, company, search:
                        (calls.append((provider, board)), [{
                            "job_id": "greenhouse:acme:42", "title": "Coordenador de TI",
                            "company": "Acme", "location": "São Paulo", "description": "TI",
                            "url": "https://job-boards.greenhouse.io/acme/jobs/42",
                            "source": "ats_greenhouse", "apply_type": "external",
                        }])[1])

    result = discover_mod.discover(None, settings, db)

    assert result["new"] == 1
    assert calls == [("greenhouse", "acme")]
    assert result["ats_results"] == {"greenhouse/acme": 1}
    assert result["ats_failed"] == 0
    assert db.jobs_by_ids(["greenhouse:acme:42"])[0].source == "ats_greenhouse"


def test_one_failing_board_is_reported_without_hiding_success(tmp_path, monkeypatch):
    db = Database(tmp_path / "jobs.db")
    settings = Settings(search=SearchConfig(
        linkedin_enabled=False,
        ats_boards={"ashby": {"broken": "Broken", "healthy": "Healthy"}},
    ))

    def fetch(provider, board, company, search):
        if board == "broken":
            raise OSError("timeout")
        return []

    monkeypatch.setattr(discover_mod, "fetch_board", fetch)
    result = discover_mod.discover(None, settings, db)
    assert result["ats_checked"] == 2
    assert result["ats_failed"] == 1
    assert result["ats_results"] == {"ashby/healthy": 0}
    assert result["ats_errors"] == {"ashby/broken": "timeout"}


def test_discovery_excludes_slow_learned_boards(tmp_path, monkeypatch):
    db = Database(tmp_path / "jobs.db")
    db.upsert_discovered([{
        "job_id": "old", "title": "IT Manager", "company": "Aggregator",
        "location": "Brazil", "url": "https://jobs.lever.co/aggregator/old",
        "source": "search", "apply_type": "external",
    }])
    settings = Settings(search=SearchConfig(
        linkedin_enabled=False, auto_discover_ats_boards=True,
        ats_excluded_boards={"lever": ["aggregator"]},
    ))
    calls = []
    monkeypatch.setattr(discover_mod, "fetch_board", lambda *args: calls.append(args))
    discover_mod.discover(None, settings, db)
    assert calls == []
