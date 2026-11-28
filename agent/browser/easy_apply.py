"""LinkedIn Easy Apply multi-step form automation.

Returns (status, notes, needs_input) where status is one of:
  "applied"        - submitted successfully
  "closed"         - job is no longer accepting applications (can't apply)
  "human_review"   - blocked (unanswerable required field, captcha, etc.)
  "error"          - unexpected failure
and needs_input is a list of {question, options, type} dicts describing the
fields that blocked us (empty unless status == "human_review").
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Callable, Optional

from agent.browser.finders import human_delay, try_click
from agent.browser.consent import agreement_decision, record_agreement
from agent.browser.forms import answer_from_intake, resolve_answer
from agent.browser.job_page import (
    already_applied,
    find_linkedin_apply_button,
    no_longer_accepting,
    safe_close_page,
    wait_for_apply_button,
)
from agent.config import Settings
from agent.llm.provider import LLMClient

logger = logging.getLogger(__name__)

MODAL = "div.jobs-easy-apply-modal, div[data-test-modal], [role='dialog'], dialog"
MODAL_CONTENT = (
    "div.jobs-easy-apply-content",
    "div.jobs-easy-apply-modal__content",
    "div[data-test-modal-content]",
    "div.artdeco-modal__content",
)
MAX_STEPS = 14


def easy_apply(
    session,
    settings: Settings,
    job: dict,
    intake: dict,
    llm: LLMClient | None,
    resume_path: Path | None,
    should_stop: Optional[Callable[[], bool]] = None,
) -> tuple:
    page = session.page
    try:
        if hasattr(session, "navigate"):
            session.navigate(job["url"], progress=getattr(session, "_progress", None))
        else:
            page.goto(job["url"], wait_until="domcontentloaded")
            human_delay(settings.min_delay_ms, settings.max_delay_ms)
    except Exception as exc:
        return "error", f"navigation failed: {exc}", []

    # Restart/idempotency guard: if LinkedIn already shows this as applied, do not
    # resubmit (a prior run may have submitted then crashed before recording it).
    if already_applied(page):
        return "already_applied", "Already applied (detected on job page).", []

    # Closed posting: nothing we can do, mark it terminal so we never retry.
    if no_longer_accepting(page):
        return "closed", "No longer accepting applications.", []

    wait_for_apply_button(page)
    apply_btn = find_linkedin_apply_button(page)
    if apply_btn is None:
        hint = ""
        try:
            url = (page.url or "").lower()
            if "login" in url or "authwall" in url:
                hint = " (not logged in — run `linkedin-apply login`)"
        except Exception:
            pass
        from agent.browser.job_page import save_apply_debug_screenshot
        shot = save_apply_debug_screenshot(settings, job.get("job_id", "job"), page)
        extra = f" Screenshot: {shot}" if shot else ""
        return "not_easy", f"No Apply / Easy Apply button on job page.{hint}{extra}", []

    try:
        apply_btn.scroll_into_view_if_needed(timeout=5000)
        apply_btn.click(timeout=8000)
    except Exception as exc:
        return "not_easy", f"Could not click Apply button: {exc}", []

    human_delay(settings.min_delay_ms, settings.max_delay_ms)

    try:
        page.get_by_role('dialog').first.wait_for(state="visible", timeout=6000)
    except Exception:
        ext = _external_tab(page)
        if ext is not None:
            # Close the old LinkedIn job page before switching to the external tab
            # to prevent tab accumulation across jobs.
            safe_close_page(page)
            session.page = ext
            return "not_easy", "External apply tab opened from LinkedIn.", []
        return "not_easy", "Apply clicked but no Easy Apply modal opened (likely external).", []

    for _ in range(MAX_STEPS):
        if should_stop and should_stop():
            _dismiss_modal(page)
            return "stopped", "Stop requested during Easy Apply.", []

        if _modal(page).count() == 0:
            break

        try:
            unanswered = _fill_visible_fields(page, settings, intake, llm, resume_path, job)
        except Exception:
            _save_screenshot(settings, job, page)
            try:
                details = _modal(page).inner_text(timeout=2000)[-1600:]
            except Exception:
                details = 'Form not readable.'
            return 'human_review', 'Form could not be processed: ' + details, []
        if unanswered:
            _save_screenshot(settings, job, page)
            _dismiss_modal(page)
            labels = ", ".join(u["question"] for u in unanswered)
            return "human_review", f"Could not answer required field(s): {labels}", unanswered

        # LinkedIn keeps Next/Submit in a sticky footer; scroll the modal body first so
        # hidden required fields are filled and footer buttons are clickable.
        _scroll_modal_content(page)

        # Final submit.
        if _footer_has(page, "Submit application") or _footer_has(page, "Enviar candidatura"):
            if resume_path and resume_path.name not in _modal(page).inner_text(timeout=3000):
                _save_screenshot(settings, job, page)
                return 'human_review', (
                    'Selected resume filename not confirmed on final review; submission blocked.'
                ), []
            if settings.dry_run:
                _save_screenshot(settings, job, page)
                _dismiss_modal(page)
                return "human_review", "DRY_RUN: stopped before submit.", []
            _uncheck_follow(page)
            if _click_modal_footer(
                page,
                "button[aria-label='Submit application']",
                "button:has-text('Submit application')",
                "button:has-text('Enviar candidatura')",
            ):
                human_delay(settings.min_delay_ms, settings.max_delay_ms)
                confirmed = False
                for _ in range(8):
                    if submission_confirmed(page):
                        confirmed = True
                        break
                    page.wait_for_timeout(1000)
                _save_screenshot(settings, job, page)
                if not confirmed:
                    return "human_review", (
                        "Submit clicked, but LinkedIn confirmation not detected. "
                        "Verify before retrying to avoid duplicates."
                    ), []
                _dismiss_modal(page)
                return (
                    "applied", "Submitted via Easy Apply.", [],
                    f"LinkedIn confirmation observed after submit: {page.url}",
                )
            return "error", "Submit button click failed.", []

        # Otherwise advance (never click the draft "Save" control).
        advanced = (
            _click_modal_footer(
                page,
                "button[aria-label='Continue to next step']",
                "button[aria-label='Review your application']",
                "footer button:has-text('Next')",
                "footer button:has-text('Review')",
                "button:has-text('Next')",
                "button:has-text('Review')",
                "button:has-text('Avançar')",
                "button:has-text('Revisar')",
                "button:has-text('Avaliar')",
                "button:has-text('Continuar')",
            )
        )
        if not advanced:
            _save_screenshot(settings, job, page)
            _dismiss_modal(page)
            return "human_review", "Could not advance the Easy Apply form.", []
        human_delay(settings.min_delay_ms, settings.max_delay_ms)

    return "human_review", "Easy Apply flow did not reach submit.", []


def _external_tab(page):
    # Search from the end to prefer the most recently opened tab.
    for p in reversed(page.context.pages):
        if p is page:
            continue
        try:
            if p.url and p.url.startswith('https://') and 'linkedin.com' not in p.url:
                return p
        except Exception:
            continue
    return None


def submission_confirmed(page) -> bool:
    try:
        text = ' '.join(page.get_by_role('dialog').all_inner_texts()).casefold()
        if any(p in text for p in (
                'sua candidatura foi enviada', 'candidatura enviada',
                'application was sent', 'application sent', 'application submitted')):
            return True
    except Exception:
        pass
    return already_applied(page)


def _modal(page):
    try:
        dialog = page.get_by_role('dialog').first
        if dialog.count():
            return dialog
    except AttributeError:
        pass
    return page.locator(MODAL).first


def _footer_has(page, text: str) -> bool:
    modal = _modal(page)
    if modal.count() == 0:
        return False
    return modal.locator(
        f"button:has-text('{text}'), button[aria-label*='{text}']"
    ).count() > 0


def _scroll_modal_content(page) -> None:
    """Scroll the Easy Apply modal body so off-screen fields and footer CTAs are reachable."""
    modal = _modal(page)
    if modal.count() == 0:
        return
    for sel in MODAL_CONTENT:
        content = modal.locator(sel).first
        if content.count() == 0:
            continue
        try:
            content.evaluate(
                """el => {
                    const step = Math.max(200, el.clientHeight * 0.85);
                    const max = Math.max(0, el.scrollHeight - el.clientHeight);
                    el.scrollTop = 0;
                    for (let y = 0; y <= max; y += step) {
                        el.scrollTop = y;
                    }
                    el.scrollTop = max;
                    el.scrollTop = 0;
                }"""
            )
            return
        except Exception:
            continue
    try:
        modal.evaluate("el => { el.scrollTop = el.scrollHeight; el.scrollTop = 0; }")
    except Exception:
        pass


def _click_modal_footer(page, *selectors: str) -> bool:
    """Click a footer action inside the Easy Apply modal (Next / Review / Submit)."""
    modal = _modal(page)
    if modal.count() == 0:
        return False
    _scroll_modal_content(page)
    for sel in selectors:
        btn = modal.locator(sel).first
        if btn.count() == 0:
            continue
        try:
            btn.scroll_into_view_if_needed(timeout=3000)
            btn.wait_for(state="visible", timeout=4000)
            if btn.is_disabled():
                continue
            btn.click(timeout=8000)
            return True
        except Exception:
            continue
    return False


def _fill_visible_fields(page, settings, intake, llm, resume_path, job) -> list[dict]:
    """Fill every field in the current step.

    Returns a list of {question, options, type} for required fields we could not
    answer (empty list means the step is fully filled).
    """
    unanswered: list[dict] = []
    modal = _modal(page)
    # React first mounts the empty dialog shell, then the form and footer.
    # Do not interpret an empty shell as a completed step.
    modal.locator(
        "button:has-text('Avançar'), button:has-text('Revisar'), "
        "button:has-text('Avaliar'), "
        "button:has-text('Enviar candidatura'), button:has-text('Next'), "
        "button:has-text('Review'), button:has-text('Submit application')"
    ).first.wait_for(state='visible', timeout=8000)
    _scroll_modal_content(page)

    # Resume upload, if the step asks for it.
    file_inputs = modal if modal.count() > 0 else page
    if resume_path and file_inputs.locator("input[type='file']").count() == 0:
        upload = modal.get_by_role('button', name=re.compile(
            r'Carregar currículo|Upload resume', re.I)).first
        if upload.count():
            try:
                with page.expect_file_chooser(timeout=5000) as pending:
                    upload.click(timeout=5000)
                pending.value.set_files(str(resume_path))
                modal.get_by_text(resume_path.name, exact=False).first.wait_for(
                    state='visible', timeout=15000)
            except Exception:
                return [{'question':'Could not upload or confirm the chosen resume.',
                         'options':[],'type':'file'}]
    if resume_path and file_inputs.locator("input[type='file']").count() > 0:
        try:
            if not resume_path.exists():
                logger.warning("Resume file not found for upload: %s", resume_path)
            else:
                file_input = file_inputs.locator("input[type='file']").first
                file_input.set_input_files(str(resume_path))
                human_delay(settings.min_delay_ms, settings.max_delay_ms)
                # Verify the file was actually attached to the input.
                try:
                    file_count = file_input.evaluate("el => el.files?.length || 0")
                    if file_count == 0:
                        logger.warning(
                            "Resume upload: set_input_files succeeded but "
                            "no files attached to input element"
                        )
                except Exception:
                    pass
        except Exception as exc:
            logger.warning("Resume upload failed for %s: %s", resume_path, exc)

    groups = (modal if modal.count() > 0 else page).locator(
        "div.jobs-easy-apply-form-section__grouping, "
        "div.fb-dash-form-element, div[data-test-form-element]"
    )
    n = groups.count()
    if n == 0:
        return _fill_semantic_fields(modal, intake, llm, settings, job, page.url)
    for i in range(n):
        g = groups.nth(i)
        try:
            g.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        try:
            label = _label_of(g)
            if not label:
                continue

            # Select dropdown.
            if g.locator("select").count() > 0:
                sel = g.locator("select").first
                opts = [o.strip() for o in sel.locator("option").all_inner_texts() if o.strip()]
                opts = [o for o in opts if o.lower() not in {"select an option", "select"}]
                ans = resolve_answer(label, opts, intake, llm)
                if ans is None:
                    if _is_required(g):
                        unanswered.append({"question": label, "options": opts, "type": "select"})
                    continue
                sel.select_option(label=ans)
                continue

            # Radio group.
            if g.locator("input[type='radio']").count() > 0:
                opts = _radio_options(g)
                ans = resolve_answer(label, list(opts.keys()), intake, llm)
                if ans is None:
                    if _is_required(g):
                        unanswered.append({"question": label,
                                           "options": list(opts.keys()), "type": "radio"})
                    continue
                _select_radio(opts.get(ans))
                continue

            # Agreements must be explicitly recorded for this exact text.
            if g.locator("input[type='checkbox']").count() > 0:
                checkbox = g.locator("input[type='checkbox']").first
                if _is_required(g) and not checkbox.is_checked():
                    if agreement_decision(label, required=True, intake=intake):
                        checkbox.check()
                        record_agreement(settings, job, page.url, label)
                    else:
                        unanswered.append({"question": label, "options": [],
                                           "type": "agreement"})
                continue

            # Text / number / textarea.
            field = g.locator("input[type='text'], input[type='number'], "
                              "input:not([type]), textarea").first
            if field.count() > 0:
                current = field.input_value() if hasattr(field, "input_value") else ""
                if current and current.strip():
                    continue
                ans = resolve_answer(label, None, intake, llm)
                if ans is None:
                    if _is_required(g):
                        unanswered.append({"question": label, "options": [], "type": "text"})
                    continue
                field.fill(str(ans))
                continue
        except Exception:
            continue
    return unanswered


def _fill_semantic_fields(modal, intake, llm, settings, job, url) -> list[dict]:
    """Current React forms have rotating classes; use native labels/required flags."""
    unanswered = []
    fields = modal.locator("select, input:not([type='file']):not([type='hidden'])"
                           ":not([type='checkbox']):not([type='radio']), textarea")
    for i in range(fields.count()):
        field = fields.nth(i)
        if not field.is_visible() or field.is_disabled():
            continue
        label = field.evaluate("e => Array.from(e.labels || []).map(l => l.innerText).join(' ')")
        label = label or field.get_attribute('aria-label') or ''
        current = field.input_value()
        tag = field.evaluate('e => e.tagName.toLowerCase()')
        required = field.evaluate("e => e.required || e.getAttribute('aria-required') === 'true'")
        options = None
        if tag == 'select':
            options = field.locator('option:not([disabled])').all_inner_texts()
        personal = intake.get('personal') or {}
        answer = answer_from_intake(label, intake)
        if re.search(r'e-?mail', label, re.I):
            answer = personal.get('email')
        elif re.search(r'celular|telefone|phone|mobile', label, re.I):
            digits = re.sub(r'\D', '', personal.get('phone') or '')
            answer = digits[2:] if len(digits) == 13 and digits.startswith('55') else digits
        if answer:
            if tag == 'select':
                field.select_option(label=answer)
            else:
                field.fill(answer)
            continue
        if current and current.strip():
            continue
        answer = resolve_answer(label, options, intake, llm) if label else None
        if answer is None:
            if required:
                unanswered.append({'question':label or 'Unlabelled required field',
                                   'options':options or [],'type':tag})
            continue
        if tag == 'select':
            field.select_option(label=str(answer))
        else:
            field.fill(str(answer))
    # Radios are grouped by their nearest shared ancestor, not rotating classes.
    radios = modal.locator("input[type='radio']")
    seen_groups = set()
    for i in range(radios.count()):
        field = radios.nth(i)
        name = field.get_attribute('name') or ''
        if name in seen_groups:
            continue
        seen_groups.add(name)
        group = field.locator("xpath=ancestor::*[count(.//input[@type='radio']) > 1][1]")
        if not group.count():
            continue
        label = _label_of(group)
        options = _radio_options(group)
        if label in options:
            label = group.inner_text().strip().splitlines()[0]
        answer = resolve_answer(label, list(options), intake, llm)
        if answer is not None:
            _select_radio(options.get(answer))
        elif _is_required(group):
            unanswered.append({'question':label or 'Required radio group: '+name,
                               'options':list(options),'type':'radio'})
    for checkbox in modal.locator("input[type='checkbox']").all():
        if not checkbox.is_visible() or checkbox.is_checked():
            continue
        required = checkbox.evaluate(
            "e => e.required || e.getAttribute('aria-required') === 'true'")
        if required:
            label = checkbox.evaluate(
                "e => Array.from(e.labels || []).map(l => l.innerText).join(' ')")
            if label and agreement_decision(label, required=True, intake=intake):
                checkbox.check()
                record_agreement(settings, job, url, label)
            else:
                unanswered.append({'question':label or 'Required agreement',
                                   'options':[],'type':'agreement'})
    return unanswered


def _label_of(group) -> str:
    for sel in ("label", "legend", "span[data-test-form-element-label]"):
        try:
            loc = group.locator(sel).first
            if loc.count() > 0:
                t = (loc.inner_text(timeout=1000) or "").strip()
                if t:
                    return t.split("\n")[0]
        except Exception:
            continue
    return ""


def _is_required(group) -> bool:
    try:
        if group.locator("[aria-required='true'], [required]").count() > 0:
            return True
        return "*" in (group.inner_text(timeout=800) or "")
    except Exception:
        return True  # assume required to be safe


def _radio_options(group) -> dict:
    out = {}
    radios = group.locator("input[type='radio']")
    for i in range(radios.count()):
        r = radios.nth(i)
        rid = r.get_attribute("value") or r.get_attribute("id") or str(i)
        text = ""
        lbl = group.locator(f"label[for='{r.get_attribute('id')}']")
        if lbl.count() > 0:
            text = (lbl.first.inner_text() or "").strip()
        out[text or rid] = r
    return out


def _select_radio(radio) -> None:
    if radio is None:
        return
    try:
        radio.check(force=True)
    except Exception:
        try:
            radio.click(force=True)
        except Exception:
            pass


def _uncheck_follow(page) -> None:
    try:
        cb = page.locator("input#follow-company-checkbox, label:has-text('Follow') input, "
                          "label:has-text('Seguir') input")
        if cb.count() > 0 and cb.first.is_checked():
            cb.first.uncheck()
    except Exception:
        pass


def _dismiss_modal(page) -> None:
    try_click(page, "button[aria-label='Fechar']")
    try_click(page, "button[aria-label='Dismiss']")
    try_click(page, "button[aria-label='Discard']")
    try_click(page, "button:has-text('Discard')")
    try_click(page, "button:has-text('Descartar')")


def _save_screenshot(settings: Settings, job: dict, page) -> None:
    try:
        out = settings.output_path / "screenshots" / f"{job['job_id']}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(out))
    except Exception:
        pass
