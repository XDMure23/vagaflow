"""Encrypted, portable backup of one candidate's private profile and history."""

from __future__ import annotations

import base64
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"CANDIDATE-BUNDLE-v1\n"


def _cipher(password: str, salt: bytes) -> Fernet:
    if not password:
        raise ValueError("A backup password is required")
    key = Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(password.encode("utf-8"))
    return Fernet(base64.urlsafe_b64encode(key))


def _files(root: Path):
    profile = root / "profile"
    data = root / "data"
    for path in (profile / "intake.yaml", profile / "consent.yaml",
                 profile / "learned_answers.yaml",
                 profile / "CURRENT_RESUMES.md"):
        if path.is_file():
            yield path
    for pattern in ("DOSSIE*.txt", "*.pdf", "*.docx", "*.tex"):
        yield from (p for p in profile.glob(pattern) if p.is_file())
    for folder in (profile / "ats", profile / "archive", data / "resume_repository"):
        if folder.is_dir():
            yield from (p for p in folder.rglob("*") if p.is_file() and ".git" not in p.parts)


def export_bundle(root: Path, destination: Path, password: str) -> int:
    """Encrypt profile, versioned resumes, and a consistent SQLite snapshot."""
    root, destination = root.resolve(), destination.resolve()
    if destination.exists():
        raise FileExistsError(destination)
    files = sorted(set(_files(root)))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps({
            "format": 1, "created_at": datetime.now(timezone.utc).isoformat(),
            "files": [p.relative_to(root).as_posix() for p in files],
            "includes_browser_credentials": False,
        }))
        for path in files:
            archive.write(path, path.relative_to(root).as_posix())
        source_db = root / "data" / "state.db"
        if source_db.is_file():
            with tempfile.TemporaryDirectory() as temp:
                snapshot = Path(temp) / "state.db"
                with sqlite3.connect(source_db) as source, sqlite3.connect(snapshot) as target:
                    source.backup(target)
                archive.write(snapshot, "data/state.db")
    salt = os.urandom(16)
    payload = MAGIC + salt + _cipher(password, salt).encrypt(buffer.getvalue())
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    return len(files) + int((root / "data" / "state.db").is_file())


def import_bundle(source: Path, destination: Path, password: str) -> int:
    """Restore into a clean project copy without replacing candidate files."""
    destination = destination.resolve()
    payload = source.read_bytes()
    if not payload.startswith(MAGIC) or len(payload) < len(MAGIC) + 16:
        raise ValueError("Not a candidate backup")
    salt = payload[len(MAGIC):len(MAGIC) + 16]
    try:
        plain = _cipher(password, salt).decrypt(payload[len(MAGIC) + 16:])
    except InvalidToken as exc:
        raise ValueError("Wrong password or damaged backup") from exc
    with zipfile.ZipFile(io.BytesIO(plain)) as archive:
        entries = [name for name in archive.namelist() if name != "manifest.json"]
        if sum(archive.getinfo(name).file_size for name in entries) > 500 * 1024 * 1024:
            raise ValueError("Backup is too large to import safely")
        for name in entries:
            path = PurePosixPath(name)
            if (path.is_absolute() or ".." in path.parts or
                    not path.parts or path.parts[0] not in {"profile", "data"}):
                raise ValueError("Unsafe backup entry")
            if name.startswith("data/") and name != "data/state.db" \
                    and not name.startswith("data/resume_repository/"):
                raise ValueError("Unexpected data entry")
            target = destination.joinpath(*path.parts).resolve()
            if not target.is_relative_to(destination):
                raise ValueError("Unsafe backup path")
            if target.exists():
                raise FileExistsError(f"Candidate file already exists: {target}")
        destination.mkdir(parents=True, exist_ok=True)
        for name in entries:
            target = destination.joinpath(*PurePosixPath(name).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(name))
    return len(entries)


def scaffold_candidate(project_root: Path, destination: Path) -> Path:
    """Create a blank intake for a different candidate, without copying facts."""
    destination = destination.resolve()
    intake = destination / "profile" / "intake.yaml"
    if intake.exists():
        raise FileExistsError(intake)
    example = project_root / "profile" / "intake.example.yaml"
    intake.parent.mkdir(parents=True, exist_ok=True)
    intake.write_bytes(example.read_bytes())
    return intake
