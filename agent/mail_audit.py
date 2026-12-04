"""Import a private Outlook snapshot and reconcile only unambiguous receipts.

The Outlook connector is invoked by Codex, outside this app. This module never
logs into a mailbox and never treats a reminder as proof of submission.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from agent.db import Database
from agent.models import Job, MailEvidence


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"[^a-z0-9]+", " ", value.casefold())
    return " ".join(value.split())


def classify(subject: str, preview: str) -> str:
    s = normalize(subject)
    p = normalize(preview)
    if any(x in s for x in ("convite para entrevista", "agende sua entrevista",
                            "entrevista agendada", "entrevista para a vaga")):
        return "interview_invite"
    if "entrevista" in s and any(x in p for x in ("agendar", "agendamento", "convite")):
        return "interview_invite"
    if any(x in s for x in ("testes mindsight foram reaproveitados", "aprovacao para a proxima etapa")):
        return "status_update"
    if "ultima etapa pendente" in s or "etapas pendentes" in s:
        return "stage_action"
    if any(x in s for x in ("nao finalizada", "a um passo de finalizar", "falta um passo", "etapa pendente", "documentos ainda nao chegaram")):
        return "submission_incomplete" if "entrevista" not in p else "stage_action"
    if any(x in s for x in ("vaga finalizada", "vaga descontinuada", "vaga cancelada", "processo encerrado")):
        return "closed"
    if any(x in s for x in ("etapa ", "teste", "questionario", "proxima etapa", "mapeamento de perfil")):
        return "stage_action"
    if any(x in s for x in ("candidatura foi enviada", "candidatura confirmada", "candidatura recebida", "inscricao recebida", "inscricao confirmada", "confirmacao de inscricao", "obrigado pela sua candidatura", "obrigada recebemos a sua candidatura")):
        return "submission_confirmed"
    if "mantenha se informado sobre sua candidatura" in s and "confirmamos que sua candidatura" in p:
        return "submission_confirmed"
    if "sua candidatura para" in s and "esta confirmada" in s:
        return "submission_confirmed"
    if "sua candidatura a" in s and " na " in s:
        return "submission_confirmed"
    if any(x in s for x in ("feedback", "retorno do processo seletivo", "queremos te agradecer")):
        return "status_update"
    return "other"


def extract_role_company(subject: str, preview: str, excerpt: str) -> tuple[str, str]:
    subject = subject or ""
    preview = preview or ""
    excerpt = excerpt or ""
    match = re.search(r"Sua candidatura na vaga\s+(.+?),\s+na empresa\s+(.+?)\s+foi realizada com sucesso", preview, re.IGNORECASE)
    if match:
        return match.group(1).strip(" .-|*"), match.group(2).strip(" .-|*")
    match = re.search(r"^nstech\s*\|.+?processo seletivo\s+(.+)$", subject, re.IGNORECASE)
    if match:
        return match.group(1).strip(" .-|"), "nstech"
    match = re.search(r"^Sua candidatura foi enviada para a empresa\s+(.+)$", subject, re.IGNORECASE)
    if match:
        return "", match.group(1).strip(" .-|")
    match = re.search(r"^Confirmação de inscrição\s*-\s*\[([^]]+)\]\s+(.+)$", subject, re.IGNORECASE)
    if match:
        return match.group(2).strip(" .-|"), match.group(1).strip(" .-|")
    for pattern in (
        r"[Ss]ua candidatura a (.+?) na (.+)$",
        r"[Ss]ua candidatura para (.+?) (?:está confirmada|foi recebida)",
        r"[Ii]nscrição recebida para a vaga (.+)$",
        r"[Cc]andidatura para a vaga (.+?) não finalizada",
        r"[Ee]tapa .+? para a vaga (.+)$",
        r"[Cc]onvite para entrevista (?:para|na) (?:a vaga )?(.+)$",
        r"[Ff]alta um passo na sua candidatura para (?:\d+\s*-\s*)?(.+)$",
        r"[Mm]antenha-se informado sobre sua candidatura para (.+)$",
    ):
        match = re.search(pattern, subject, re.IGNORECASE)
        if match:
            title = match.group(1).strip(" .-|")
            company = match.group(2).strip(" .-|") if match.lastindex == 2 else ""
            if not company:
                sender_match = re.search(r"Enviado por\s+(.+?)\s+através da Gupy", excerpt, re.IGNORECASE)
                if sender_match:
                    company = sender_match.group(1).strip(" .-|")
            if not company and preview.startswith("REDE SANTA CATARINA"):
                company = "Rede Santa Catarina"
            return title, company
    match = re.search(r"candidatura foi enviada à\s+(.+)$", subject, re.IGNORECASE)
    if match:
        return "", match.group(1).strip(" .-|")
    match = re.search(r"[Cc]onfirme sua candidatura para a vaga de (.+?) (?:para continuar|e garanta)", preview)
    if match:
        return match.group(1).strip(" .-|"), "Rede Santa Catarina" if "REDE SANTA CATARINA" in excerpt else ""
    # Gupy messages usually start with the employer, then the job number/title.
    match = re.search(r"(?:^|\s)([^.]{3,80}?)\s+(?:-\s+)?(\d{7,9})\s*-\s*([^.!]{4,120})", excerpt)
    if match:
        return match.group(3).strip(), match.group(1).strip()
    return "", ""


def _received(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def _match_job(mail: MailEvidence, jobs: list[Job]) -> tuple[str, str]:
    """Require exact role+company or a unique role/company near send date."""
    company = normalize(mail.company)
    title = normalize(mail.title)
    if company in {"", "empresa confidencial", "confidencial"} and not title:
        return "", ""
    candidates = [j for j in jobs if company and normalize(j.company) == company]
    if company and title:
        exact = [j for j in candidates if normalize(j.title) == title]
        if len(exact) == 1:
            return exact[0].job_id, "exact_company_title"
    if title and not company:
        matches = [j for j in jobs if normalize(j.title) == title and j.applied_at
                   and abs((mail.received_at - j.applied_at.replace(tzinfo=None)).days) <= 3]
        if len(matches) == 1:
            return matches[0].job_id, "unique_title_near_date"
    if company and not title and len(candidates) == 1:
        job = candidates[0]
        if job.applied_at:
            when = job.applied_at.replace(tzinfo=None)
            if abs((mail.received_at - when).days) <= 7:
                return job.job_id, "unique_company_near_date"
    return "", ""


def import_snapshot(db: Database, snapshot: Path) -> dict:
    rows = [json.loads(line) for line in snapshot.read_text(encoding="utf-8").splitlines() if line.strip()]
    jobs = db.all_jobs()
    inserted = matched = 0
    with db.session() as session:
        existing = {m.message_id: m for m in session.execute(select(MailEvidence)).scalars().all()}
        for row in rows:
            subject = row.get("subject", "")
            preview = row.get("preview", "")
            title, company = extract_role_company(subject, preview, row.get("excerpt", ""))
            evidence = existing.get(row["id"])
            if evidence is None:
                evidence = MailEvidence(message_id=row["id"])
                session.add(evidence)
                inserted += 1
            evidence.received_at = _received(row["received_at"])
            evidence.sender = row.get("sender_email", "")
            evidence.subject = subject
            evidence.preview = preview
            evidence.web_link = row.get("web_link", "")
            evidence.classification = classify(subject, preview)
            evidence.company = company
            evidence.title = title
            evidence.job_id, evidence.match_confidence = _match_job(evidence, jobs)
            if evidence.job_id:
                matched += 1
    # Reconcile separately, after the evidence rows have committed. Do not use
    # generic company-only mail to verify two similar openings.
    verified = 0
    with db.session() as session:
        confirmations = [(m.job_id, m.web_link, m.received_at) for m in session.execute(select(MailEvidence).where(
            MailEvidence.classification == "submission_confirmed",
            MailEvidence.job_id != "",
        )).scalars().all()]
    for job_id, web_link, received_at in confirmations:
        if db.reconcile_legacy_submission(
            job_id, receipt=f"Outlook: {web_link}",
            sent_at=received_at,
        ):
            verified += 1
    _resolve_reminders(db)
    return {"snapshot_rows": len(rows), "imported": inserted,
            "matched_messages": matched, "legacy_verified": verified}


def _resolve_reminders(db: Database) -> None:
    with db.session() as session:
        mails = session.execute(select(MailEvidence).order_by(MailEvidence.received_at)).scalars().all()
        confirmations = [m for m in mails if m.classification == "submission_confirmed"]
        progression = [m for m in mails if m.classification in {"stage_action", "interview_invite"}]
        for mail in mails:
            if mail.action_state in {"deferred", "salary_mismatch", "blocked_user", "expired", "resolved_portal", "user_done"}:
                continue
            if mail.classification not in {"submission_incomplete", "stage_action",
                                           "interview_invite"}:
                mail.action_state = ""
                continue
            later = [m for m in confirmations if m.received_at > mail.received_at]
            same_job = mail.job_id and any(m.job_id == mail.job_id for m in later)
            same_title = bool(mail.title and any(normalize(m.title) == normalize(mail.title)
                                              for m in later if m.title))
            later_stage = bool(mail.classification == "submission_incomplete" and mail.title
                               and any(m.received_at > mail.received_at
                                       and normalize(m.title) == normalize(mail.title)
                                       for m in progression if m.title))
            mail.action_state = ("resolved" if mail.classification == "submission_incomplete"
                                 and (same_job or same_title or later_stage) else "open")


def overview(db: Database) -> dict:
    with db.session() as session:
        mails = session.execute(select(MailEvidence).order_by(MailEvidence.received_at.desc())).scalars().all()
        counts = Counter(m.classification for m in mails)
        pending = [m for m in mails if m.action_state == "open"]
        return {
            "mail_count": len(mails), "by_classification": dict(counts),
            "pending_count": len(pending),
            "submission_pending_count": sum(m.classification == "submission_incomplete" for m in pending),
            "stage_pending_count": sum(m.classification == "stage_action" for m in pending),
            "interview_pending_count": sum(m.classification == "interview_invite"
                                           for m in pending),
            "deferred_count": sum(m.action_state in {"deferred", "salary_mismatch", "blocked_user"} for m in mails),
            "expired_count": sum(m.action_state == "expired" for m in mails),
            "user_done_count": sum(m.action_state == "user_done" for m in mails),
            "matched_count": sum(bool(m.job_id) for m in mails),
            "pending": [serialize_mail(m) for m in pending],
            "messages": [serialize_mail(m) for m in mails],
        }


def legacy_audit(db: Database) -> dict:
    jobs = [j for j in db.all_jobs() if j.submission_kind in
            {"legacy_unverified", "legacy_verified"}]
    rows = [{"job_id": j.job_id, "company": j.company, "title": j.title,
             "match_score": j.match_score, "status": j.submission_kind,
             "receipt": j.receipt, "applied_at": j.applied_at.isoformat()
             if j.applied_at else "", "url": j.url} for j in jobs]
    return {"total": len(rows), "verified": sum(r["status"] == "legacy_verified"
                                              for r in rows), "jobs": rows}


def serialize_mail(m: MailEvidence) -> dict:
    return {"message_id": m.message_id, "received_at": m.received_at.isoformat() + "Z",
            "sender": m.sender, "subject": m.subject, "preview": m.preview,
            "web_link": m.web_link, "classification": m.classification,
            "company": m.company, "title": m.title, "job_id": m.job_id,
            "match_confidence": m.match_confidence, "action_state": m.action_state}


def set_action_state(db: Database, message_id: str, state: str) -> bool:
    if state not in {"open", "deferred", "user_done"}:
        raise ValueError("Invalid action state")
    with db.session() as session:
        mail = session.execute(select(MailEvidence).where(
            MailEvidence.message_id == message_id)).scalar_one_or_none()
        if mail is None:
            return False
        if mail.classification not in {"submission_incomplete", "stage_action",
                                        "interview_invite"}:
            return False
        mail.action_state = state
        return True
