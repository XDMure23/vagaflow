from agent.db import Database
from agent.mcp_readonly import funnel, job_details, list_jobs


def test_readonly_views_exclude_candidate_contact(tmp_path):
    db = Database(tmp_path / "jobs.db")
    db.upsert_discovered([{"job_id": "j1", "title": "Gerente de TI", "company": "Exemplo",
                           "location": "São Paulo", "url": "https://example.com/1",
                           "description": "Liderar infraestrutura"}])
    assert list_jobs(db)[0]["title"] == "Gerente de TI"
    assert "description_excerpt_untrusted" in job_details(db, "j1")
    assert funnel(db)["jobs_total"] == 1
    assert "email" not in str(list_jobs(db))
