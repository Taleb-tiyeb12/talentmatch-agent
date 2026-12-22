"""Extraction structurée : PDF/texte → CVProfile / OfferCriteria, avec cache disque.

Le cache évite de rappeler le LLM pour un document déjà traité (quota Groq : 100 requêtes/jour/modèle).
"""

import hashlib
import json
import time
from pathlib import Path

import pymupdf

from . import prompts, tracing
from .config import cache_file
from .llm import invoke_resilient
from .schemas import CVProfile, OfferCriteria



def read_pdf_text(source: str | Path | bytes) -> str:
    """`source` : chemin du fichier ou contenu du PDF."""
    with (pymupdf.open(stream=source, filetype="pdf") if isinstance(source, bytes) else pymupdf.open(source)) as doc:
        return "\n".join(page.get_text() for page in doc).strip()


def offer_to_text(offer: dict) -> str:
    """Met en forme une offre du jeu Kaggle en texte lisible."""
    parts = [f"Title: {offer['title']}"]
    for key, label in [("location", "Location"), ("employment_type", "Employment type"),
                       ("required_experience", "Experience level"), ("required_education", "Education"),
                       ("industry", "Industry"), ("function", "Function")]:
        if offer.get(key):
            parts.append(f"{label}: {offer[key]}")
    for key, label in [("company_profile", "About the company"), ("description", "Description"),
                       ("requirements", "Requirements")]:
        if offer.get(key):
            parts.append(f"\n{label}:\n{offer[key]}")
    return "\n".join(parts)


def _cache_path(kind: str, text: str, version: str) -> Path:
    digest = hashlib.sha256(f"{version}\n{text}".encode()).hexdigest()[:16]
    return cache_file(kind, f"{digest}.json")


def _extract(kind: str, schema, prompt, version: str, variables: dict, text: str, fast: bool):
    path = _cache_path(kind, text, version)
    if path.exists():
        return schema.model_validate_json(path.read_text(encoding="utf-8")), {"cached": True}

    t0 = time.perf_counter()

    def run(llm):
        out = (prompt | llm.with_structured_output(schema, method="json_schema", include_raw=True)).invoke(variables)
        if out.get("parsing_error") or out.get("parsed") is None:
            raise ValueError(f"Sortie LLM invalide : {out.get('parsing_error')}")
        return out

    out, _ = invoke_resilient(run, fast)
    result = out["parsed"]
    usage = (out["raw"].usage_metadata or {}) if out.get("raw") else {}
    meta = {"cached": False, "seconds": round(time.perf_counter() - t0, 2),
            "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
            "prompt_version": version}

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return result, meta


def parse_cv(cv_text: str, fast: bool = True) -> tuple[CVProfile, dict]:
    with tracing.untraced():   # seul prompt qui contient l'identité du candidat
        profile, meta = _extract("cv", CVProfile, prompts.CV_EXTRACTION, prompts.CV_EXTRACTION_VERSION,
                                 {"cv_text": cv_text}, cv_text, fast)
    tracing.remember(profile.personal)
    return profile, meta


def parse_offer(offer_text: str, fast: bool = False) -> tuple[OfferCriteria, dict]:
    return _extract("offer", OfferCriteria, prompts.OFFER_EXTRACTION, prompts.OFFER_EXTRACTION_VERSION,
                    {"offer_text": offer_text}, offer_text, fast)
