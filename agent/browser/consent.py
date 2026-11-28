"""Conservative reuse of candidate-authorized recruiting agreements."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone


STANDARD = re.compile(
    r"privacy policy|terms of use|data protection|pol[ií]tica de privacidade|"
    r"termos de uso|prote[cç][aã]o de dados|tratamento de dados pessoais|lgpd",
    re.I,
)
OPTIONAL = re.compile(
    r"marketing|publicidade|parceir[oa]s|terceiros|third parties|"
    r"banco de talentos|futuras vagas|"
    r"futuras sele[cç][oõ]es|outros processos seletivos|outras vagas|"
    r"future jobs|future opportunities|talent pool|newsletter|whatsapp|"
    r"comunica[cç][oõ]es promocionais",
    re.I,
)


def agreement_decision(label: str, *, required: bool, intake: dict) -> bool:
    """Accept only necessary standard terms covered by standing authorization."""
    exact = (intake.get("agreements") or {}).get(label.casefold().strip())
    if exact is not None:
        return exact is True
    consent = intake.get("application_consent") or {}
    return bool(required and consent.get("standard_recruitment_terms") is True
                and STANDARD.search(label) and not OPTIONAL.search(label))


def record_agreement(settings, job: dict, url: str, label: str) -> None:
    """Append the exact clicked text and portal URL to the private local ledger."""
    path = settings.db_file.parent / "consent_events.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"at": datetime.now(timezone.utc).isoformat(),
             "job_id": job.get("job_id", ""), "url": url, "text": label}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
