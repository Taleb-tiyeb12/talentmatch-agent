"""Notation d'un CV anonymisé pour une offre, avec preuves vérifiées (pattern Reflection).

Boucle :  noter (LLM)  →  vérifier (Python)  →  si problème : renvoyer les problèmes au LLM (max 2 fois)
          →  correction finale en Python (aucune citation non vérifiée ne survit).

Le score global est calculé en Python à partir des scores par critère et des poids de l'offre :
le LLM ne peut donc pas « décider » d'un score global (défense supplémentaire contre l'injection).
"""

import difflib
import hashlib
import json
import re
import time

from . import prompts
from .config import LLM_MODEL, LLM_MODEL_FAST, cache_file
from .llm import invoke_resilient
from .schemas import CVEvaluation, OfferCriteria

MAX_REVISIONS = 2
MIN_QUOTE_MATCH = 0.9  # part de la citation qui doit se retrouver telle quelle dans le CV


# ─── Vérification (Python, sans LLM) ────────────────────────────────
def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+#.]", " ", text.lower())).strip()


def quote_in_text(quote: str, text_norm: str) -> bool:
    q = _normalize(quote)
    if not q:
        return False
    if q in text_norm:
        return True
    m = difflib.SequenceMatcher(None, q, text_norm, autojunk=False).find_longest_match(0, len(q), 0, len(text_norm))
    return m.size / len(q) >= MIN_QUOTE_MATCH


def verify(evaluation: CVEvaluation, offer: OfferCriteria, cv_text: str) -> list[str]:
    """Liste des problèmes trouvés (vide = évaluation valide)."""
    issues = []
    text_norm = _normalize(cv_text)
    expected = [c.name for c in offer.criteria]
    if len(evaluation.scores) != len(expected):
        issues.append(f"Expected {len(expected)} criteria scores ({expected}), got {len(evaluation.scores)}.")
    for s in evaluation.scores:
        for quote in s.evidence:
            if not quote_in_text(quote, text_norm):
                issues.append(f"[{s.criterion}] quote not found in the resume: \"{quote}\"")
        if s.score >= 3 and not s.evidence:
            issues.append(f"[{s.criterion}] score {s.score} has no supporting quote.")
    return issues


def enforce(evaluation: CVEvaluation, cv_text: str) -> tuple[CVEvaluation, list[str]]:
    """Dernier filet : retire les citations introuvables et remet à 0 un score sans preuve."""
    corrections = []
    text_norm = _normalize(cv_text)
    for s in evaluation.scores:
        kept = [q for q in s.evidence if quote_in_text(q, text_norm)]
        if len(kept) < len(s.evidence):
            corrections.append(f"[{s.criterion}] {len(s.evidence) - len(kept)} citation(s) non vérifiée(s) retirée(s)")
            s.evidence = kept
        if s.score > 0 and not s.evidence:
            corrections.append(f"[{s.criterion}] score {s.score} → 0 (aucune preuve vérifiable)")
            s.score = 0
    return evaluation, corrections


# ─── Score global (Python) ──────────────────────────────────────────
def aggregate(evaluation: CVEvaluation, offer: OfferCriteria) -> dict:
    by_name = {s.criterion.strip().lower(): s for s in evaluation.scores}
    details = []
    for i, c in enumerate(offer.criteria):
        s = by_name.get(c.name.strip().lower())
        if s is None and i < len(evaluation.scores):
            s = evaluation.scores[i]  # repli : même ordre que les critères
        details.append({"criterion": c.name, "importance": c.importance, "weight": c.weight,
                        "score": s.score if s else 0,
                        "evidence": s.evidence if s else [], "justification": s.justification if s else ""})
    return _summarize(details)


def reweight(evaluation: dict, offer: OfferCriteria) -> dict:
    """Recalcule le score global avec d'autres poids, sans LLM : les notes par critère ne changent pas.

    Tous les critères de `offer` doivent déjà avoir été notés (voir criteria.edit_mode).
    """
    by_name = {d["criterion"]: d for d in evaluation["criteria"]}
    details = [{**by_name[c.name], "importance": c.importance, "weight": c.weight} for c in offer.criteria]
    return {**evaluation, **_summarize(details)}


def _summarize(details: list[dict]) -> dict:
    """Score sur 100, avis et exigences manquantes, à partir des notes par critère."""
    weight_sum = sum(d["weight"] * 10 for d in details)
    total = sum(d["weight"] * d["score"] for d in details)
    missing_must = [d["criterion"] for d in details if d["importance"] == "must_have" and d["score"] <= 2]
    global_score = round(100 * total / weight_sum, 1) if weight_sum else 0.0
    if global_score >= 70 and not missing_must:
        label = "strong match"
    elif global_score >= 50:
        label = "possible match"
    else:
        label = "weak match"
    return {"score": global_score, "label": label, "missing_must_haves": missing_must, "criteria": details}


# ─── Notation (LLM) ─────────────────────────────────────────────────
def _criteria_block(offer: OfferCriteria) -> str:
    return "\n".join(
        f"{i}. {c.name} [{c.importance}, weight {c.weight}] — {c.description}"
        for i, c in enumerate(offer.criteria, 1)
    )


def score_cv(cv_text: str, offer: OfferCriteria, reflection: bool = True, use_cache: bool = True) -> dict:
    """Note un CV (déjà anonymisé et nettoyé). `reflection=False` sert à l'évaluation comparative."""
    key = hashlib.sha256(
        f"{prompts.SCORING_VERSION}|{reflection}|{offer.model_dump_json()}|{cv_text}".encode()).hexdigest()[:16]
    path = cache_file("scoring", f"{key}.json")
    if use_cache and path.exists():
        return {**json.loads(path.read_text(encoding="utf-8")), "cached": True}

    variables = {"offer_title": offer.title, "offer_summary": offer.summary,
                 "criteria": _criteria_block(offer), "cv_text": cv_text}

    t0 = time.perf_counter()
    tokens = {"input": 0, "output": 0}
    history = []
    models: set[str] = set()

    def call(prompt, extra=None):
        def run(llm):
            out = (prompt | llm.with_structured_output(CVEvaluation, method="json_schema", include_raw=True)
                   ).invoke({**variables, **(extra or {})})
            if out.get("parsing_error") or out.get("parsed") is None:
                raise ValueError(f"Sortie LLM invalide : {out.get('parsing_error')}")
            return out
        out, used_fast = invoke_resilient(run, fast=False)
        models.add(LLM_MODEL_FAST if used_fast else LLM_MODEL)
        usage = out["raw"].usage_metadata or {}
        tokens["input"] += usage.get("input_tokens", 0)
        tokens["output"] += usage.get("output_tokens", 0)
        return out["parsed"]

    evaluation = call(prompts.SCORING)
    issues = verify(evaluation, offer, cv_text)
    history.append({"attempt": 1, "issues": issues})

    if reflection:
        for attempt in range(2, MAX_REVISIONS + 2):
            if not issues:
                break
            evaluation = call(prompts.SCORING_REVISION, {
                "previous_evaluation": evaluation.model_dump_json(),
                "issues": "\n".join(f"- {i}" for i in issues),
            })
            issues = verify(evaluation, offer, cv_text)
            history.append({"attempt": attempt, "issues": issues})

    evaluation, corrections = enforce(evaluation, cv_text)
    result = {
        **aggregate(evaluation, offer),
        "strengths": evaluation.strengths,
        "gaps": evaluation.gaps,
        "summary": evaluation.summary,
        "confidence": evaluation.confidence,
        "verification": {"attempts": history, "final_corrections": corrections},
        "meta": {"seconds": round(time.perf_counter() - t0, 2), "llm_calls": len(history),
                 "input_tokens": tokens["input"], "output_tokens": tokens["output"],
                 "models": sorted(models), "prompt_version": prompts.SCORING_VERSION, "reflection": reflection},
    }
    if use_cache:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return {**result, "cached": False}
