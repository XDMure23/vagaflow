"""Fail when a public Git checkout appears to contain candidate data or secrets.

The scan covers non-ignored working files and all reachable committed file trees.
It intentionally reports locations without echoing the sensitive value.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PRIVATE_DIRS = {"data", "output", "browser_profile", "browser_profile_chrome", "research", "tmp"}
PRIVATE_SUFFIXES = {".pdf", ".docx", ".xlsx", ".jsonl", ".cbackup", ".log"}
EMAIL = re.compile(rb"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
PHONE = re.compile(rb"(?<!\d)(?:\+?55\s*)?\(?[1-9]\d\)?[\s.-]*9\d{4}[\s.-]*\d{4}(?!\d)")
CPF_CANDIDATE = re.compile(rb"(?<!\d)\d{3}[. -]?\d{3}[. -]?\d{3}[- ]?\d{2}(?!\d)")
SECRET = re.compile(
    rb"(?:sk-(?:proj-|or-)?[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9_]{20,}"
    rb"|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN PRIVATE KEY-----)"
)
HOME_PATH = re.compile(rb"(?:[A-Z]:[/\\]Users[/\\]|/Users/[^/\s]+/)", re.I)
TOKEN_URL = re.compile(rb"[?&](?:token|access_token|refresh_token|code)=[A-Za-z0-9._-]{12,}", re.I)


def git(*args: str) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True
    ).stdout


def valid_cpf(candidate: bytes) -> bool:
    digits = [int(x) for x in candidate if 48 <= x <= 57]
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    for n in (9, 10):
        value = (sum(digits[i] * (n + 1 - i) for i in range(n)) * 10) % 11
        if value == 10:
            value = 0
        if digits[n] != value:
            return False
    return True


def check_path(path: str) -> list[str]:
    posix = path.replace("\\", "/")
    parts = Path(posix).parts
    issues = []
    if parts and parts[0] in PRIVATE_DIRS:
        issues.append("private directory")
    if parts and parts[0] == "profile" and posix != "profile/intake.example.yaml":
        issues.append("candidate profile")
    name = Path(posix).name
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        issues.append("environment file")
    if Path(posix).suffix.lower() in PRIVATE_SUFFIXES:
        issues.append("personal or generated document")
    return issues


def check_content(data: bytes, path: str) -> list[str]:
    issues = []
    # The checker contains literal detection patterns; dependency locks contain
    # numeric hashes that can look like telephone numbers.
    own_source = path == "scripts/check_public_release.py"
    dependency_lock = path.endswith(".lock")
    if not own_source and SECRET.search(data):
        issues.append("possible credential")
    if not own_source and HOME_PATH.search(data):
        issues.append("user home path")
    if TOKEN_URL.search(data):
        issues.append("tokenized URL")
    if not dependency_lock and PHONE.search(data):
        issues.append("Brazilian mobile number")
    if not dependency_lock and any(valid_cpf(m.group()) for m in CPF_CANDIDATE.finditer(data)):
        issues.append("Brazilian CPF")
    for match in EMAIL.finditer(data):
        domain = match.group(1).decode("ascii", "ignore").lower()
        if domain in {"gmail.com", "hotmail.com", "live.com", "outlook.com", "yahoo.com.br"}:
            issues.append("personal email address")
            break
    return issues


def main() -> int:
    findings: set[tuple[str, str]] = set()
    paths = [x.decode("utf-8") for x in git("ls-files", "-co", "--exclude-standard", "-z").split(b"\0") if x]
    for path in paths:
        for issue in check_path(path):
            findings.add((path, issue))
        file = ROOT / path
        if file.is_file():
            for issue in check_content(file.read_bytes(), path):
                findings.add((path, issue))

    for commit in git("rev-list", "--all").decode().splitlines():
        committed = [x.decode("utf-8") for x in git("ls-tree", "-r", "--name-only", "-z", commit).split(b"\0") if x]
        for path in committed:
            for issue in check_path(path):
                findings.add((f"{commit[:8]}:{path}", issue))
            data = git("show", f"{commit}:{path}")
            for issue in check_content(data, path):
                findings.add((f"{commit[:8]}:{path}", issue))

    for path, issue in sorted(findings):
        print(f"{path}: {issue}")
    if findings:
        print(f"Public release check failed: {len(findings)} finding(s).")
        return 1
    print(f"Public release check passed ({len(paths)} working files and Git history).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
