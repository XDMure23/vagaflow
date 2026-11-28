from agent.browser.consent import agreement_decision, record_agreement
from agent.config import Settings


INTAKE = {"application_consent": {"standard_recruitment_terms": True}}


def test_standing_consent_only_covers_required_standard_terms():
    assert agreement_decision("Li e concordo com a Política de Privacidade",
                              required=True, intake=INTAKE)
    assert not agreement_decision("Aceito receber ofertas de parceiros",
                                  required=True, intake=INTAKE)
    assert not agreement_decision("Política de Privacidade e banco de talentos",
                                  required=True, intake=INTAKE)
    assert not agreement_decision("Privacy Policy", required=False, intake=INTAKE)
    assert not agreement_decision("Declaro experiência avançada em SAP",
                                  required=True, intake=INTAKE)


def test_exact_agreement_and_private_ledger(tmp_path):
    intake = {"agreements": {"accept future jobs": True}}
    assert agreement_decision("Accept future jobs", required=False, intake=intake)
    settings = Settings(db_path=str(tmp_path / "state.db"))
    record_agreement(settings, {"job_id": "job-1"}, "https://employer.example/apply",
                     "Accept future jobs")
    text = (tmp_path / "consent_events.jsonl").read_text()
    assert "job-1" in text and "Accept future jobs" in text
