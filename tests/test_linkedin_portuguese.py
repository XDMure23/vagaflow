from agent.browser.easy_apply import _modal, submission_confirmed
from agent.browser.job_page import _apply_label_looks_valid


def test_portuguese_apply_controls():
    assert _apply_label_looks_valid('Candidatura simplificada')
    assert _apply_label_looks_valid('Candidatar-se')
    assert not _apply_label_looks_valid('Mais de 100 candidaturas')


def test_accessible_dialog_precedes_legacy_hidden_container():
    class Dialog:
        @property
        def first(self):
            return self

        def count(self):
            return 1

    dialog = Dialog()

    class Page:
        def get_by_role(self, role):
            assert role == 'dialog'
            return dialog

        def locator(self, selector):
            raise AssertionError('Do not select a hidden legacy container')

    assert _modal(Page()) is dialog


def test_portuguese_receipt_is_confirmed():
    class Dialog:
        def all_inner_texts(self):
            return ['Sua candidatura foi enviada à Suzano.']

    class Page:
        def get_by_role(self, role):
            return Dialog()

    assert submission_confirmed(Page())
