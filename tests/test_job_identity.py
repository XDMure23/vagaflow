"""Canonical identity must avoid repeated submissions through tracking links."""

import base64
import json

from agent.db import Database
from agent.job_identity import canonical_job_key
from agent.models import Status


def test_gupy_encoded_and_numeric_id_are_same():
    encoded = base64.urlsafe_b64encode(json.dumps({"jobId": 12345}).encode()).decode()
    assert canonical_job_key(f"https://acme.gupy.io/job/{encoded}?source=indeed") == "gupy:12345"
    assert canonical_job_key("https://acme.gupy.io/jobs/12345") == "gupy:12345"
    assert canonical_job_key("https://acme.gupy.io/jobs/12346") != "gupy:12345"


def test_tracking_alias_is_skipped_without_merging_distinct_jobs(tmp_path):
    db = Database(tmp_path / "jobs.db")
    base = {"title": "Coordinator", "company": "Acme", "location": "São Paulo",
            "description": "Job", "source": "manual"}
    db.upsert_discovered([{**base, "job_id": "a",
                           "url": "https://acme.example/jobs/123?utm_source=linkedin"}])
    db.upsert_discovered([{**base, "job_id": "b",
                           "url": "https://acme.example/jobs/123?utm_source=indeed"},
                          {**base, "job_id": "c", "url": "https://acme.example/jobs/124"}])
    with db.session() as session:
        assert db.get(session, "b").status == Status.skipped.value
        assert db.get(session, "b").duplicate_of == "a"
        assert db.get(session, "c").status == Status.new.value
        assert db.get(session, "c").possible_duplicate_of == "a"
