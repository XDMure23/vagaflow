import json
from datetime import datetime

from agent.db import Database
from agent.mail_audit import classify, extract_role_company, import_snapshot, legacy_audit, overview


def _mail(message_id, subject, when, preview=""):
    return {"id": message_id, "subject": subject, "received_at": when,
            "sender_email": "no-reply@pandape.com.br", "preview": preview,
            "excerpt": "", "web_link": f"https://outlook.live.com/mail/id/{message_id}"}


def test_confirmation_reconciles_once_and_later_receipt_resolves_reminder(tmp_path):
    db = Database(tmp_path / "state.db")
    db.upsert_discovered([{"job_id": "j1", "company": "Acme", "title": "Coordenador de TI",
                           "location": "São Paulo", "url": "https://example.com/job/1"}])
    db.update("j1", status="applied", submission_kind="legacy_unverified",
              applied_at=datetime(2026, 10, 15, 12, 0))
    snapshot = tmp_path / "mail.jsonl"
    messages = [
        _mail("m1", "Candidatura para a vaga Coordenador de TI não finalizada",
              "2026-10-15T12:00:00Z"),
        _mail("m2", "Sua candidatura a Coordenador de TI na Acme",
              "2026-10-16T12:00:00Z"),
    ]
    snapshot.write_text("\n".join(json.dumps(m) for m in messages), encoding="utf-8")
    result = import_snapshot(db, snapshot)
    assert result["legacy_verified"] == 1
    assert legacy_audit(db)["verified"] == 1
    assert overview(db)["submission_pending_count"] == 0
    assert import_snapshot(db, snapshot)["legacy_verified"] == 0


def test_generic_or_incomplete_mail_does_not_verify_submission(tmp_path):
    db = Database(tmp_path / "state.db")
    db.upsert_discovered([{"job_id": "j1", "company": "Acme", "title": "Gerente de TI",
                           "location": "São Paulo", "url": "https://example.com/job/1"}])
    db.update("j1", status="applied", submission_kind="legacy_unverified",
              applied_at=datetime(2026, 10, 15, 12, 0))
    snapshot = tmp_path / "mail.jsonl"
    messages = [
        _mail("m1", "Candidatura para a vaga Gerente de TI não finalizada",
              "2026-10-15T12:00:00Z"),
        _mail("m2", "Mauricio, sua candidatura foi enviada à Empresa Confidencial",
              "2026-10-16T12:00:00Z"),
    ]
    snapshot.write_text("\n".join(json.dumps(m) for m in messages), encoding="utf-8")
    assert import_snapshot(db, snapshot)["legacy_verified"] == 0
    assert legacy_audit(db)["verified"] == 0


def test_later_stage_resolves_reminder_but_is_not_a_receipt(tmp_path):
    db = Database(tmp_path / "state.db")
    snapshot = tmp_path / "mail.jsonl"
    messages = [
        _mail("m1", "Candidatura para a vaga Coordenador de Serviços de TI não finalizada",
              "2026-11-25T12:00:00Z"),
        _mail("m2", "Etapa Fit Cultural desbloqueada para a vaga Coordenador de Serviços de TI",
              "2026-11-26T12:00:00Z"),
    ]
    snapshot.write_text("\n".join(json.dumps(m) for m in messages), encoding="utf-8")
    import_snapshot(db, snapshot)
    result = overview(db)
    assert result["submission_pending_count"] == 0
    assert result["stage_pending_count"] == 1
    assert result["by_classification"].get("submission_confirmed", 0) == 0


def test_bairesdev_recording_is_later_stage():
    assert classify("LEMBRETE: Última etapa pendente", "Grave um vídeo") == "stage_action"


def test_interview_invite_is_not_a_submission_receipt():
    assert classify("Convite para entrevista", "Escolha um horário") == "interview_invite"
    assert classify("Retorno sobre entrevista", "Obrigado") != "interview_invite"


def test_reset_removes_imported_mail_evidence(tmp_path):
    db = Database(tmp_path / "state.db")
    snapshot = tmp_path / "mail.jsonl"
    snapshot.write_text(json.dumps(_mail("m1", "Teste de perfil", "2026-10-15T12:00:00Z")),
                        encoding="utf-8")
    import_snapshot(db, snapshot)
    assert overview(db)["mail_count"] == 1
    assert db.clear_all()["mails_deleted"] == 1
    assert overview(db)["mail_count"] == 0


def test_unique_title_near_date_can_reconcile_without_company(tmp_path):
    db = Database(tmp_path / "state.db")
    db.upsert_discovered([{"job_id": "j1", "company": "Acme", "title": "Coordenador de Redes",
                           "location": "São Paulo", "url": "https://example.com/job/1"}])
    db.update("j1", status="applied", submission_kind="legacy_unverified",
              applied_at=datetime(2026, 10, 15, 12, 0))
    snapshot = tmp_path / "mail.jsonl"
    snapshot.write_text(json.dumps(_mail("m1", "Sua candidatura para Coordenador de Redes está confirmada",
                                         "2026-10-16T12:00:00Z")), encoding="utf-8")
    assert import_snapshot(db, snapshot)["legacy_verified"] == 1


def test_generic_title_in_multiple_jobs_does_not_reconcile(tmp_path):
    db = Database(tmp_path / "state.db")
    db.upsert_discovered([
        {"job_id": "j1", "company": "Acme", "title": "Gerente de Projetos",
         "location": "São Paulo", "url": "https://example.com/job/1"},
        {"job_id": "j2", "company": "Beta", "title": "Gerente de Projetos",
         "location": "São Paulo", "url": "https://example.com/job/2"},
    ])
    for job_id in ("j1", "j2"):
        db.update(job_id, status="applied", submission_kind="legacy_unverified",
                  applied_at=datetime(2026, 10, 15, 12, 0))
    snapshot = tmp_path / "mail.jsonl"
    snapshot.write_text(json.dumps(_mail("m1", "Sua candidatura para Gerente de Projetos está confirmada",
                                         "2026-10-16T12:00:00Z")), encoding="utf-8")
    assert import_snapshot(db, snapshot)["legacy_verified"] == 0


def test_confirmation_with_company_in_preview_extracts_role_and_company():
    title, company = extract_role_company("Inscrição Confirmada!",
        "Sua candidatura na vaga Network Manager, na empresa Exitlag foi realizada com sucesso.", "")
    assert (title, company) == ("Network Manager", "Exitlag")
