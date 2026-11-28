"""Screening-question answering + generic form-field fillers for Easy Apply."""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from agent.llm.prompts import SCREENING_SYSTEM, SCREENING_USER
from agent.llm.provider import LLMClient


def flatten_profile(intake: dict) -> dict:
    """Flatten intake.yaml into a compact profile for the LLM + lookups."""
    flat: dict[str, Any] = {}
    for section in ("personal", "links", "eligibility", "compensation", "experience", "eeo"):
        for k, v in (intake.get(section) or {}).items():
            flat[k] = v
    return flat


def answer_from_intake(question: str, intake: dict) -> str | None:
    """Use only specific, confirmed question patterns; never match a lone skill."""
    def normalize(value: str) -> str:
        value = unicodedata.normalize("NFKD", value.casefold())
        value = "".join(c for c in value if not unicodedata.combining(c))
        return " ".join(re.findall(r"[a-z0-9]+", value))

    q = normalize(question)
    answers = intake.get("screening_answers") or {}
    for key, value in answers.items():
        pattern = normalize(str(key))
        words = pattern.split()
        if pattern == q or (len(words) >= 2 and len(pattern) >= 15
                            and re.search(rf"(?<!\w){re.escape(pattern)}(?!\w)", q)):
            return str(value)
    # EEO fall-throughs.
    eeo = intake.get("eeo") or {}
    for key, value in eeo.items():
        pattern = normalize(key.replace("_", " "))
        if pattern == q:
            return str(value)
    return None


def resolve_answer(
    question: str,
    options: list[str] | None,
    intake: dict,
    llm: LLMClient | None,
) -> str | None:
    """intake first, then LLM. Returns None if unanswerable (-> human review)."""
    direct = answer_from_intake(question, intake)
    if direct is not None:
        coerced = _coerce_to_option(direct, options)
        if coerced is not None:
            return coerced
        # We had an intake answer but couldn't map it onto the offered options;
        # fall through to the LLM rather than guessing wrong.

    if llm is None:
        return None

    options_hint = f"OPTIONS: {options}" if options else ""
    profile_text = json.dumps(flatten_profile(intake), default=str, ensure_ascii=False)
    try:
        result = llm.chat_json(
            SCREENING_SYSTEM,
            SCREENING_USER.format(
                profile=profile_text,
                question=question,
                options_hint=options_hint,
            ),
        )
    except Exception:
        return None

    answer = result.get("answer")
    if answer is None or str(answer).strip() == "":
        return None
    evidence = str(result.get("evidence") or "").strip()
    try:
        confidence = float(result.get("confidence") or 0)
    except (TypeError, ValueError):
        return None
    if confidence < 0.85 or len(evidence) < 8 or evidence.casefold() not in profile_text.casefold():
        return None
    return _coerce_to_option(str(answer), options)


def _coerce_to_option(answer: str, options: list[str] | None) -> str | None:
    """Map a free-text answer onto one of a select/radio's options.

    Returns None when the answer can't be confidently mapped, so the caller parks
    the job for human review instead of silently submitting an arbitrary (often
    wrong) option."""
    if not options:
        return answer
    a = answer.lower().strip()
    for opt in options:
        if opt.lower().strip() == a:
            return opt
    for opt in options:
        if a and (a in opt.lower() or opt.lower() in a):
            return opt
    # Yes/No normalisation.
    if a in {"yes", "true"}:
        for opt in options:
            if opt.lower().startswith("yes"):
                return opt
    if a in {"no", "false"}:
        for opt in options:
            if opt.lower().startswith("no"):
                return opt
    return None  # unmappable -> let the caller route to human review
