"""Graphe LangGraph du mode candidat (Corrective / Adaptive RAG + reflection).

    START → read_cv → make_query (HyDE) → retrieve (hybride + rerank) → grade ─┬─ pertinent → gap_analysis
                         ↑                                                    ├─ rien, 1er essai → broaden_query ─┘(→ retrieve)
                         └────────────────────────────────────────────────────└─ rien, 2e essai → web_search (si clé Tavily)
    gap_analysis → write_letter → review_letter ─┬─ ok → END
                        ↑______________________ └─ à corriger (max 2) ─┘
"""

import os
import re
from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from .. import prompts
from ..extract import offer_to_text, parse_cv, read_pdf_text
from ..guard import inspect_cv
from ..llm import structured_call, text_call
from ..rag import offers_by_id, search_offers
from ..schemas import GapReport, LetterReview, OfferGrades

TOP_K = 5
MAX_LETTER_REVISIONS = 2


class CandidateState(TypedDict, total=False):
    cv_path: str
    profile: dict
    profile_text: str
    guard: dict
    query: str
    query_attempt: int
    retrieved: list[dict]
    grades: list[dict]
    relevant_ids: list[str]
    web_results: list[dict]
    gaps: list[dict]
    target_offer_id: str
    letter: str
    letter_reviews: list[dict]
    trace: list[str]                 # chemin suivi dans le graphe (affiché dans l'interface)


def profile_to_text(p: dict) -> str:
    """Profil SANS données personnelles : c'est ce que voient les prompts."""
    lines = [f"Headline: {p['headline']}", f"Summary: {p['summary']}"]
    if p.get("total_years_experience") is not None:
        lines.append(f"Years of experience: {p['total_years_experience']}")
    lines.append("Skills: " + ", ".join(p["skills"]))
    for e in p["experiences"]:
        lines.append(f"- {e['title']} ({e.get('start') or '?'} - {e.get('end') or '?'}): {e['summary']}")
    for ed in p["education"]:
        lines.append(f"Education: {ed['degree']} {ed.get('field') or ''} {ed.get('year') or ''}".strip())
    if p.get("certifications"):
        lines.append("Certifications: " + ", ".join(p["certifications"]))
    if p.get("languages"):
        lines.append("Languages: " + ", ".join(p["languages"]))
    return "\n".join(lines)


def _offers_block(ids: list[str]) -> str:
    offers = offers_by_id()
    return "\n\n".join(f"<offer id=\"{i}\">\n{offer_to_text(offers[i])[:1800]}\n</offer>" for i in ids)


def _trace(state: CandidateState, step: str) -> list[str]:
    return (state.get("trace") or []) + [step]


# ─── Nœuds ──────────────────────────────────────────────────────────
def read_cv(state: CandidateState) -> dict:
    text, guard = inspect_cv(read_pdf_text(state["cv_path"]), state["cv_path"])
    profile, _ = parse_cv(text)
    p = profile.model_dump()
    return {"profile": p, "profile_text": profile_to_text(p), "guard": guard.to_dict(), "query_attempt": 0,
            "trace": _trace(state, "read_cv")}


def make_query(state: CandidateState) -> dict:
    """HyDE : on cherche avec une « offre idéale » générée plutôt qu'avec le CV brut."""
    query = text_call(prompts.HYDE, {"profile": state["profile_text"]}, fast=True, version=prompts.HYDE_VERSION)
    return {"query": query, "query_attempt": 1, "trace": _trace(state, "make_query (HyDE)")}


def broaden_query(state: CandidateState) -> dict:
    """Correction (CRAG) : requête plus large, construite à partir du titre et des compétences."""
    p = state["profile"]
    query = f"{p['headline']}. " + ", ".join(p["skills"][:15])
    return {"query": query, "query_attempt": state["query_attempt"] + 1, "trace": _trace(state, "broaden_query")}


def retrieve(state: CandidateState) -> dict:
    return {"retrieved": search_offers(state["query"], top=TOP_K), "trace": _trace(state, "retrieve")}


def grade(state: CandidateState) -> dict:
    ids = [r["id"] for r in state["retrieved"]]
    grades, _ = structured_call(prompts.GRADE, OfferGrades,
                                {"profile": state["profile_text"], "offers": _offers_block(ids)},
                                fast=True, version=prompts.GRADE_VERSION)
    g = [x.model_dump() for x in grades.grades if x.offer_id in ids]
    return {"grades": g, "relevant_ids": [x["offer_id"] for x in g if x["relevant"]],
            "trace": _trace(state, f"grade ({sum(x['relevant'] for x in g)}/{len(ids)} pertinentes)")}


def route_after_grade(state: CandidateState) -> str:
    if state["relevant_ids"]:
        return "gap_analysis"
    if state["query_attempt"] < 2:
        return "broaden_query"
    return "web_search" if os.getenv("TAVILY_API_KEY") else "gap_analysis"


def web_search(state: CandidateState) -> dict:
    from tavily import TavilyClient
    p = state["profile"]
    res = TavilyClient().search(f"{p['headline']} job offer {' '.join(p['skills'][:5])}", max_results=5)
    return {"web_results": [{"title": r["title"], "url": r["url"]} for r in res.get("results", [])],
            "trace": _trace(state, "web_search (Tavily)")}


def gap_analysis(state: CandidateState) -> dict:
    ids = (state["relevant_ids"] or [r["id"] for r in state["retrieved"]])[:3]
    report, _ = structured_call(prompts.GAP, GapReport,
                                {"profile": state["profile_text"], "offers": _offers_block(ids)},
                                version=prompts.GAP_VERSION)
    offers = offers_by_id()
    gaps = sorted([{**a.model_dump(), "title": offers[a.offer_id]["title"]}
                   for a in report.analyses if a.offer_id in offers], key=lambda a: -a["match_score"])
    return {"gaps": gaps, "target_offer_id": gaps[0]["offer_id"] if gaps else ids[0],
            "letter_reviews": [], "trace": _trace(state, "gap_analysis")}


def write_letter(state: CandidateState) -> dict:
    reviews = state.get("letter_reviews") or []
    feedback = ""
    if reviews:
        feedback = ("A reviewer rejected your previous draft. Fix ALL of these problems:\n"
                    + "\n".join(f"- {i}" for i in reviews[-1]["issues"]))
    letter = text_call(prompts.LETTER, {"profile": state["profile_text"], "feedback": feedback,
                                        "offer": offer_to_text(offers_by_id()[state["target_offer_id"]])[:2500]},
                       version=prompts.LETTER_VERSION)
    return {"letter": letter.strip(), "trace": _trace(state, f"write_letter (v{len(reviews) + 1})")}


def review_letter(state: CandidateState) -> dict:
    """Reflection : relecture par le LLM + contrôles Python (longueur, placeholder)."""
    review, _ = structured_call(prompts.LETTER_REVIEW, LetterReview,
                                {"profile": state["profile_text"], "letter": state["letter"],
                                 "offer": offer_to_text(offers_by_id()[state["target_offer_id"]])[:2500]},
                                version=prompts.LETTER_REVIEW_VERSION)
    issues = list(review.issues)
    words = len(re.findall(r"\w+", state["letter"]))
    if not 150 <= words <= 280:
        issues.append(f"Letter has {words} words; it must be 180-250 words.")
    if "{candidate_name}" not in state["letter"]:
        issues.append("The placeholder {candidate_name} is missing.")
    approved = review.approved and not issues
    reviews = (state.get("letter_reviews") or []) + [{"approved": approved, "issues": issues, "words": words}]
    return {"letter_reviews": reviews, "trace": _trace(state, f"review_letter ({'ok' if approved else 'à corriger'})")}


def route_after_review(state: CandidateState) -> str:
    last = state["letter_reviews"][-1]
    return END if last["approved"] or len(state["letter_reviews"]) > MAX_LETTER_REVISIONS else "write_letter"


def build_candidate_graph(checkpointer: Any | None = None):
    g = StateGraph(CandidateState)
    for name, fn in [("read_cv", read_cv), ("make_query", make_query), ("broaden_query", broaden_query),
                     ("retrieve", retrieve), ("grade", grade), ("web_search", web_search),
                     ("gap_analysis", gap_analysis), ("write_letter", write_letter), ("review_letter", review_letter)]:
        g.add_node(name, fn)
    g.add_edge(START, "read_cv")
    g.add_edge("read_cv", "make_query")
    g.add_edge("make_query", "retrieve")
    g.add_edge("broaden_query", "retrieve")
    g.add_edge("retrieve", "grade")
    g.add_conditional_edges("grade", route_after_grade, ["gap_analysis", "broaden_query", "web_search"])
    g.add_edge("web_search", "gap_analysis")
    g.add_edge("gap_analysis", "write_letter")
    g.add_edge("write_letter", "review_letter")
    g.add_conditional_edges("review_letter", route_after_review, ["write_letter", END])
    return g.compile(checkpointer=checkpointer or InMemorySaver())
