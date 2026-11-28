"""Smart external applier helpers and LinkedIn → ATS handoff."""

from agent.browser import external_apply as ext
from agent.browser.job_page import is_linkedin_job_url, posting_closed


def test_is_linkedin_job_url():
    assert is_linkedin_job_url("https://www.linkedin.com/jobs/view/123456/")
    assert is_linkedin_job_url("https://www.linkedin.com/jobs/search/?currentJobId=99")
    assert not is_linkedin_job_url("https://boards.greenhouse.io/acme/jobs/1")
    assert not is_linkedin_job_url("")


def test_looks_like_apply_link():
    assert ext._looks_like_apply_link("https://boards.greenhouse.io/acme/jobs/1")
    assert ext._looks_like_apply_link("https://jobs.lever.co/acme/abc")
    assert not ext._looks_like_apply_link("https://linkedin.com/in/someone")


def test_render_elements_includes_value():
    els = [{"index": 0, "tag": "input", "type": "text", "label": "Email", "value": "a@b.com"}]
    out = ext._render_elements(els)
    assert 'value="a@b.com"' in out
    assert "[0]" in out


def test_posting_closed_detects_phrases():
    class FakePage:
        def get_by_text(self, *a, **k):
            class L:
                def count(self):
                    return 0
            return L()

        def inner_text(self, *a, **k):
            return "Sorry, this position has been filled."

    assert posting_closed(FakePage())


def test_external_receipt_must_appear_after_submission(monkeypatch):
    class Page:
        url = "https://example.com/jobs/42/thank-you"

    monkeypatch.setattr(ext, "_page_summary", lambda *a, **k: "Candidatura enviada com sucesso")
    assert ext._confirmation_evidence(Page(), "Formulário de candidatura")
    assert not ext._confirmation_evidence(Page(), "Candidatura enviada com sucesso")


def test_short_confirmation_page_is_accepted_after_final_submit():
    class Body:
        def inner_text(self, **kwargs):
            return "Application submitted"

    class Page:
        url = "https://employer.example/jobs/42/confirmation"

        def locator(self, selector):
            return Body()

    assert ext._confirmation_evidence(Page(), "Application form")


def test_implicit_terms_notice_detected_only_for_agreement_text():
    notice = "Ao enviar, você concorda com a Política de Privacidade da empresa."
    assert ext._implicit_agreement_text("Ficha\n" + notice) == notice
    assert ext._implicit_agreement_text("Enviar candidatura\nPolítica de Privacidade") == ""


def test_agreement_controls_are_not_generic_clicks():
    assert ext._is_agreement_element({"type": "checkbox", "label": ""})
    assert ext._is_agreement_element({"type": "button", "label": "Li e concordo"})
    assert not ext._is_agreement_element({"type": "button", "label": "Avançar"})
