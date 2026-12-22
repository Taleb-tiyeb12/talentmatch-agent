"""Chaîne complète pour un CV : lecture → défense → extraction → anonymisation → notation vérifiée.

C'est le « worker » que le graphe LangGraph (jour 3) appellera en parallèle pour chaque CV.
"""

from pathlib import Path

from .anonymize import anonymize_text
from .criteria import edit_mode
from .extract import parse_cv, read_pdf_text
from .guard import inspect_cv
from .schemas import OfferCriteria
from .scoring import reweight, score_cv


def evaluate_cv(pdf_path: str | Path, offer: OfferCriteria, *, anonymize: bool = True,
                reflection: bool = True, use_guard: bool = True, base_offer: OfferCriteria | None = None) -> dict:
    """`base_offer` : critères d'origine, si le recruteur les a modifiés (évite de noter à nouveau)."""
    raw_text = read_pdf_text(pdf_path)

    # 1. Défense contre l'injection (avant tout appel au LLM)
    if use_guard:
        text, guard = inspect_cv(raw_text, pdf_path)
        guard_report = guard.to_dict()
    else:
        text, guard_report = raw_text, None

    # 2. Extraction structurée (profil affiché au recruteur)
    profile, _ = parse_cv(text)

    # 3. Anonymisation du texte envoyé à la notation
    removed = []
    if anonymize:
        text, removed = anonymize_text(text, profile.personal)

    # 4. Notation + vérification + reflection
    if base_offer and edit_mode(base_offer, offer) == "weights":
        evaluation = reweight(score_cv(text, base_offer, reflection=reflection), offer)
    else:
        evaluation = score_cv(text, offer, reflection=reflection)

    return {
        "file": Path(pdf_path).name,
        "profile": profile.model_dump(),
        "anonymized_text": text,
        "anonymization": removed,
        "guard": guard_report,
        "evaluation": evaluation,
    }
