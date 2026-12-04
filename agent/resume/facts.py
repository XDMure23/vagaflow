"""Private, reviewable catalog of candidate statements and their source spans."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from agent.resume.parser import extract_text

STATUSES = {"pending", "approved", "rejected"}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FactCatalog:
    def __init__(self, path: Path):
        self.path = Path(path)

    def list(self) -> list[dict]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Invalid fact catalog")
        return data

    def _save(self, facts: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix="facts-", suffix=".json", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(facts, file, ensure_ascii=False, indent=2)
            os.replace(name, self.path)
        finally:
            Path(name).unlink(missing_ok=True)

    def import_resume(self, source: Path) -> int:
        """Propose lines; never approve parser output without candidate review."""
        source = Path(source)
        digest = _sha(source.read_bytes())
        facts = self.list()
        known = {fact["id"] for fact in facts}
        added = 0
        for line_no, line in enumerate(extract_text(source).splitlines(), 1):
            quote = " ".join(line.split())
            if not 35 <= len(quote) <= 900 or re.search(r"\b[\w.+-]+@[\w.-]+\b", quote):
                continue
            identity = _sha(f"{digest}:{line_no}:{quote}".encode("utf-8"))[:16]
            if identity in known:
                continue
            facts.append({"id": identity, "claim": quote, "source_quote": quote,
                          "source_file": source.name, "source_sha256": digest,
                          "source_line": line_no, "status": "pending",
                          "role": "", "action": "", "tool": "", "metric": "",
                          "created_at": _now(), "reviewed_at": ""})
            added += 1
        if added:
            self._save(facts)
        return added

    def decide(self, fact_ids: list[str], status: str, *, edits: dict[str, str] | None = None) -> int:
        if status not in {"approved", "rejected"}:
            raise ValueError("Facts can only be approved or rejected")
        facts = self.list()
        targets = set(fact_ids)
        edits = edits or {}
        changed = 0
        for fact in facts:
            if fact["id"] not in targets:
                continue
            if fact["id"] in edits:
                claim = " ".join(edits[fact["id"]].split())
                if not claim:
                    raise ValueError("An edited claim cannot be empty")
                fact["claim"] = claim
            fact["status"] = status
            fact["reviewed_at"] = _now()
            changed += 1
        if changed:
            self._save(facts)
        return changed

    def approved(self) -> dict[str, dict]:
        return {fact["id"]: fact for fact in self.list() if fact["status"] == "approved"}


def validate_claim_review(tex: Path, review: Path, catalog: FactCatalog) -> list[dict]:
    """Require reviewed evidence for every LaTeX bullet and the exact draft bytes.

    This verifies provenance and explicit review, not semantic truth by itself.
    """
    data = json.loads(review.read_text(encoding="utf-8"))
    if data.get("tex_sha256") != _sha(tex.read_bytes()):
        raise ValueError("Resume changed after factual review")
    claims = data.get("claims")
    if not isinstance(claims, list):
        raise ValueError("Missing claim review")
    bullets = re.findall(
        r"\\item(?:\[[^]]*\])?\s*(.*?)(?=\\item|\\end\{itemize\})",
        tex.read_text(encoding="utf-8"), re.DOTALL,
    )
    if len(claims) != len(bullets) or not bullets:
        raise ValueError("Every resume bullet needs a reviewed claim")
    approved = catalog.approved()
    for claim, bullet in zip(claims, bullets):
        if claim.get("bullet_sha256") != _sha(bullet.strip().encode("utf-8")):
            raise ValueError("Resume bullet changed after factual review")
        ids = claim.get("fact_ids") or []
        if not claim.get("reviewed") or not ids or any(identity not in approved for identity in ids):
            raise ValueError("Resume bullet lacks approved evidence and review")
    return claims
