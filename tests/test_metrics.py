from agent.db import Database
from agent.metrics import quality_report


def test_quality_report_counts_only_new_receipted_submissions(tmp_path):
    db = Database(tmp_path / "jobs.db")
    db.upsert_discovered([{"job_id": "j1", "title": "Coordenador de TI", "company": "Exemplo",
                           "location": "São Paulo", "url": "https://example.com/1"}])
    db.update("j1", status="applied", submission_kind="new_verified", receipt="Portal: ok")
    report = quality_report(db)
    assert report["new_submissions_with_receipt"] == 1
    assert report["confirmed_with_interview_or_later"] == 0
