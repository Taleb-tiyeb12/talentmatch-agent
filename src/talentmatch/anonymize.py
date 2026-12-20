"""Anonymisation du CV avant notation (équité + RGPD).

On retire du texte tout ce qui pourrait biaiser la notation : nom, e-mail, téléphone, adresse,
année de naissance. Les valeurs viennent de l'extraction (bloc `personal`), complétées par des
expressions régulières pour ce que le LLM aurait manqué.
"""

import re

from .schemas import PersonalInfo

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"(?:\+\d{1,3}[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]\d{4}\b|\+\d{1,3}(?:[\s.]?\d{1,3}){4,6}")
BIRTH_RE = re.compile(r"\b(born|birth(?:\s*date)?|date of birth|DOB|age)\b[:\s]*\d{2,4}", re.I)


def anonymize_text(text: str, personal: PersonalInfo | None = None) -> tuple[str, list[str]]:
    """Renvoie (texte anonymisé, liste de ce qui a été retiré)."""
    removed: list[str] = []

    def sub(pattern: str | re.Pattern, repl: str, label: str, flags=0) -> None:
        nonlocal text
        new_text, n = re.subn(pattern, repl, text, flags=flags) if isinstance(pattern, str) \
            else pattern.subn(repl, text)
        if n:
            removed.append(f"{label} ×{n}")
            text = new_text

    if personal:
        if personal.name:
            sub(re.escape(personal.name), "[CANDIDATE]", "nom", re.I)
            for part in personal.name.split():
                if len(part) > 2:
                    sub(rf"\b{re.escape(part)}\b", "[CANDIDATE]", "partie du nom", re.I)
        if personal.location:
            sub(re.escape(personal.location), "[LOCATION]", "adresse", re.I)
    sub(EMAIL_RE, "[EMAIL]", "e-mail")
    sub(BIRTH_RE, "[BIRTH DATE]", "date de naissance")
    sub(PHONE_RE, "[PHONE]", "téléphone")
    return text, removed
