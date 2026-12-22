"""Traçage LangSmith (module 3), sans donnée personnelle.

Activé si LANGSMITH_TRACING=true et LANGSMITH_API_KEY sont dans .env. Deux protections :
  1. l'extraction du profil, seule étape qui lit le CV complet, n'est pas tracée (`untraced`) ;
  2. le nom, l'e-mail, le téléphone et la ville trouvés dans un CV sont masqués dans toutes les autres traces.
"""

import dataclasses
import os
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import langsmith

from .anonymize import EMAIL_RE, PHONE_RE
from .schemas import PersonalInfo

MASK = "[masqué]"
_known: set[str] = set()   # valeurs personnelles rencontrées depuis le démarrage


def enabled() -> bool:
    return os.getenv("LANGSMITH_TRACING", "").lower() == "true" and bool(os.getenv("LANGSMITH_API_KEY"))


def remember(personal: PersonalInfo) -> None:
    """Retient les données personnelles d'un CV pour les masquer dans les traces."""
    values = [personal.name, personal.email, personal.phone, personal.location, *(personal.name or "").split()]
    _known.update(v.strip() for v in values if v and len(v.strip()) > 2)


def mask(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        value = PHONE_RE.sub(MASK, EMAIL_RE.sub(MASK, value))
        if _known:
            words = "|".join(re.escape(v) for v in sorted(_known, key=len, reverse=True))
            value = re.sub(rf"(?<!\w)(?:{words})(?!\w)", MASK, value, flags=re.I)
        return value
    if isinstance(value, dict):
        return {mask(str(k)): mask(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [mask(v) for v in value]
    if not isinstance(value, type):
        if hasattr(value, "model_dump"):   # messages LangChain, objets Pydantic
            return mask(value.model_dump())
        if dataclasses.is_dataclass(value):   # Command et Send de LangGraph
            return {f.name: mask(getattr(value, f.name)) for f in dataclasses.fields(value)}
    return mask(str(value))   # type inconnu : jamais envoyé tel quel


class MaskingClient(langsmith.Client):
    """`hide_inputs` et `hide_outputs` ne couvrent ni les messages d'erreur ni les événements : on les masque ici."""

    def create_run(self, *args: Any, **kwargs: Any) -> None:
        super().create_run(*args, **_mask_rest(kwargs))

    def update_run(self, *args: Any, **kwargs: Any) -> None:
        super().update_run(*args, **_mask_rest(kwargs))


def _mask_rest(kwargs: dict) -> dict:
    return {k: mask(v) if k in ("error", "events") else v for k, v in kwargs.items()}


def setup(make_client: Callable = MaskingClient) -> bool:
    """À appeler au démarrage. Renvoie True si les traces sont envoyées à LangSmith."""
    if not enabled():
        langsmith.configure(enabled=False)
        return False
    client = make_client(hide_inputs=mask, hide_outputs=mask, hide_metadata=mask)
    langsmith.configure(client=client, enabled=True, project_name=os.getenv("LANGSMITH_PROJECT", "talentmatch"))
    return True


def untraced() -> AbstractContextManager:
    return langsmith.tracing_context(enabled=False)
