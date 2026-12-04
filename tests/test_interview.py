from types import SimpleNamespace

from agent.interview import prepare_kit


def test_kit_uses_only_approved_evidence_and_exposes_gaps():
    job = SimpleNamespace(job_id="j1", title="Coordenador de Infraestrutura", company="Exemplo",
                          description="Liderança de infraestrutura e redes.",
                          match_reasons="Good overlap | Missing required: SAP, 24x7")
    facts = [{"id": "1", "status": "approved", "claim": "Liderei equipe de infraestrutura"},
             {"id": "2", "status": "pending", "claim": "Liderei SAP"}]
    kit = prepare_kit(job, facts)
    assert [item["id"] for item in kit["evidence"]] == ["1"]
    assert kit["gaps"] == ["SAP", "24x7"]
    assert len(kit["questions"]) == 5
