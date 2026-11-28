"""Prepare job-bound LaTeX drafts before the scheduled send phase."""

from __future__ import annotations

from agent.config import Settings
from agent.db import Database
from agent.models import Status
from agent.resume.repository import ResumeRepository


def ready_for_scheduled_send(jobs, threshold: int) -> list[str]:
    terminal = {Status.applied.value, Status.already_applied.value,
                Status.skipped.value, Status.closed.value}
    return [job.job_id for job in jobs
            if job.resume_version_id and job.approved and job.match_score is not None
            and job.match_score >= threshold and job.status not in terminal]


def prepare_drafts(settings: Settings, db: Database) -> dict[str, int]:
    repo = ResumeRepository(db, settings.db_file.parent / "resume_repository",
                            settings.db_file.parent.parent / "profile" / "ats")
    counts = {"prepared": 0, "existing": 0, "unavailable": 0}
    for job in db.all_jobs():
        if (job.status not in {Status.new.value, Status.generated.value}
                or not job.approved or job.resume_version_id or job.duplicate_of):
            continue
        title = job.title.casefold()
        role = ("gerente" if any(x in title for x in ("gerente", "manager", "head"))
                else "coordenador" if any(x in title for x in ("coordenador", "coordenação"))
                else None)
        if role is None:
            continue
        try:
            repo.prepare(job.job_id, role)
            counts["prepared"] += 1
        except FileExistsError:
            counts["existing"] += 1
        except (ValueError, FileNotFoundError):
            counts["unavailable"] += 1
    return counts
