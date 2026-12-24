"""Graphe LangGraph du mode recruteur.

    START → analyze_offer ─(Send × N)→ evaluate_cv ─→ rank → human_review ─┬→ prepare_interviews → END
                                         (workers en parallèle)    (interrupt) └→ draft_rejections  → END

Patterns : prompt chaining, parallélisation / orchestrator-workers (Send), reflection (dans evaluate_cv),
human-in-the-loop (interrupt), write tools en brouillon uniquement (aucun e-mail n'est envoyé).
"""

import operator
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from .. import prompts
from ..extract import parse_offer
from ..llm import structured_call
from ..pipeline import evaluate_cv
from ..ranking import rank_candidates, suggest_shortlist
from ..schemas import InterviewPlan, OfferCriteria


class RecruiterState(TypedDict, total=False):
    offer_text: str                 # offre brute (si `offer` n'est pas fourni)
    offer: dict                     # OfferCriteria.model_dump()
    base_offer: dict                # critères d'origine, si le recruteur les a modifiés
    cv_paths: list[str]
    options: dict                   # anonymize / reflection / use_guard (pour l'évaluation comparative)
    results: Annotated[list[dict], operator.add]   # rempli en parallèle par les workers
    ranking: list[dict]
    shortlist: list[str]
    interviews: list[dict]
    rejections: list[dict]


class WorkerState(TypedDict):
    cv_path: str
    offer: dict
    base_offer: dict | None
    options: dict


# ─── Nœuds ──────────────────────────────────────────────────────────
def analyze_offer(state: RecruiterState) -> dict:
    if state.get("offer"):
        return {}
    criteria, _ = parse_offer(state["offer_text"])
    return {"offer": criteria.model_dump()}


def dispatch(state: RecruiterState) -> list[Send]:
    """Orchestrateur : un worker par CV, exécutés en parallèle."""
    return [Send("evaluate_cv", {"cv_path": p, "offer": state["offer"], "base_offer": state.get("base_offer"),
                                 "options": state.get("options") or {}})
            for p in state["cv_paths"]]


def evaluate_cv_node(state: WorkerState) -> dict:
    cv_id = Path(state["cv_path"]).stem
    base = state.get("base_offer")
    try:
        r = evaluate_cv(state["cv_path"], OfferCriteria(**state["offer"]), **state["options"],
                        base_offer=OfferCriteria(**base) if base else None)
    except Exception as e:  # noqa: BLE001 — un CV en erreur ne bloque pas le lot
        return {"results": [{"id": cv_id, "error": str(e)[:300], "score": None}]}
    return {"results": [ranking_row(cv_id, r)]}


def ranking_row(cv_id: str, r: dict) -> dict:
    """Ligne du classement à partir du résultat de `evaluate_cv` (graphe et candidatures reçues par n8n)."""
    ev = r["evaluation"]
    guard = r["guard"] or {}
    return {
        "id": cv_id,
        "name": r["profile"]["personal"].get("name"),          # affichage seulement, jamais vu par la notation
        "email": r["profile"]["personal"].get("email"),
        "headline": r["profile"]["headline"],
        "years_experience": r["profile"].get("total_years_experience"),
        "score": ev["score"], "label": ev["label"], "missing_must_haves": ev["missing_must_haves"],
        "criteria": ev["criteria"], "strengths": ev["strengths"], "gaps": ev["gaps"], "summary": ev["summary"],
        "confidence": ev["confidence"],
        "suspicious": guard.get("suspicious", False), "removed_passages": guard.get("removed_passages", []),
        "anonymization": r["anonymization"],
        "verification": ev["verification"], "meta": ev["meta"],
    }


def rank(state: RecruiterState) -> dict:
    return {"ranking": rank_candidates(state["results"])}


def human_review(state: RecruiterState) -> dict:
    """Pause du graphe : le recruteur valide ou modifie la shortlist (aucune décision automatique)."""
    suggested = suggest_shortlist(state["ranking"])
    decision = interrupt({
        "type": "shortlist_review",
        "message": "Validez la shortlist proposée (ou modifiez-la). Les CV signalés 'suspicious' demandent une relecture.",
        "suggested_shortlist": suggested,
        "ranking": [{k: r.get(k) for k in ("rank", "id", "score", "label", "missing_must_haves", "suspicious")}
                    for r in state["ranking"]],
    })
    shortlist = suggested if decision in (None, True, "accept") else list(decision.get("shortlist", suggested))
    return {"shortlist": shortlist}


def prepare_interviews(state: RecruiterState) -> dict:
    if not state["shortlist"]:
        return {"interviews": []}
    offer = OfferCriteria(**state["offer"])
    by_id = {r["id"]: r for r in state["ranking"]}
    # Les candidats sont présentés au LLM par leur identifiant uniquement (anonymisés).
    candidates = "\n\n".join(
        f"ID: {cid}\nHeadline: {by_id[cid]['headline']}\nStrengths: {'; '.join(by_id[cid]['strengths'])}\n"
        f"Gaps: {'; '.join(by_id[cid]['gaps'])}\nMissing must-haves: {', '.join(by_id[cid]['missing_must_haves']) or 'none'}"
        for cid in state["shortlist"] if cid in by_id)
    offer_block = f"{offer.title}\n{offer.summary}\nCriteria: " + "; ".join(c.name for c in offer.criteria)
    plan, _ = structured_call(prompts.INTERVIEW, InterviewPlan, {"offer": offer_block, "candidates": candidates},
                              version=prompts.INTERVIEW_VERSION)
    interviews = []
    for pack in plan.packs:
        r = by_id.get(pack.candidate_id, {})
        name = r.get("name") or "candidate"
        interviews.append({
            "candidate_id": pack.candidate_id, "name": name, "email": r.get("email"),
            "questions": pack.questions,
            "draft_email": {"to": r.get("email"), "subject": pack.invitation_email.subject.replace("{candidate_name}", name),
                            "body": pack.invitation_email.body.replace("{candidate_name}", name),
                            "status": "draft — not sent"},
        })
    return {"interviews": interviews}


REJECTION_TEMPLATE = (
    "Dear {name},\n\nThank you for your interest in the {title} position and for the time you took to apply. "
    "After careful review, we have decided to move forward with other candidates whose experience more closely "
    "matches the current needs of the role.\n\nWe will keep your profile in mind for future opportunities and "
    "wish you every success in your search.\n\nKind regards,\nThe Recruitment Team"
)


def draft_rejections(state: RecruiterState) -> dict:
    title = state["offer"]["title"]
    return {"rejections": [
        {"candidate_id": r["id"], "name": r.get("name"),
         "draft_email": {"to": r.get("email"), "subject": f"Your application for {title}",
                         "body": REJECTION_TEMPLATE.format(name=r.get("name") or "candidate", title=title),
                         "status": "draft — not sent"}}
        for r in state["ranking"] if r.get("score") is not None and r["id"] not in state["shortlist"]
    ]}


def build_recruiter_graph(checkpointer: Any | None = None):
    g = StateGraph(RecruiterState)
    g.add_node("analyze_offer", analyze_offer)
    g.add_node("evaluate_cv", evaluate_cv_node)
    g.add_node("rank", rank)
    g.add_node("human_review", human_review)
    g.add_node("prepare_interviews", prepare_interviews)
    g.add_node("draft_rejections", draft_rejections)

    g.add_edge(START, "analyze_offer")
    g.add_conditional_edges("analyze_offer", dispatch, ["evaluate_cv"])
    g.add_edge("evaluate_cv", "rank")
    g.add_edge("rank", "human_review")
    g.add_edge("human_review", "prepare_interviews")   # deux branches en parallèle
    g.add_edge("human_review", "draft_rejections")
    g.add_edge("prepare_interviews", END)
    g.add_edge("draft_rejections", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())
