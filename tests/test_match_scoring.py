"""Scoring is informational: no skip-by-threshold, auto-approve above threshold."""

from agent.config import SearchConfig, Settings
from agent.db import Database
from agent.models import Status


def _job(jid="1"):
    return {
        "job_id": jid,
        "title": "Backend Engineer",
        "company": "Acme",
        "location": "Remote",
        "url": f"https://www.linkedin.com/jobs/view/{jid}/",
        "description": "Python, APIs, 5+ years",
        "source": "search",
    }


class FakeLLM:
    def __init__(self, score: int, missing=None):
        self.score = score
        self.missing = missing or []

    def chat_json(self, *a, **k):
        return {"score": self.score, "reasons": "test",
                "missing_must_haves": self.missing}


def test_low_score_does_not_skip_job(tmp_path, monkeypatch):
    from agent.pipeline import match as match_mod

    resume = tmp_path / "resume.txt"
    resume.write_text(
        "Jane Engineer — 8 years Python, distributed systems, AWS, Kubernetes, "
        "PostgreSQL, and building APIs at scale.\n" * 3,
        encoding="utf-8",
    )
    settings = Settings(master_resume_path=str(resume), match_threshold=70)
    db = Database(tmp_path / "s.db")
    db.upsert_discovered([_job()])

    match_mod.score_jobs(settings, db, FakeLLM(45))

    with db.session() as s:
        job = db.get(s, "1")
        assert job is not None
        assert job.match_score == 45
        assert job.status == Status.new.value
        assert job.approved is False


def test_high_score_auto_approves(tmp_path):
    from agent.pipeline import match as match_mod

    resume = tmp_path / "resume.txt"
    resume.write_text(
        "Jane Engineer — 8 years Python, distributed systems, AWS, Kubernetes, "
        "PostgreSQL, and building APIs at scale.\n" * 3,
        encoding="utf-8",
    )
    settings = Settings(master_resume_path=str(resume), match_threshold=70)
    db = Database(tmp_path / "s.db")
    db.upsert_discovered([_job()])

    stats = match_mod.score_jobs(settings, db, FakeLLM(85))

    with db.session() as s:
        job = db.get(s, "1")
        assert job is not None
        assert job.match_score == 85
        assert job.approved is True
    assert stats["auto_approved"] == 1


def test_high_score_with_missing_requirement_is_not_auto_approved(tmp_path):
    from agent.pipeline import match as match_mod

    resume = tmp_path / "resume.txt"
    resume.write_text(
        "Jane Engineer — 8 years Python, distributed systems, AWS, "
        "PostgreSQL, and building APIs at scale.\n" * 3,
        encoding="utf-8",
    )
    settings = Settings(master_resume_path=str(resume), match_threshold=75)
    db = Database(tmp_path / "s.db")
    db.upsert_discovered([_job()])

    stats = match_mod.score_jobs(settings, db, FakeLLM(90, ["PMP certification"]))

    with db.session() as s:
        job = db.get(s, "1")
        assert job is not None
        assert job.approved is False
        assert "PMP certification" in job.match_reasons
    assert stats["auto_approved"] == 0


def test_empty_resume_aborts_without_scoring_zero(tmp_path):
    from agent.pipeline import match as match_mod

    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4\n% empty\n")  # not a real PDF; yields no text
    settings = Settings(master_resume_path=str(resume), match_threshold=70)
    db = Database(tmp_path / "s.db")
    db.upsert_discovered([_job()])

    result = match_mod.score_jobs(settings, db, FakeLLM(90))

    assert "error" in result
    with db.session() as s:
        job = db.get(s, "1")
        assert job is not None
        assert job.match_score is None


def test_rescore_selected_jobs_only(tmp_path):
    from agent.pipeline import match as match_mod

    resume = tmp_path / "resume.txt"
    resume.write_text(
        "Jane Engineer — 8 years Python, distributed systems, AWS, Kubernetes, "
        "PostgreSQL, and building APIs at scale.\n" * 3,
        encoding="utf-8",
    )
    settings = Settings(master_resume_path=str(resume), match_threshold=70)
    db = Database(tmp_path / "s.db")
    db.upsert_discovered([_job("1"), _job("2")])

    match_mod.score_jobs(settings, db, FakeLLM(40))
    db.clear_match_scores(["1"])

    class RisingLLM:
        def chat_json(self, *a, **k):
            return {"score": 90, "reasons": "updated"}

    match_mod.score_jobs(settings, db, RisingLLM(), job_ids=["1"])

    with db.session() as s:
        j1 = db.get(s, "1")
        j2 = db.get(s, "2")
        assert j1 is not None and j2 is not None
        assert j1.match_score == 90
        assert j1.match_reasons == "updated"
        assert j2.match_score == 40


def test_out_of_scope_city_is_rejected_before_llm(tmp_path):
    resume = tmp_path / "resume.txt"
    resume.write_text("Experienced technology manager with infrastructure projects. " * 5)
    db = Database(tmp_path / "s.db")
    db.upsert_discovered([_job("1") | {"location": "Barueri, SP"}])
    class NeverCall:
        def chat_json(self, *args, **kwargs):
            raise AssertionError("LLM should not score out-of-scope vacancy")
    settings = Settings(master_resume_path=str(resume),
                        search=SearchConfig(required_city="São Paulo"))
    from agent.pipeline.match import score_jobs
    score_jobs(settings, db, NeverCall())
    with db.session() as session:
        job = db.get(session, "1")
        assert job.status == Status.skipped.value
        assert "Outside configured search location" in job.match_reasons


def test_optional_local_triage_uses_separate_model_without_cloud_key(tmp_path, monkeypatch):
    from agent.pipeline import match as match_mod

    resume = tmp_path / "resume.txt"
    resume.write_text("Experienced technology manager with infrastructure projects. " * 5)
    db = Database(tmp_path / "s.db")
    db.upsert_discovered([_job()])
    settings = Settings(master_resume_path=str(resume), llm_model="openai/gpt-4o",
                        llm_api_key="cloud-key", triage_llm_model="ollama/qwen3")
    seen = []

    def local_client(config):
        seen.append(config)
        return FakeLLM(78)

    monkeypatch.setattr(match_mod, "LLMClient", local_client)
    match_mod.score_jobs(settings, db, FakeLLM(5))
    assert seen[0].llm_model == "ollama/qwen3"
    assert seen[0].llm_api_key == ""
    assert db.jobs_by_ids(["1"])[0].match_score == 78
