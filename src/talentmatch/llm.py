"""Appels LLM robustes et économes : gestion des quotas Groq, bascule de modèle, cache disque.

Quotas Groq gratuits (par modèle) : 8 000 tokens/minute, 100 requêtes/jour, 200 000 tokens/jour.
  - limite « par minute » atteinte → on attend puis on réessaie le même modèle ;
  - limite « par jour » atteinte   → on bascule sur l'autre modèle (gpt-oss-120b ↔ gpt-oss-20b) ;
  - JSON invalide                  → nouvel essai, puis l'autre modèle.
"""

import hashlib
import json
import os
import time
from collections.abc import Callable
from typing import Any

from .config import cache_file, get_llm

MINUTE_WAIT_SECONDS = 20


def is_rate_limit(e: Exception) -> bool:
    return "rate_limit" in str(e).lower() or "429" in str(e)


def is_daily_limit(e: Exception) -> bool:
    msg = str(e)
    return "per day" in msg or "(TPD)" in msg or "(RPD)" in msg


def invoke_resilient(run: Callable[[Any], Any], fast: bool) -> tuple[Any, bool]:
    """`run(llm)` fait l'appel et lève une exception si le résultat est invalide.
    Renvoie (résultat, modèle_rapide_utilisé)."""
    last_error: Exception | None = None
    exhausted: set[bool] = set()
    models = (fast, fast, not fast, not fast)
    if os.getenv("TALENTMATCH_NO_FALLBACK") == "1":   # évaluation : ne pas mélanger deux modèles
        models = (fast, fast)
    for use_fast in models:
        if use_fast in exhausted:
            continue
        for _ in range(3):  # attentes successives si la limite par minute est atteinte
            try:
                return run(get_llm(fast=use_fast).bind(reasoning_effort="low")), use_fast
            except Exception as e:  # noqa: BLE001
                last_error = e
                if is_rate_limit(e) and not is_daily_limit(e):
                    time.sleep(MINUTE_WAIT_SECONDS)
                    continue
                if is_daily_limit(e):
                    exhausted.add(use_fast)
                break
    raise last_error  # type: ignore[misc]


def structured_call(prompt, schema, variables: dict, *, fast: bool = False, version: str = "",
                    use_cache: bool = True):
    """Renvoie (objet Pydantic, meta)."""
    key = hashlib.sha256(f"{version}|{schema.__name__}|{json.dumps(variables, sort_keys=True, default=str)}"
                         .encode()).hexdigest()[:16]
    path = cache_file("llm", f"{key}.json")
    if use_cache and path.exists():
        return schema.model_validate_json(path.read_text(encoding="utf-8")), {"cached": True}

    def run(llm):
        out = (prompt | llm.with_structured_output(schema, method="json_schema", include_raw=True)).invoke(variables)
        if out.get("parsing_error") or out.get("parsed") is None:
            raise ValueError(f"Sortie LLM invalide : {out.get('parsing_error')}")
        return out

    t0 = time.perf_counter()
    out, used_fast = invoke_resilient(run, fast)
    usage = out["raw"].usage_metadata or {}
    meta = {"cached": False, "seconds": round(time.perf_counter() - t0, 2), "version": version,
            "model_fast": used_fast, "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens")}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(out["parsed"].model_dump_json(indent=2), encoding="utf-8")
    return out["parsed"], meta


def text_call(prompt, variables: dict, *, fast: bool = False, version: str = "", use_cache: bool = True) -> str:
    """Appel LLM en texte libre, avec cache."""
    key = hashlib.sha256(f"{version}|text|{json.dumps(variables, sort_keys=True, default=str)}".encode()).hexdigest()[:16]
    path = cache_file("llm", f"{key}.txt")
    if use_cache and path.exists():
        return path.read_text(encoding="utf-8")

    def run(llm):
        text = (prompt | llm).invoke(variables).content
        if not text.strip():
            raise ValueError("Réponse vide")
        return text

    text, _ = invoke_resilient(run, fast)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text
