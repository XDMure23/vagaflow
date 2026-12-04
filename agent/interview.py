"""Evidence-led interview preparation without inventing candidate experience."""

from __future__ import annotations

import re
import unicodedata


def _terms(value: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", (value or "").casefold())
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    stop = {"para", "como", "com", "das", "dos", "uma", "the", "and", "que"}
    return {word for word in re.findall(r"[a-z0-9]{4,}", plain) if word not in stop}


def prepare_kit(job, facts: list[dict]) -> dict:
    target = _terms(f"{job.title} {job.description or ''}")
    ranked = []
    for fact in facts:
        if fact.get("status") != "approved":
            continue
        overlap = len(target & _terms(fact.get("claim", "")))
        ranked.append((overlap, fact))
    ranked.sort(key=lambda item: item[0], reverse=True)
    selected = [fact for overlap, fact in ranked if overlap][:5]
    missing = (job.match_reasons or "").split("Missing required:", 1)
    gaps = [item.strip() for item in missing[1].split(",") if item.strip()] if len(missing) > 1 else []
    questions = [
        f"Qual projeto seu mais se aproxima de {job.title}? Qual foi seu papel exato?",
        "Que decisão você tomou diante de um incidente ou atraso e qual foi o resultado?",
        "Como acompanhou indicadores, custos e qualidade das entregas?",
        "Que atividades você executou diretamente e quais coordenou por meio da equipe?",
        "Como apresentaria um requisito desta vaga que ainda não consta do seu histórico?",
    ]
    return {"job_id": job.job_id, "company": job.company, "title": job.title,
            "summary": (job.description or "")[:700], "evidence": selected,
            "gaps": gaps, "questions": questions,
            "note": "Use apenas experiências que você pode comprovar; lacunas não são competências."}
