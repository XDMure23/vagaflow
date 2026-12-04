"""Local, versioned LaTeX resumes tied to the exact job they were sent to.

The repository is a *separate local Git repository* below ``data/``. Personal
resumes are intentionally never committed to the upstream application repo.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from agent.db import Database
from agent.models import Status

ROLES = {"coordenador": "Coordenador de TI", "gerente": "Gerente de TI"}
STOPWORDS = {
    "a", "as", "com", "da", "das", "de", "do", "dos", "e", "em", "na", "nas",
    "no", "nos", "o", "os", "ou", "para", "por", "que", "um", "uma", "the",
    "and", "for", "with", "this", "will", "you", "your", "sao", "paulo",
}
FORBIDDEN_LAYOUT = (
    r"\begin{tabular", r"\begin{multicols", r"\begin{minipage",
    r"\includegraphics", r"\begin{tikzpicture",
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tokens(value: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z0-9]{3,}", plain) if w not in STOPWORDS}


def _filename_part(value: str, max_length: int) -> str:
    plain = unicodedata.normalize("NFKD", value)
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    words = re.findall(r"[A-Za-z0-9]+", plain)
    result = ""
    for word in words:
        candidate = f"{result}_{word}" if result else word
        if len(candidate) > max_length:
            break
        result = candidate
    return result or "Curriculo"


class ResumeRepository:
    def __init__(self, db: Database, root: Path, bases: Path, tectonic: str | None = None,
                 require_fact_evidence: bool = False):
        self.db = db
        self.root = Path(root)
        self.bases = Path(bases)
        self.tectonic = tectonic
        self.require_fact_evidence = require_fact_evidence

    def _git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(self.root), *args], capture_output=True, text=True,
            check=True, timeout=30,
        )

    def init(self) -> Path:
        """Create an offline Git repository and snapshot the current ATS bases."""
        (self.root / "bases").mkdir(parents=True, exist_ok=True)
        (self.root / "drafts").mkdir(exist_ok=True)
        (self.root / "versions").mkdir(exist_ok=True)
        if not (self.root / ".git").exists():
            subprocess.run(["git", "init", str(self.root)], check=True, capture_output=True,
                           text=True, timeout=30)
            self._git("config", "user.name", "Resume Repository")
            self._git("config", "user.email", "resume@local.invalid")
        (self.root / ".gitignore").write_text("drafts/\n", encoding="utf-8")
        for role in ROLES:
            for ext in (".tex", ".pdf"):
                source = self.bases / f"{role}{ext}"
                if not source.is_file():
                    raise FileNotFoundError(f"ATS base missing: {source}")
                destination = self.root / "bases" / source.name
                if not destination.exists():
                    shutil.copy2(source, destination)
        self._git("add", ".gitignore", "bases")
        if self._git("status", "--porcelain", "--", ".gitignore", "bases").stdout.strip():
            self._git("commit", "-m", "Snapshot ATS resume bases")
        return self.root

    def sync_bases(self) -> list[str]:
        """Explicitly snapshot changed canonical bases for future drafts."""
        self.init()
        changed = []
        for role in ROLES:
            for ext in (".tex", ".pdf"):
                source = self.bases / f"{role}{ext}"
                destination = self.root / "bases" / source.name
                if _sha(source.read_bytes()) != _sha(destination.read_bytes()):
                    shutil.copy2(source, destination)
                    changed.append(source.name)
        if changed:
            self._git("add", "bases")
            self._git("commit", "-m", "Update ATS resume bases")
        return changed

    def _job(self, job_id: str):
        jobs = self.db.jobs_by_ids([job_id])
        if not jobs:
            raise ValueError(f"Job not found in application database: {job_id}")
        return jobs[0]

    def _draft_dir(self, job_id: str) -> Path:
        # Job IDs may be URLs or contain filesystem separators.
        return self.root / "drafts" / _sha(job_id.encode("utf-8"))[:16]

    def _manifests(self) -> list[dict]:
        result = []
        for path in (self.root / "versions").glob("*/manifest.json"):
            result.append(json.loads(path.read_text(encoding="utf-8")))
        return sorted(result, key=lambda m: m["created_at"], reverse=True)

    def version(self, version_id: str) -> dict:
        path = self.root / "versions" / version_id / "manifest.json"
        if not path.is_file() or not re.fullmatch(r"[a-f0-9]{16}", version_id):
            raise ValueError(f"Unknown resume version: {version_id}")
        return json.loads(path.read_text(encoding="utf-8"))

    def prepare(self, job_id: str, role: str, from_version: str | None = None) -> Path:
        """Create a protected working copy; publishing is a separate step."""
        if role not in ROLES:
            raise ValueError(f"Role must be one of: {', '.join(ROLES)}")
        job = self._job(job_id)
        if job.status == Status.applied.value:
            raise ValueError("This job is already marked applied; its submitted resume is immutable")
        self.init()
        for ext in (".tex", ".pdf"):
            canonical = self.bases / f"{role}{ext}"
            snapshot = self.root / "bases" / canonical.name
            if _sha(canonical.read_bytes()) != _sha(snapshot.read_bytes()):
                raise ValueError("ATS bases changed; run resume-repo sync-bases first")
        parent = self.version(from_version) if from_version else None
        if parent and parent["role"] != role:
            raise ValueError("A version for another role cannot be reused as this base")
        source = (self.root / "versions" / from_version / "resume.tex") if parent else (
            self.root / "bases" / f"{role}.tex"
        )
        draft = self._draft_dir(job_id)
        draft.mkdir(parents=True, exist_ok=True)
        tex = draft / "resume.tex"
        if tex.exists():
            raise FileExistsError(f"Draft already exists; edit or publish it: {tex}")
        shutil.copy2(source, tex)
        brief = {
            "job_id": job.job_id, "company": job.company, "title": job.title,
            "url": job.url, "description": job.description or "", "role": role,
            "parent_version": from_version or "", "source_sha256": _sha(source.read_bytes()),
        }
        (draft / "job.json").write_text(
            json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (draft / "REVIEW.md").write_text(
            "# Revisão desta vaga\n\n"
            f"Empresa: {job.company}\nCargo: {job.title}\nURL: {job.url}\n\n"
            "Ajustar resumo, ordem dos resultados e competências ao anúncio. "
            "Preservar cargos, datas, contato e fatos confirmados. "
            "Diferenciar gestão de operação direta. Conferir a aparência do PDF.\n\n"
            "## Descrição da vaga\n\n" + (job.description or "Descrição ausente no cadastro."),
            encoding="utf-8",
        )
        self.refresh_claim_review(job_id)
        return tex

    def refresh_claim_review(self, job_id: str) -> list[dict]:
        """Create a pending review for each current bullet; edits invalidate it."""
        tex = self._draft_dir(job_id) / "resume.tex"
        if not tex.is_file():
            raise FileNotFoundError("Prepare the resume before reviewing claims")
        body = tex.read_text(encoding="utf-8")
        bullets = re.findall(
            r"\\item(?:\[[^]]*\])?\s*(.*?)(?=\\item|\\end\{itemize\})",
            body, re.DOTALL,
        )
        review = {"tex_sha256": _sha(tex.read_bytes()), "claims": [
            {"text": bullet.strip(), "bullet_sha256": _sha(bullet.strip().encode("utf-8")),
             "fact_ids": [], "reviewed": False} for bullet in bullets
        ]}
        (tex.parent / "claims.json").write_text(
            json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
        return review["claims"]

    def review_claims(self, job_id: str, mappings: list[list[str]]) -> list[dict]:
        """Record explicit N:1 evidence links after the candidate reviews bullets."""
        from agent.resume.facts import FactCatalog, validate_claim_review

        tex = self._draft_dir(job_id) / "resume.tex"
        review_path = tex.parent / "claims.json"
        if not review_path.is_file():
            raise ValueError("Prepare the factual review before linking evidence")
        if json.loads(review_path.read_text(encoding="utf-8"))["tex_sha256"] != _sha(
                tex.read_bytes()):
            raise ValueError("Resume changed; refresh the factual review before linking evidence")
        review = json.loads(review_path.read_text(encoding="utf-8"))
        if len(mappings) != len(review["claims"]):
            raise ValueError("Provide fact IDs for every resume bullet")
        approved = FactCatalog(self.root.parent / "facts.json").approved()
        for claim, ids in zip(review["claims"], mappings):
            if not ids or any(identity not in approved for identity in ids):
                raise ValueError("Each bullet needs at least one approved fact")
            claim["fact_ids"] = list(dict.fromkeys(ids))
            claim["reviewed"] = True
        review_path.write_text(json.dumps(review, ensure_ascii=False, indent=2),
                               encoding="utf-8")
        validate_claim_review(tex, review_path, FactCatalog(self.root.parent / "facts.json"))
        return review["claims"]

    def similar(self, job_id: str, role: str, limit: int = 5) -> list[tuple[float, dict]]:
        """Suggest prior versions by description overlap, never as an ATS score."""
        if role not in ROLES:
            raise ValueError(f"Role must be one of: {', '.join(ROLES)}")
        job = self._job(job_id)
        target = _tokens(f"{job.title} {job.description or ''}")
        scored = []
        for item in self._manifests():
            if item["role"] != role or item["job_id"] == job_id:
                continue
            previous = _tokens(f"{item['title']} {item.get('description', '')}")
            overlap = len(target & previous) / len(target | previous) if target | previous else 0.0
            scored.append((overlap, item))
        return sorted(scored, key=lambda row: row[0], reverse=True)[:limit]

    def _compiler(self) -> str:
        candidate = self.tectonic or os.getenv("TECTONIC_PATH") or shutil.which("tectonic")
        if not candidate:
            raise FileNotFoundError("Tectonic not found; set TECTONIC_PATH or install tectonic")
        if not Path(candidate).is_file() and not shutil.which(candidate):
            raise FileNotFoundError(f"Tectonic not found: {candidate}")
        return candidate

    def _compile(self, tex: Path, output: Path) -> Path:
        with tempfile.TemporaryDirectory(prefix="resume-latex-") as temp:
            work = Path(temp)
            shutil.copy2(tex, work / "resume.tex")
            result = subprocess.run(
                [self._compiler(), "--outdir", str(work), str(work / "resume.tex")],
                capture_output=True, text=True, timeout=120,
            )
            if result.returncode or not (work / "resume.pdf").is_file():
                raise RuntimeError("LaTeX compilation failed: " + result.stderr[-1500:])
            shutil.copy2(work / "resume.pdf", output)
        return output

    def _validate(self, role: str, tex: Path, pdf: Path) -> dict:
        source = tex.read_text(encoding="utf-8")
        if not re.search(r"\\documentclass\[11pt", source):
            raise ValueError("Use the 11pt ATS template for human legibility")
        if any(item in source for item in FORBIDDEN_LAYOUT):
            raise ValueError("ATS layout must stay one column without tables or images")
        reader = PdfReader(pdf)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        base_pdf = self.root / "bases" / f"{role}.pdf"
        base_text = "\n".join(page.extract_text() or "" for page in PdfReader(base_pdf).pages)
        if len(reader.pages) != 2 or len(text.split()) < int(len(base_text.split()) * 0.8):
            raise ValueError("Expected two substantive pages; compare against the ATS base")
        if "\ufffd" in text or ROLES[role] not in text:
            raise ValueError("PDF text or target title could not be extracted cleanly")
        for pattern in (r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",
                        r"\(\d{2}\)\s*\d{4,5}-\d{4}"):
            original = re.search(pattern, base_text)
            if not original or original.group() not in text:
                raise ValueError("Contact information differs from the verified ATS base")
        return {"pages": len(reader.pages), "words": len(text.split()),
                "base_words": len(base_text.split())}

    def publish(self, job_id: str, note: str = "") -> dict:
        """Compile, check and commit an immutable version; then bind it to the job."""
        job = self._job(job_id)
        if job.status == Status.applied.value:
            raise ValueError("Cannot replace the resume of an already submitted application")
        draft = self._draft_dir(job_id)
        meta_path, tex = draft / "job.json", draft / "resume.tex"
        if not meta_path.is_file() or not tex.is_file():
            raise FileNotFoundError("Prepare this job before publishing a resume")
        brief = json.loads(meta_path.read_text(encoding="utf-8"))
        if brief["job_id"] != job_id:
            raise ValueError("Draft is bound to a different job")
        if self.require_fact_evidence:
            from agent.resume.facts import FactCatalog, validate_claim_review

            review = draft / "claims.json"
            if not review.is_file():
                raise ValueError("Factual review is required before publishing")
            validate_claim_review(tex, review, FactCatalog(self.root.parent / "facts.json"))
        tex_bytes = tex.read_bytes()
        review_bytes = (draft / "claims.json").read_bytes() if self.require_fact_evidence else b""
        version_id = _sha(job_id.encode("utf-8") + b"\0" + tex_bytes + review_bytes)[:16]
        destination = self.root / "versions" / version_id
        if destination.exists():
            manifest = self.version(version_id)
            if (manifest["job_id"] != job_id
                    or _sha((destination / "resume.tex").read_bytes()) != manifest["tex_sha256"]
                    or _sha((destination / "resume.pdf").read_bytes()) != manifest["pdf_sha256"]):
                raise ValueError("Existing published version has changed")
            relative = str(destination.relative_to(self.root))
            if not self._git("ls-files", "--", relative).stdout.strip():
                self._git("add", relative)
                self._git("commit", "-m", f"Resume for {job.company}: {job.title}")
        else:
            with tempfile.TemporaryDirectory(prefix="resume-publish-") as temp:
                rendered = self._compile(tex, Path(temp) / "resume.pdf")
                quality = self._validate(brief["role"], tex, rendered)
                destination.mkdir(parents=True)
                shutil.copy2(tex, destination / "resume.tex")
                shutil.copy2(rendered, destination / "resume.pdf")
                if self.require_fact_evidence:
                    shutil.copy2(draft / "claims.json", destination / "claims.json")
            manifest = {
                "version_id": version_id, "created_at": datetime.now(timezone.utc).isoformat(),
                "job_id": job_id, "company": job.company, "title": job.title,
                "url": job.url, "description": job.description or "", "role": brief["role"],
                "parent_version": brief["parent_version"], "note": note,
                "source_sha256": brief["source_sha256"],
                "tex_sha256": _sha((destination / "resume.tex").read_bytes()),
                "pdf_sha256": _sha((destination / "resume.pdf").read_bytes()),
                "quality": quality,
            }
            if self.require_fact_evidence:
                manifest["claims_sha256"] = _sha((destination / "claims.json").read_bytes())
            (destination / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self._git("add", str(destination.relative_to(self.root)))
            self._git("commit", "-m", f"Resume for {job.company}: {job.title}")
        self.db.update(
            job_id, resume_path=str(destination / "resume.pdf"),
            resume_version_id=version_id, use_master_resume=False,
            status=Status.generated.value, approved=True,
        )
        return manifest

    def verify_binding(self, job) -> Path:
        """Verify the immutable PDF, then return an identical, clearly named upload copy."""
        manifest = self.version(job.resume_version_id)
        expected = self.root / "versions" / job.resume_version_id / "resume.pdf"
        if manifest["job_id"] != job.job_id or Path(job.resume_path).resolve() != expected.resolve():
            raise ValueError("Resume version is bound to another job or path")
        tex = expected.with_suffix(".tex")
        if (not expected.is_file() or not tex.is_file()
                or _sha(expected.read_bytes()) != manifest["pdf_sha256"]
                or _sha(tex.read_bytes()) != manifest["tex_sha256"]):
            raise ValueError("Published resume is missing or has changed")
        if manifest.get("claims_sha256"):
            claims = expected.with_name("claims.json")
            if not claims.is_file() or _sha(claims.read_bytes()) != manifest["claims_sha256"]:
                raise ValueError("Factual review is missing or changed")
        try:
            first_line = (PdfReader(expected).pages[0].extract_text() or "").splitlines()[0]
        except (IndexError, ValueError, OSError, PdfReadError):
            first_line = "Curriculo"
        name = _filename_part(first_line, 36)
        company_name = manifest.get("company", job.company)
        company = _filename_part(company_name, 24)
        title = manifest.get("title", job.title)
        if title.casefold().startswith(company_name.casefold()):
            title = re.sub(r"^\s*(?:[|:\-]|\bI\b)?\s*", "", title[len(company_name):])
        title = re.sub(r"\([AaOo]\)", "", title)
        title = _filename_part(title, 64)
        filename = f"{name}_{company}_{title}_{job.resume_version_id[:8]}.pdf"
        upload = self.root.parent / "resume_uploads" / job.resume_version_id / filename
        upload.parent.mkdir(parents=True, exist_ok=True)
        if not upload.exists() or _sha(upload.read_bytes()) != manifest["pdf_sha256"]:
            shutil.copy2(expected, upload)
        return upload
