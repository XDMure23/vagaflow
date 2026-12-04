"""One decision queue over candidate facts, application blockers and mail."""

from __future__ import annotations


def build_queue(jobs: list, facts: list[dict], mails: list[dict], limit: int = 100) -> dict:
    items: list[dict] = []
    for mail in mails:
        if mail.get("action_state") != "open":
            continue
        kind = mail.get("classification")
        if kind not in {"submission_incomplete", "stage_action", "interview_invite"}:
            continue
        priority = {"interview_invite": 0, "stage_action": 1,
                    "submission_incomplete": 2}[kind]
        items.append({"id": "mail:" + mail["message_id"], "kind": "email",
                      "category": kind, "priority": priority,
                      "title": mail.get("subject") or "Mensagem que exige atenção",
                      "detail": mail.get("preview", ""), "job_id": mail.get("job_id", ""),
                      "company": mail.get("company", ""), "when": mail.get("received_at", ""),
                      "url": mail.get("web_link", ""),
                      "match_confidence": mail.get("match_confidence", "")})
    for job in jobs:
        if job.status != "human_review":
            continue
        items.append({"id": "job:" + job.job_id, "kind": "application",
                      "category": "human_review", "priority": 3,
                      "title": f"{job.title} · {job.company}",
                      "detail": job.needs_input or job.notes or "Candidatura exige revisão",
                      "job_id": job.job_id, "company": job.company,
                      "when": job.last_seen.isoformat() if job.last_seen else "",
                      "url": job.url})
    for fact in facts:
        if fact.get("status") != "pending":
            continue
        items.append({"id": "fact:" + fact["id"], "kind": "fact",
                      "category": "fact_review", "priority": 4,
                      "title": fact["claim"], "detail": fact["source_quote"],
                      "source_file": fact["source_file"],
                      "source_line": fact["source_line"],
                      "when": fact.get("created_at", ""), "fact_id": fact["id"]})
    items.sort(key=lambda item: (item["priority"], item.get("when", "")))
    return {"total": len(items), "items": items[:limit],
            "by_kind": {kind: sum(item["kind"] == kind for item in items)
                        for kind in ("email", "application", "fact")}}
