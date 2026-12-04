"""Pure serialization/safety helpers behind the web UI."""

import hashlib
import json

import agent.config as config
from agent.config import load_settings
from agent.db import Database
from agent.web.server import _under_output, serialize_job


def _settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    s = load_settings(env_file=str(tmp_path / ".env"))
    s.ensure_dirs()
    return s


def test_serialize_job_shape(tmp_path, monkeypatch):
    settings = _settings(tmp_path, monkeypatch)
    db = Database(settings.db_file)
    db.upsert_discovered([{
        "job_id": "1", "title": "Eng", "company": "Acme", "location": "Remote",
        "url": "https://x/1", "description": "d", "source": "search",
    }])
    db.update("1", match_score=88, approved=True, use_master_resume=True)
    with db.session() as s:
        row = serialize_job(db.get(s, "1"), settings)
    assert row["job_id"] == "1"
    assert row["approved"] is True
    assert row["use_master_resume"] is True
    assert row["match_score"] == 88
    assert row["resume_exists"] is False         # no doc generated yet
    assert "id" in row and "resume_filename" in row


def test_under_output_rejects_paths_outside_output(tmp_path, monkeypatch):
    settings = _settings(tmp_path, monkeypatch)
    # A real file outside the output dir must never be servable.
    outside = tmp_path / "secret.txt"
    outside.write_text("nope")
    assert _under_output(settings, str(outside)) is False
    assert _under_output(settings, "") is False

    inside = settings.output_path / "resumes" / "ok.docx"
    inside.write_text("ok")
    assert _under_output(settings, str(inside)) is True


def test_versioned_resume_download_has_descriptive_filename(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from agent.web.server import create_app, ui_access_token

    settings = _settings(tmp_path, monkeypatch)
    db = Database(settings.db_file)
    db.upsert_discovered([{
        "job_id": "42", "title": "Coordenador de TI", "company": "Empresa Alfa",
        "location": "Remote", "url": "https://example.com/jobs/42",
        "description": "Infraestrutura", "source": "search",
    }])
    version = "a" * 16
    folder = settings.db_file.parent / "resume_repository" / "versions" / version
    folder.mkdir(parents=True)
    pdf = folder / "resume.pdf"
    pdf.write_bytes(b"verified PDF")
    tex = folder / "resume.tex"
    tex.write_text("verified LaTeX", encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps({
        "job_id": "42", "company": "Empresa Alfa", "title": "Coordenador de TI",
        "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
        "tex_sha256": hashlib.sha256(tex.read_bytes()).hexdigest(),
    }), encoding="utf-8")
    db.update("42", resume_version_id=version, resume_path=str(pdf))

    client = TestClient(create_app())
    client.get("/?token=" + ui_access_token())
    response = client.get("/api/jobs/42/resume")

    assert response.status_code == 200
    assert response.content == pdf.read_bytes()
    assert "Curriculo_Empresa_Alfa_Coordenador_de_TI_aaaaaaaa.pdf" in (
        response.headers["content-disposition"]
    )


def test_reset_api_clears_database(tmp_path, monkeypatch):
    import agent.config as config
    from fastapi.testclient import TestClient

    from agent.web.server import create_app, ui_access_token

    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    settings = load_settings(env_file=str(tmp_path / ".env"))
    settings.ensure_dirs()
    db = Database(settings.db_file)
    db.upsert_discovered([{
        "job_id": "1", "title": "Eng", "company": "Acme", "location": "Remote",
        "url": "https://x/1", "description": "d", "source": "search",
    }])
    db.log_run("discover", discovered=1)

    client = TestClient(create_app())
    assert client.get("/api/profile").status_code == 401
    assert client.post("/api/reset").status_code == 401
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 403
    client.get("/?token=" + ui_access_token())
    assert client.post("/api/reset", headers={"Origin": "https://evil.example"}).status_code == 403
    res = client.post("/api/reset")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["jobs_deleted"] == 1
    assert body["runs_deleted"] == 1
    assert body["mails_deleted"] == 0
    assert db.all_jobs() == []


def test_score_action_endpoint(tmp_path, monkeypatch):
    import agent.config as config
    from fastapi.testclient import TestClient

    from agent.web.server import create_app, ui_access_token

    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    settings = load_settings(env_file=str(tmp_path / ".env"))
    settings.ensure_dirs()
    resume = settings.master_resume_file.parent / "master_resume.txt"
    resume.parent.mkdir(parents=True, exist_ok=True)
    resume.write_text(
        "Jane Engineer — 8 years Python, distributed systems, AWS, Kubernetes, "
        "PostgreSQL, and building APIs at scale.\n" * 3,
        encoding="utf-8",
    )
    db = Database(settings.db_file)
    db.upsert_discovered([{
        "job_id": "1", "title": "Eng", "company": "Acme", "location": "Remote",
        "url": "https://x/1", "description": "Python role", "source": "search",
    }])
    db.update("1", match_score=50, match_reasons="old")

    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")

    class StubLLM:
        def chat_json(self, *a, **k):
            return {"score": 88, "reasons": "fresh"}

    import agent.llm.provider as llm_provider

    monkeypatch.setattr(llm_provider, "LLMClient", lambda _s: StubLLM())
    monkeypatch.setattr(llm_provider, "llm_is_configured", lambda _s: True)

    client = TestClient(create_app())
    client.get("/?token=" + ui_access_token())
    res = client.post("/api/actions/score", json={"job_ids": ["1"], "rescore": True})
    assert res.status_code == 202

    # Wait for background thread
    import time
    for _ in range(50):
        snap = client.get("/api/actions/status").json()
        if not snap["running"]:
            break
        time.sleep(0.05)

    snap = client.get("/api/actions/status").json()
    assert snap["error"] is None
    assert snap["result"]["scored"] == 1

    with db.session() as s:
        job = db.get(s, "1")
        assert job is not None
        assert job.match_score == 88
        assert job.match_reasons == "fresh"
