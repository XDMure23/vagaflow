"""The PDF bound to a job must be the one submitted and preserved."""

import hashlib
import json
import shutil

import pytest

from agent.config import Settings
from agent.db import Database
from agent.models import Status
from agent.pipeline import apply as apply_mod
from agent.pipeline.resume_preparation import prepare_drafts, ready_for_scheduled_send
from agent.resume.repository import ResumeRepository
from agent.resume.facts import FactCatalog


def _job(db, job_id="job-1"):
    db.upsert_discovered([{
        "job_id": job_id, "title": "Coordenador de TI", "company": "Acme",
        "location": "Remote", "url": f"https://www.linkedin.com/jobs/view/{job_id}/",
        "description": "Coordenação de infraestrutura e suporte", "source": "search",
        "apply_type": "easy",
    }])


@pytest.mark.skipif(shutil.which("git") is None, reason="Git is required")
def test_prepare_protects_draft_and_keeps_bases_in_separate_git(tmp_path):
    bases = tmp_path / "profile" / "ats"
    bases.mkdir(parents=True)
    for role in ("coordenador", "gerente"):
        (bases / f"{role}.tex").write_text(f"base {role}", encoding="utf-8")
        (bases / f"{role}.pdf").write_bytes(b"PDF base")
    db = Database(tmp_path / "state.db")
    _job(db)
    repo = ResumeRepository(db, tmp_path / "data" / "resume_repository", bases)

    draft = repo.prepare("job-1", "coordenador")

    assert draft.read_text(encoding="utf-8") == "base coordenador"
    assert (repo.root / ".git").is_dir()
    assert not (repo.root / ".git" / "config").read_text(encoding="utf-8").count(
        "url ="
    )
    with pytest.raises(FileExistsError):
        repo.prepare("job-1", "coordenador")


@pytest.mark.skipif(shutil.which("git") is None, reason="Git is required")
def test_publish_approves_exact_version_after_validation(tmp_path, monkeypatch):
    bases = tmp_path / "profile" / "ats"
    bases.mkdir(parents=True)
    for role in ("coordenador", "gerente"):
        (bases / f"{role}.tex").write_text(f"base {role}", encoding="utf-8")
        (bases / f"{role}.pdf").write_bytes(b"PDF base")
    db = Database(tmp_path / "data" / "state.db")
    _job(db)
    repo = ResumeRepository(db, tmp_path / "data" / "resume_repository", bases)
    repo.prepare("job-1", "coordenador")
    def fake_compile(tex, output):
        output.write_bytes(b"validated PDF")
        return output
    monkeypatch.setattr(repo, "_compile", fake_compile)
    monkeypatch.setattr(repo, "_validate", lambda *args: {"pages": 2})
    manifest = repo.publish("job-1")
    job = db.jobs_by_ids(["job-1"])[0]
    assert job.approved is True
    assert job.resume_version_id == manifest["version_id"]


@pytest.mark.skipif(shutil.which("git") is None, reason="Git is required")
def test_required_fact_review_blocks_unmapped_or_changed_resume(tmp_path, monkeypatch):
    bases = tmp_path / "profile" / "ats"
    bases.mkdir(parents=True)
    bullet = "Liderei cinco projetos de infraestrutura com equipe de quatro pessoas."
    for role in ("coordenador", "gerente"):
        (bases / f"{role}.tex").write_text(
            f"\\begin{{itemize}}\\item {bullet}\\end{{itemize}}", encoding="utf-8")
        (bases / f"{role}.pdf").write_bytes(b"PDF base")
    db = Database(tmp_path / "data" / "state.db")
    _job(db)
    repo = ResumeRepository(db, tmp_path / "data" / "resume_repository", bases,
                            require_fact_evidence=True)
    tex = repo.prepare("job-1", "coordenador")
    monkeypatch.setattr(repo, "_compile", lambda _tex, output: output.write_bytes(b"PDF"))
    monkeypatch.setattr(repo, "_validate", lambda *args: {"pages": 2})
    with pytest.raises(ValueError, match="evidence"):
        repo.publish("job-1")

    source = tmp_path / "evidence.txt"
    source.write_text(bullet, encoding="utf-8")
    catalog = FactCatalog(tmp_path / "data" / "facts.json")
    catalog.import_resume(source)
    identity = catalog.list()[0]["id"]
    catalog.decide([identity], "approved")
    repo.review_claims("job-1", [[identity]])
    tex.write_text(tex.read_text(encoding="utf-8") + "\n% revised", encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        repo.review_claims("job-1", [[identity]])
    with pytest.raises(ValueError, match="changed"):
        repo.publish("job-1")


@pytest.mark.skipif(shutil.which("git") is None, reason="Git is required")
def test_scheduled_preparation_creates_draft_without_pretending_to_submit(tmp_path):
    bases = tmp_path / "profile" / "ats"
    bases.mkdir(parents=True)
    for role in ("coordenador", "gerente"):
        (bases / f"{role}.tex").write_text(f"base {role}", encoding="utf-8")
        (bases / f"{role}.pdf").write_bytes(b"PDF base")
    db = Database(tmp_path / "data" / "state.db")
    _job(db)
    db.update("job-1", approved=True)
    settings = Settings(db_path=str(tmp_path / "data" / "state.db"),
                        require_job_resume_version=True)
    result = prepare_drafts(settings, db)
    assert result["prepared"] == 1
    assert db.jobs_by_ids(["job-1"])[0].status == Status.new.value
    assert prepare_drafts(settings, db)["existing"] == 1


def test_schedule_only_sends_approved_published_resumes_above_threshold(tmp_path):
    db = Database(tmp_path / "state.db")
    _job(db, "a")
    _job(db, "b")
    _job(db, "c")
    db.update("a", approved=True, match_score=80, resume_version_id="version-a")
    db.update("b", approved=False, match_score=90, resume_version_id="version-b")
    db.update("c", approved=True, match_score=90)
    assert ready_for_scheduled_send(db.all_jobs(), 75) == ["a"]


def _versioned_job(tmp_path, *, tamper=False):
    db = Database(tmp_path / "state.db")
    _job(db)
    version_id = "a" * 16
    pdf = tmp_path / "resume_repository" / "versions" / version_id / "resume.pdf"
    pdf.parent.mkdir(parents=True)
    pdf.write_bytes(b"exact submitted PDF")
    tex = pdf.with_suffix(".tex")
    tex.write_text("exact LaTeX source", encoding="utf-8")
    manifest = {
        "version_id": version_id, "job_id": "job-1",
        "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
        "tex_sha256": hashlib.sha256(tex.read_bytes()).hexdigest(),
    }
    (pdf.parent / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    db.update("job-1", resume_version_id=version_id, resume_path=str(pdf),
              use_master_resume=True)
    if tamper:
        pdf.write_bytes(b"changed after publication")
    return db, pdf


def test_apply_prefers_exact_published_pdf_over_role_and_master(tmp_path, monkeypatch):
    db, pdf = _versioned_job(tmp_path)
    role = tmp_path / "role.pdf"
    role.write_bytes(b"fallback role PDF")
    seen = []

    def fake_easy(session, settings, job, intake, llm, resume_path, **kwargs):
        seen.append(resume_path)
        return "applied", "confirmed", [], "Observed portal confirmation"

    monkeypatch.setattr(apply_mod, "easy_apply", fake_easy)
    settings = Settings(db_path=str(tmp_path / "state.db"),
                        role_resume_paths={"coordenador": str(role)})
    result = apply_mod.run_apply(None, settings, db, None, skip_generate=True)

    assert result["applied"] == 1
    assert len(seen) == 1
    assert seen[0].name == "Curriculo_Acme_Coordenador_de_TI_aaaaaaaa.pdf"
    assert seen[0].read_bytes() == pdf.read_bytes()
    assert seen[0].parent.parent.name == "resume_uploads"
    assert db.jobs_by_ids(["job-1"])[0].resume_version_id == "a" * 16


def test_named_upload_copy_is_repaired_without_changing_published_version(tmp_path):
    db, pdf = _versioned_job(tmp_path)
    repo = ResumeRepository(db, pdf.parents[2], tmp_path / "bases")
    job = db.jobs_by_ids(["job-1"])[0]

    named = repo.verify_binding(job)
    named.write_bytes(b"changed upload copy")

    assert repo.verify_binding(job) == named
    assert named.read_bytes() == pdf.read_bytes()
    assert pdf.read_bytes() == b"exact submitted PDF"


def test_apply_parks_job_when_published_pdf_changes(tmp_path, monkeypatch):
    db, _ = _versioned_job(tmp_path, tamper=True)
    seen = []
    monkeypatch.setattr(apply_mod, "easy_apply", lambda *a, **k: seen.append(1))
    settings = Settings(db_path=str(tmp_path / "state.db"))

    result = apply_mod.run_apply(None, settings, db, None, skip_generate=True)

    assert result["human_review"] == 1
    assert seen == []
    assert db.jobs_by_ids(["job-1"])[0].status == Status.human_review.value


def test_required_per_job_resume_blocks_generic_role_pdf(tmp_path, monkeypatch):
    db = Database(tmp_path / "state.db")
    _job(db)
    role = tmp_path / "role.pdf"
    role.write_bytes(b"generic role PDF")
    seen = []
    monkeypatch.setattr(apply_mod, "easy_apply", lambda *a, **k: seen.append(1))
    settings = Settings(db_path=str(tmp_path / "state.db"),
                        role_resume_paths={"coordenador": str(role)},
                        require_job_resume_version=True)

    result = apply_mod.run_apply(None, settings, db, None, skip_generate=True)

    assert result["human_review"] == 1
    assert seen == []
    assert "job-specific LaTeX" in db.jobs_by_ids(["job-1"])[0].notes
