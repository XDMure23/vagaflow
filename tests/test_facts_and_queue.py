import hashlib
import json
from types import SimpleNamespace

import pytest

from agent.resume.facts import FactCatalog, validate_claim_review
from agent.web.decisions import build_queue


def test_fact_import_requires_review_and_is_idempotent(tmp_path):
    source = tmp_path / "base.txt"
    source.write_text("Liderei cinco projetos de infraestrutura com equipe de quatro pessoas.\n",
                      encoding="utf-8")
    catalog = FactCatalog(tmp_path / "data" / "facts.json")
    assert catalog.import_resume(source) == 1
    assert catalog.import_resume(source) == 0
    fact = catalog.list()[0]
    assert fact["status"] == "pending"
    assert catalog.decide([fact["id"]], "approved") == 1
    assert fact["id"] in catalog.approved()


def test_pdf_import_joins_wrapped_bullets_without_job_headings(tmp_path, monkeypatch):
    source = tmp_path / "resume.pdf"
    source.write_bytes(b"example pdf")
    text = ("Candidate Name\nManager of IT\nContact@example.com\nResumo profissional\n"
            "Gestor de TI com liderança de equipes e gestão de infraestrutura corporativa,\n"
            "incluindo suporte e melhoria contínua dos serviços.\nResultados selecionados\n"
            "• Liderei a migração da infraestrutura de uma unidade corporativa,\n"
            "com redes, segurança e continuidade dos serviços.\n"
            "Experiência profissional\nEmpresa — Gestor de TI jan/2023 — atual\n"
            "• Estruturei o atendimento e acompanhei indicadores de serviço,\n"
            "reduzindo retrabalho e esclarecendo responsabilidades.\n")
    monkeypatch.setattr("agent.resume.facts.extract_text", lambda _: text)
    catalog = FactCatalog(tmp_path / "facts.json")
    assert catalog.import_resume(source) == 3
    facts = catalog.list()
    assert all(fact["status"] == "pending" for fact in facts)
    assert [fact["source_line"] for fact in facts] == [5, 8, 12]
    assert facts[1]["source_end_line"] == 9
    assert "com redes, segurança" in facts[1]["claim"]


def test_claim_review_requires_exact_draft_and_approved_evidence(tmp_path):
    source = tmp_path / "base.txt"
    source.write_text("Liderei cinco projetos de infraestrutura com equipe de quatro pessoas.\n",
                      encoding="utf-8")
    catalog = FactCatalog(tmp_path / "facts.json")
    catalog.import_resume(source)
    identity = catalog.list()[0]["id"]
    catalog.decide([identity], "approved")
    tex = tmp_path / "resume.tex"
    bullet = "Liderei cinco projetos de infraestrutura"
    tex.write_text("\\begin{itemize}\n\\item " + bullet + "\n\\end{itemize}", encoding="utf-8")
    review = tmp_path / "claims.json"
    review.write_text(json.dumps({"tex_sha256": hashlib.sha256(tex.read_bytes()).hexdigest(),
                                  "claims": [{"bullet_sha256": hashlib.sha256(bullet.encode()).hexdigest(),
                                              "fact_ids": [identity], "reviewed": True}]}),
                      encoding="utf-8")
    assert len(validate_claim_review(tex, review, catalog)) == 1
    tex.write_text(tex.read_text(encoding="utf-8") + "\nNovo texto", encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        validate_claim_review(tex, review, catalog)


def test_single_queue_orders_email_application_and_fact():
    job = SimpleNamespace(job_id="j1", status="human_review", title="Coordenação de TI",
                          company="Exemplo", needs_input="Documento pendente", notes="",
                          last_seen=None, url="https://example.com")
    fact = {"id": "f1", "claim": "Gestão de projetos", "source_quote": "Gestão de projetos",
            "source_file": "base.pdf", "source_line": 2, "status": "pending"}
    mail = {"message_id": "m1", "classification": "interview_invite",
            "action_state": "open", "subject": "Convite", "received_at": "2026-12-04T10:00:00Z"}
    result = build_queue([job], [fact], [mail])
    assert [item["kind"] for item in result["items"]] == ["email", "application", "fact"]
    assert result["total"] == 3
