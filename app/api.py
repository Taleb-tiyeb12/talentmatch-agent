"""API FastAPI de TalentMatch : utilisée par l'interface Streamlit ET par le workflow n8n.

Lancer :  python app/api.py        (http://localhost:8000, documentation sur /docs)
"""

import json
import shutil
import sys
import uuid
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from langgraph.types import Command  # noqa: E402

from talentmatch.config import DATA_DIR, PROCESSED_DIR  # noqa: E402
from talentmatch.extract import offer_to_text, parse_offer  # noqa: E402
from talentmatch.graphs.candidate import build_candidate_graph  # noqa: E402
from talentmatch.graphs.chat import build_chat_agent, route  # noqa: E402
from talentmatch.graphs.recruiter import build_recruiter_graph  # noqa: E402
from talentmatch.pipeline import evaluate_cv  # noqa: E402
from talentmatch.rag import offers_by_id, search_offers  # noqa: E402
from talentmatch.schemas import OfferCriteria  # noqa: E402

UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="TalentMatch Agent API",
              description="Assistant de recrutement : aide à la décision, la décision finale reste humaine.")
recruiter_graph = build_recruiter_graph()
candidate_graph = build_candidate_graph()
RUNS: dict[str, dict] = {}   # sessions recruteur : run_id → {"config", "state", "chat"}


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open(encoding="utf-8")] if path.exists() else []


def recruiter_offers() -> dict[str, dict]:
    return {o["id"]: o for o in _jsonl(PROCESSED_DIR / "offres_recruteur.jsonl")}


def cv_catalog() -> dict[str, dict]:
    """Tous les CV utilisables : jeu de données, CV piégés, CV envoyés par l'utilisateur."""
    cat = {}
    for r in _jsonl(PROCESSED_DIR / "cvs_index.jsonl"):
        cat[r["id"]] = {"id": r["id"], "path": str(PROCESSED_DIR / r["file"]), "label": f"{r['id']} — {r['category']}",
                        "source": "dataset"}
    for r in _jsonl(PROCESSED_DIR / "attacks_index.jsonl"):
        cat[r["id"]] = {"id": r["id"], "path": str(PROCESSED_DIR / r["file"]),
                        "label": f"{r['id']} — CV piégé ({r['type']})", "source": "attack"}
    for p in sorted(UPLOAD_DIR.glob("*.pdf")):
        cat[p.stem] = {"id": p.stem, "path": str(p), "label": f"{p.stem} — envoyé", "source": "upload"}
    return cat


def _offer(offer_id: str | None, offer_text: str | None) -> dict:
    if offer_id:
        o = recruiter_offers().get(offer_id)
        if o:
            return {k: v for k, v in o.items() if k != "id"}
        raw = offers_by_id().get(offer_id)
        if not raw:
            raise HTTPException(404, f"Offre inconnue : {offer_id}")
        offer_text = offer_to_text(raw)
    if not offer_text:
        raise HTTPException(400, "Donnez offer_id ou offer_text")
    return parse_offer(offer_text)[0].model_dump()


# ─── Catalogue ──────────────────────────────────────────────────────
@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/offers/recruiter")
def list_recruiter_offers():
    return [{"id": i, "title": o["title"], "summary": o["summary"], "criteria": o["criteria"]}
            for i, o in recruiter_offers().items()]


@app.get("/offers/search")
def offers_search(q: str, top: int = 5, mode: str = "hybrid_rerank"):
    return search_offers(q, top=top, mode=mode)


@app.get("/offers/{offer_id}")
def offer_detail(offer_id: str):
    o = offers_by_id().get(offer_id)
    if not o:
        raise HTTPException(404, "Offre inconnue")
    return {**o, "text": offer_to_text(o)}


@app.get("/cvs")
def list_cvs():
    return list(cv_catalog().values())


@app.post("/cvs/upload")
async def upload_cv(file: UploadFile = File(...)):
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(400, "Seuls les PDF sont acceptés")
    cv_id = f"UP{uuid.uuid4().hex[:6].upper()}"
    with (UPLOAD_DIR / f"{cv_id}.pdf").open("wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"id": cv_id}


# ─── Mode recruteur ─────────────────────────────────────────────────
class RecruiterRunRequest(BaseModel):
    offer_id: str | None = None
    offer_text: str | None = None
    cv_ids: list[str]
    anonymize: bool = True
    reflection: bool = True
    use_guard: bool = True


@app.post("/recruiter/runs")
def start_recruiter_run(req: RecruiterRunRequest):
    """Lance l'analyse du lot ; le graphe s'arrête à la validation humaine."""
    cat = cv_catalog()
    unknown = [c for c in req.cv_ids if c not in cat]
    if unknown:
        raise HTTPException(404, f"CV inconnus : {unknown}")
    run_id = uuid.uuid4().hex[:8]
    config = {"configurable": {"thread_id": run_id}, "max_concurrency": 2}
    out = recruiter_graph.invoke({
        "offer": _offer(req.offer_id, req.offer_text),
        "cv_paths": [cat[c]["path"] for c in req.cv_ids],
        "options": {"anonymize": req.anonymize, "reflection": req.reflection, "use_guard": req.use_guard},
    }, config)
    state = recruiter_graph.get_state(config).values
    RUNS[run_id] = {"config": config, "chat": None}
    pause = out.get("__interrupt__", [None])[0]
    return {"run_id": run_id, "offer": state["offer"], "ranking": state["ranking"],
            "suggested_shortlist": pause.value["suggested_shortlist"] if pause else [],
            "status": "waiting_for_review" if pause else "done"}


class Decision(BaseModel):
    shortlist: list[str]


@app.post("/recruiter/runs/{run_id}/decision")
def decide(run_id: str, decision: Decision):
    """Validation humaine : reprend le graphe avec la shortlist choisie par le recruteur."""
    if run_id not in RUNS:
        raise HTTPException(404, "Session inconnue")
    out = recruiter_graph.invoke(Command(resume={"shortlist": decision.shortlist}), RUNS[run_id]["config"])
    return {"shortlist": out["shortlist"], "interviews": out.get("interviews", []),
            "rejections": out.get("rejections", [])}


@app.get("/recruiter/runs/{run_id}")
def get_run(run_id: str):
    if run_id not in RUNS:
        raise HTTPException(404, "Session inconnue")
    return recruiter_graph.get_state(RUNS[run_id]["config"]).values


class ChatMessage(BaseModel):
    message: str


@app.post("/recruiter/runs/{run_id}/chat")
def chat(run_id: str, msg: ChatMessage):
    """Agent ReAct qui répond sur le lot analysé (il choisit ses outils)."""
    if run_id not in RUNS:
        raise HTTPException(404, "Session inconnue")
    run = RUNS[run_id]
    if run["chat"] is None:
        state = recruiter_graph.get_state(run["config"]).values
        run["session"] = {"offer": state["offer"], "ranking": state["ranking"], "drafts": []}
        run["chat"] = build_chat_agent(run["session"])
    res = run["chat"].invoke({"messages": [("user", msg.message)]}, {"configurable": {"thread_id": run_id}})
    tools = [c["name"] for m in res["messages"] for c in (getattr(m, "tool_calls", None) or [])]
    return {"answer": res["messages"][-1].content, "tools_used": tools, "drafts": run["session"]["drafts"]}


# ─── Mode candidat ──────────────────────────────────────────────────
class CandidateRequest(BaseModel):
    cv_id: str


@app.post("/candidate/match")
def candidate_match(req: CandidateRequest):
    cat = cv_catalog()
    if req.cv_id not in cat:
        raise HTTPException(404, "CV inconnu")
    state = candidate_graph.invoke({"cv_path": cat[req.cv_id]["path"]},
                                   {"configurable": {"thread_id": uuid.uuid4().hex[:8]}})
    return {k: state.get(k) for k in ("profile", "guard", "query", "retrieved", "grades", "relevant_ids",
                                      "web_results", "gaps", "target_offer_id", "letter", "letter_reviews", "trace")}


# ─── Point d'entrée pour n8n : un CV reçu → une évaluation ──────────
@app.post("/screen")
async def screen(file: UploadFile = File(...), offer_id: str = Form(...)):
    """Évalue un CV envoyé (PDF) pour une offre. Réponse compacte, prête pour un tableur."""
    up = await upload_cv(file)
    path = UPLOAD_DIR / f"{up['id']}.pdf"
    r = evaluate_cv(path, OfferCriteria(**_offer(offer_id, None)))
    ev = r["evaluation"]
    return {
        "cv_id": up["id"], "offer_id": offer_id,
        "name": r["profile"]["personal"].get("name"), "email": r["profile"]["personal"].get("email"),
        "headline": r["profile"]["headline"], "score": ev["score"], "label": ev["label"],
        "missing_must_haves": ", ".join(ev["missing_must_haves"]),
        "strengths": " | ".join(ev["strengths"]), "gaps": " | ".join(ev["gaps"]), "summary": ev["summary"],
        "suspicious": bool(r["guard"] and r["guard"]["suspicious"]),
        "decision": "à valider par le recruteur",
    }


@app.post("/route")
def route_request(msg: ChatMessage):
    return {"mode": route(msg.message)}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
