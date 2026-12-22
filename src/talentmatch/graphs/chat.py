"""Agent de chat ReAct (pattern Tool use) + routeur d'entrée (pattern Routing).

L'agent répond aux questions du recruteur sur un lot déjà analysé, en choisissant lui-même ses outils.
Il ne peut qu'écrire des BROUILLONS d'e-mails : aucun outil n'envoie quoi que ce soit.
"""

import json
import os
from typing import Any, Literal

from langchain.agents import create_agent
from langchain.agents.middleware import ModelFallbackMiddleware
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from ..config import get_llm
from ..llm import structured_call
from ..rag import search_offers

CHAT_SYSTEM = (
    "You are TalentMatch, an assistant that helps a recruiter analyse a batch of candidates that has ALREADY been "
    "scored against a job offer. Always use the tools to get facts; never invent a candidate, a score or a skill. "
    "Cite candidate ids (e.g. CV005) and scores. Scores are decision support only: the recruiter decides. "
    "Two candidates whose 'rank_range' overlap are nearly tied: say it instead of "
    "claiming that one is clearly better. The reason is that the model does not give exactly the same score when it "
    "scores the same resume again (about 8 points of difference); it has nothing to do with the criteria weights. "
    "Never take protected characteristics (name, gender, age, origin) into account. "
    "IMPORTANT: 'suspicious' = true means the security layer detected a possible prompt-injection attempt or "
    "hidden text in the resume (see 'security_removed_passages'); it has nothing to do with skills. "
    "You can only create email DRAFTS; you cannot send anything. Answer in the user's language."
)


def build_chat_agent(session: dict, checkpointer: Any | None = None):
    """`session` = {"offer": {...}, "ranking": [...], "drafts": [...]} (résultat du graphe recruteur)."""
    ranking = session.get("ranking", [])
    by_id = {r["id"]: r for r in ranking}

    @tool
    def get_offer() -> str:
        """Return the job offer and its weighted evaluation criteria."""
        return json.dumps(session.get("offer", {}), ensure_ascii=False)

    @tool
    def get_ranking() -> str:
        """Return the ranking of all candidates: rank, possible ranks (rank_range), id, score /100, label, missing must-haves, and the
        'suspicious' flag (true = possible prompt injection / hidden text detected in the resume)."""
        return json.dumps([{k: r.get(k) for k in ("rank", "rank_range", "id", "headline", "score", "label",
                                                  "missing_must_haves", "suspicious")} for r in ranking])

    @tool
    def get_candidate(candidate_id: str) -> str:
        """Return the detailed evaluation of one candidate (per-criterion scores with evidence, strengths, gaps)."""
        r = by_id.get(candidate_id.strip().upper())
        if not r:
            return f"Unknown candidate id {candidate_id}. Known ids: {list(by_id)}"
        keys = ("id", "headline", "years_experience", "score", "label", "criteria", "strengths", "gaps",
                "summary", "missing_must_haves", "suspicious")
        data = {k: r.get(k) for k in keys}
        data["security_removed_passages"] = r.get("removed_passages", [])  # pourquoi le CV est « suspicious »
        return json.dumps(data, ensure_ascii=False)

    @tool
    def compare_candidates(candidate_ids: list[str]) -> str:
        """Compare several candidates criterion by criterion (scores out of 10)."""
        rows = []
        for cid in candidate_ids:
            r = by_id.get(cid.strip().upper())
            if r:
                rows.append({"id": r["id"], "score": r["score"],
                             "criteria": {c["criterion"]: c["score"] for c in r["criteria"]}})
        return json.dumps(rows, ensure_ascii=False)

    @tool
    def find_candidates_with_skill(skill: str) -> str:
        """List candidates whose evidence mentions a skill or keyword (e.g. 'Active Directory')."""
        s = skill.lower()
        hits = []
        for r in ranking:
            quotes = [q for c in r.get("criteria", []) for q in c["evidence"] if s in q.lower()]
            if quotes or any(s in x.lower() for x in r.get("strengths", [])):
                hits.append({"id": r["id"], "score": r["score"], "evidence": quotes[:3]})
        return json.dumps(hits, ensure_ascii=False) or "[]"

    @tool
    def search_job_offers(query: str) -> str:
        """Search the job offers database (hybrid RAG) — e.g. to suggest another offer for a candidate."""
        return json.dumps(search_offers(query, top=5), ensure_ascii=False)

    @tool
    def web_search(query: str) -> str:
        """Search the web for public information about a company or a technology. Never search for a person."""
        from tavily import TavilyClient
        res = TavilyClient().search(query, max_results=3)
        return json.dumps([{"title": r["title"], "url": r["url"], "content": r["content"][:500]}
                           for r in res.get("results", [])], ensure_ascii=False)

    @tool
    def draft_email(candidate_id: str, subject: str, body: str) -> str:
        """Create an email DRAFT for a candidate. The draft is saved for the recruiter; it is never sent."""
        r = by_id.get(candidate_id.strip().upper(), {})
        draft = {"candidate_id": candidate_id, "to": r.get("email"), "subject": subject, "body": body,
                 "status": "draft — not sent"}
        session.setdefault("drafts", []).append(draft)
        return "Draft saved (not sent). The recruiter must review it before sending."

    tools = [get_offer, get_ranking, get_candidate, compare_candidates, find_candidates_with_skill,
             search_job_offers, draft_email]
    if os.getenv("TAVILY_API_KEY"):
        tools.append(web_search)
    return create_agent(get_llm(), tools, system_prompt=CHAT_SYSTEM, checkpointer=checkpointer or InMemorySaver(),
                        middleware=[ModelFallbackMiddleware(get_llm(fast=True))])   # si le quota du 120b est épuisé


# ─── Routeur ────────────────────────────────────────────────────────
class Route(BaseModel):
    mode: Literal["recruiter", "candidate", "chat"]
    reason: str


ROUTER = ChatPromptTemplate.from_messages([
    ("system",
     "Classify the user's request for a recruitment assistant:\n"
     "- recruiter: screen / rank resumes for a job offer;\n"
     "- candidate: a job seeker wants matching offers, a gap analysis or a cover letter;\n"
     "- chat: a question about candidates already analysed, or anything else."),
    ("human", "{message}"),
])


def route(message: str = "", *, cv_paths: list | None = None, offer: dict | None = None,
          cv_path: str | None = None) -> str:
    """Règles d'abord (gratuites), LLM seulement pour le texte libre."""
    if cv_paths and offer:
        return "recruiter"
    if cv_path:
        return "candidate"
    if not message.strip():
        return "chat"
    decision, _ = structured_call(ROUTER, Route, {"message": message}, fast=True, version="router/v1")
    return decision.mode
