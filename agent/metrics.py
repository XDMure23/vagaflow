"""Auditable local counts; no invented ATS or conversion score."""

from __future__ import annotations

from collections import Counter

from agent.mail_audit import overview


def quality_report(db) -> dict:
    jobs = db.all_jobs()
    by_status = Counter(job.status for job in jobs)
    by_source = Counter(job.source for job in jobs)
    confirmed = [job for job in jobs if job.submission_kind == "new_verified" and job.receipt]
    interviewed = [job for job in confirmed if job.recruitment_stage in
                   {"interview", "offer", "hired"}]
    mail = overview(db)
    return {
        "jobs_total": len(jobs), "by_status": dict(by_status),
        "by_source": dict(by_source),
        "descriptions_available": sum(bool(job.description) for job in jobs),
        "new_submissions_with_receipt": len(confirmed),
        "confirmed_with_interview_or_later": len(interviewed),
        "old_submissions_without_receipt": sum(job.submission_kind == "legacy_unverified"
                                               for job in jobs),
        "mail_actions_open": mail["pending_count"],
        "note": "Interview outcomes are a snapshot; missing updates limit conversion analysis.",
    }
