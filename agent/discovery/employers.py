"""Validate optional community-maintained public ATS board identifiers."""

from __future__ import annotations

from pathlib import Path

import yaml

from agent.discovery.ats_feeds import BOARD_PATTERN

PROVIDERS = {"greenhouse", "lever", "ashby"}


def load_registry(path: Path) -> dict[str, dict[str, str]]:
    if not path.is_file():
        return {}
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(payload, dict) or set(payload) - PROVIDERS:
        raise ValueError("Employer registry has unsupported providers")
    result = {}
    for provider, boards in payload.items():
        if not isinstance(boards, dict):
            raise ValueError("Employer boards must map identifiers to company names")
        for board, company in boards.items():
            if not isinstance(board, str) or not BOARD_PATTERN.fullmatch(board):
                raise ValueError("Invalid employer board identifier")
            if not isinstance(company, str) or not company.strip() or len(company) > 120:
                raise ValueError("Invalid employer display name")
            result.setdefault(provider, {})[board] = company.strip()
    return result
