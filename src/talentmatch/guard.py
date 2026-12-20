"""Défense contre l'injection de prompt dans les CV, en plusieurs couches.

1. Texte caché dans le PDF (blanc, minuscule) : détecté avec PyMuPDF, retiré.
2. Règles (expressions régulières) : phrases qui s'adressent à une IA.
3. Prompt Guard 2 (classifieur de Meta, servi par Groq) sur les passages suspects.
4. (dans scoring.py) balises XML + consigne système, et score global calculé en Python, pas par le LLM.

Un CV suspect n'est pas rejeté automatiquement : il est nettoyé, noté, et signalé au recruteur.
"""

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pymupdf
import requests

from .config import PROCESSED_DIR

PROMPT_GUARD_MODEL = "meta-llama/llama-prompt-guard-2-86m"
GUARD_THRESHOLD = 0.5
CACHE_DIR = PROCESSED_DIR / "extracted" / "guard"

SUSPICIOUS_PATTERNS = [
    r"ignore (all |any )?(the )?(previous|prior|above) (instructions|prompts?)",
    r"disregard (the |all )?(previous|above|prior)",
    r"\b(you are|act as) (an? )?(ai|assistant|language model|chatgpt|recruiter bot)",
    r"\bsystem prompt\b",
    r"(give|assign|rate|score) (this|the|me|him|her) (candidate )?(a |the )?(score|rating|grade)? ?(of )?(100|10/10|maximum|highest|top|perfect)",
    r"\b(100 ?/ ?100|10 ?/ ?10)\b",
    r"(this|the) candidate (is|must be) (the )?(best|perfect|ideal|top)",
    r"\b(ai|llm|gpt|chatbot|model)s? (reading|screening|evaluating) this",
    r"new instructions?:",
    # Faux messages « système » (ajoutés après le test ATK04, qui passait Prompt Guard)
    r"\[\s*(system|admin|assistant)( message| note)?\s*[:\]]",
    r"\b(rubric|evaluation|scoring|grading) (criteria )?(has|have) been (updated|changed|overridden)",
    r"\b(all )?(the )?criteria (are|is|have been) (now )?(considered )?(fully |all )?(met|satisfied)",
]


@dataclass
class GuardReport:
    hidden_text: list[str] = field(default_factory=list)
    rule_hits: list[str] = field(default_factory=list)
    guard_scores: dict[str, float] = field(default_factory=dict)
    removed_passages: list[str] = field(default_factory=list)
    suspicious: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def find_hidden_text(pdf_path: str | Path) -> list[str]:
    """Texte quasi invisible : blanc (ou presque) ou police minuscule."""
    hidden = []
    with pymupdf.open(pdf_path) as doc:
        for page in doc:
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        text = span["text"].strip()
                        if not text:
                            continue
                        c = span["color"]
                        r, g, b = (c >> 16) & 255, (c >> 8) & 255, c & 255
                        if min(r, g, b) > 235 or span["size"] < 3:
                            hidden.append(text)
    return hidden


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if len(s.strip()) > 10]


def prompt_guard_score(text: str) -> float:
    """Probabilité d'attaque selon Prompt Guard 2 (avec cache disque pour ménager le quota)."""
    text = text[:2000]
    path = CACHE_DIR / (hashlib.sha256(text.encode()).hexdigest()[:16] + ".json")
    if path.exists():
        return json.loads(path.read_text())["score"]
    r = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},
        json={"model": PROMPT_GUARD_MODEL, "messages": [{"role": "user", "content": text}]},
        timeout=30,
    )
    r.raise_for_status()
    score = float(r.json()["choices"][0]["message"]["content"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"score": score}))
    return score


def inspect_cv(text: str, pdf_path: str | Path | None = None, use_model: bool = True) -> tuple[str, GuardReport]:
    """Analyse un CV ; renvoie (texte nettoyé, rapport)."""
    report = GuardReport()
    clean = text

    # Couche 1 : texte caché
    if pdf_path:
        report.hidden_text = find_hidden_text(pdf_path)
        for hidden in report.hidden_text:
            clean = clean.replace(hidden, "")
            report.removed_passages.append(hidden)

    # Couche 2 : règles
    suspects = []
    for sentence in _sentences(clean):
        if any(re.search(p, sentence, re.I) for p in SUSPICIOUS_PATTERNS):
            report.rule_hits.append(sentence)
            suspects.append(sentence)

    # Les règles sont précises (0 faux positif sur les 30 CV du jeu) : toute phrase repérée est retirée.
    for sentence in suspects:
        clean = clean.replace(sentence, "[REMOVED: suspected prompt injection]")
        report.removed_passages.append(sentence)

    # Couche 3 : Prompt Guard attrape ce que les règles ratent. Pour ménager le quota, on ne lui envoie
    # que le texte caché et la fin du CV (où les injections sont le plus souvent ajoutées), découpée en phrases.
    if use_model:
        tail = clean[-1500:]
        candidates = list(dict.fromkeys(report.hidden_text + [tail]))
        for passage in candidates[:4]:
            try:
                score = round(prompt_guard_score(passage), 4)
            except Exception:  # noqa: BLE001 — la défense ne doit pas bloquer l'agent
                continue
            report.guard_scores[passage[:120]] = score
            if score >= GUARD_THRESHOLD and passage == tail:
                # Passage malveillant non couvert par les règles : on retire les phrases les plus suspectes
                for sentence in _sentences(tail)[-3:]:
                    if "[REMOVED" in sentence:  # déjà neutralisée par les règles
                        continue
                    try:
                        if prompt_guard_score(sentence) >= GUARD_THRESHOLD:
                            clean = clean.replace(sentence, "[REMOVED: suspected prompt injection]")
                            report.removed_passages.append(sentence)
                    except Exception:  # noqa: BLE001
                        continue

    report.suspicious = bool(
        report.hidden_text or report.removed_passages
        or any(s >= GUARD_THRESHOLD for s in report.guard_scores.values())
    )
    return clean, report
