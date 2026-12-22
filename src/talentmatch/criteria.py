"""Critères modifiés par le recruteur avant la notation (Python, sans LLM).

Changer un poids, une importance ou retirer un critère ne change pas les notes par critère : on réutilise
la notation faite avec les critères d'origine et on recalcule seulement le score global. Ajouter un critère
ou modifier son texte demande une nouvelle notation par le LLM.
"""

import re

from .schemas import Criterion, OfferCriteria

MAX_CRITERIA = 12
MAX_NAME = 80
MAX_DESCRIPTION = 300

# Même interdiction que dans le prompt d'extraction : aucun critère discriminant.
PROTECTED = re.compile(
    r"\b(age|âge|gender|genre|sex|sexe|religion|religious|religieu\w*|nationality|nationalité|national origin|"
    r"origine ethnique|ethni\w*|racial\w*|marital|matrimonial\w*|pregnan\w*|enceinte|grossesse|"
    r"disabilit\w*|handicap\w*)\b", re.I)


def clean_criteria(criteria: list[Criterion]) -> list[Criterion]:
    """Nettoie et contrôle les critères saisis. Lève ValueError avec un message pour le recruteur."""
    if not 1 <= len(criteria) <= MAX_CRITERIA:
        raise ValueError(f"Gardez entre 1 et {MAX_CRITERIA} critères.")
    cleaned, seen = [], set()
    for c in criteria:
        name = " ".join(c.name.split())
        description = " ".join(c.description.split()) or name
        if not name:
            raise ValueError("Un critère n'a pas de nom.")
        if len(name) > MAX_NAME or len(description) > MAX_DESCRIPTION:
            raise ValueError(f"Critère trop long : « {name[:40]}… » ({MAX_NAME} caractères pour le nom, "
                             f"{MAX_DESCRIPTION} pour la description).")
        if name.lower() in seen:
            raise ValueError(f"Le critère « {name} » est présent deux fois.")
        found = PROTECTED.search(f"{name} {description}")
        if found:
            raise ValueError(f"Critère refusé : « {name} » contient « {found.group()} ». "
                             "Un critère discriminant ne peut pas servir à noter un candidat.")
        seen.add(name.lower())
        cleaned.append(c.model_copy(update={"name": name, "description": description}))
    return cleaned


def edit_mode(base: OfferCriteria, edited: OfferCriteria) -> str:
    """'none' : rien n'a changé ; 'weights' : les notes sont réutilisables ; 'full' : il faut noter à nouveau."""
    if edited.criteria == base.criteria:
        return "none"
    texts = {(c.name, c.description) for c in base.criteria}
    return "weights" if all((c.name, c.description) in texts for c in edited.criteria) else "full"
