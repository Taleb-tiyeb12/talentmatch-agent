"""API FastAPI de TalentMatch : sert l'interface web (app/web) et répond au workflow n8n.

Lancer :  python app/api.py        (interface : http://localhost:8000, documentation : /docs)
"""

import json
import shutil
import sys
import threading
import uuid
from datetime import date, datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from langgraph.types import Command  # noqa: E402

from talentmatch import db, tracing  # noqa: E402
from talentmatch.config import DATA_DIR, GOLDEN_DIR, PRIVATE_CACHE_DIR, PROCESSED_DIR  # noqa: E402
from talentmatch.criteria import clean_criteria, edit_mode  # noqa: E402
from talentmatch.extract import offer_to_text, parse_offer, read_pdf_text  # noqa: E402
from talentmatch.graphs.candidate import build_candidate_graph  # noqa: E402
from talentmatch.graphs.chat import build_chat_agent, route  # noqa: E402
from talentmatch.graphs.recruiter import build_recruiter_graph, ranking_row  # noqa: E402
from talentmatch.guard import inspect_cv  # noqa: E402
from talentmatch.llm import is_daily_limit, is_rate_limit  # noqa: E402
from talentmatch.pipeline import evaluate_cv  # noqa: E402
from talentmatch.rag import offers_by_id, search_offers, warm_up  # noqa: E402
from talentmatch.ranking import add_rank_ranges, rank_candidates, suggest_shortlist  # noqa: E402
from talentmatch.schemas import Criterion, OfferCriteria, PersonalInfo  # noqa: E402

UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OLD_RUNS_DIR = DATA_DIR / "runs"   # ancien stockage en JSON : importé dans SQLite au premier démarrage
WEB_DIR = Path(__file__).resolve().parent / "web"
EVAL_FILE = DATA_DIR.parent / "eval" / "results.json"
MAX_PDF_BYTES = 10 * 1024 * 1024

app = FastAPI(title="TalentMatch Agent API",
              description="Assistant de recrutement : aide à la décision, la décision finale reste humaine.")
MEMORY = db.checkpointer()         # état des graphes, conservé après un redémarrage
recruiter_graph = build_recruiter_graph(MEMORY)
candidate_graph = build_candidate_graph(MEMORY)
RUNS: dict[str, dict] = {}         # lots du recruteur : run_id → données affichées (voir start_recruiter_run)
CHATS: dict[str, dict] = {}        # run_id → {"agent", "session"}
CANDIDATES: dict[str, dict] = {}   # recherches du mode candidat
INBOX_LOCK = threading.Lock()      # n8n peut envoyer plusieurs candidatures en même temps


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
        name = p.with_suffix(".txt")
        label = name.read_text(encoding="utf-8") if name.exists() else "envoyé"
        cat[p.stem] = {"id": p.stem, "path": str(p), "label": f"{p.stem} — {label}", "source": "upload"}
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
def offers_search(q: str, top: int = 5, mode: str = "hybrid"):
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


@app.get("/cvs/{cv_id}/pdf")
def cv_pdf(cv_id: str):
    cv = cv_catalog().get(cv_id)
    if not cv:
        raise HTTPException(404, "CV inconnu")
    return FileResponse(cv["path"], media_type="application/pdf", content_disposition_type="inline",
                        filename=f"{cv_id}.pdf")


@app.get("/cvs/{cv_id}/text")
def cv_text(cv_id: str):
    """Texte du CV où l'interface surligne les preuves, sans texte caché ni phrases piégées repérées par les règles."""
    cv = cv_catalog().get(cv_id)
    if not cv:
        raise HTTPException(404, "CV inconnu")
    return {"text": inspect_cv(read_pdf_text(cv["path"]), cv["path"], use_model=False)[0]}


async def _read_pdf_upload(file: UploadFile) -> bytes:
    content = await file.read(MAX_PDF_BYTES + 1)
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(413, "Fichier trop lourd (10 Mo maximum)")
    if not content.startswith(b"%PDF"):
        raise HTTPException(400, "Seuls les fichiers PDF sont acceptés")
    return content


@app.post("/cvs/upload")
async def upload_cv(file: UploadFile = File(...)):
    content = await _read_pdf_upload(file)
    for p in UPLOAD_DIR.glob("*.pdf"):   # le même fichier envoyé deux fois garde le même identifiant
        if p.stat().st_size == len(content) and p.read_bytes() == content:
            return {"id": p.stem}
    cv_id = f"UP{uuid.uuid4().hex[:6].upper()}"
    (UPLOAD_DIR / f"{cv_id}.pdf").write_bytes(content)
    (UPLOAD_DIR / f"{cv_id}.txt").write_text(Path(file.filename or "cv.pdf").name[:80], encoding="utf-8")
    return {"id": cv_id}


@app.delete("/candidates/{cv_id}")
def delete_candidate(cv_id: str):
    """Droit à l'effacement : retire le CV envoyé et tout ce que l'application en a gardé."""
    if cv_catalog().get(cv_id, {}).get("source") != "upload":
        raise HTTPException(404, "Seul un CV envoyé par l'utilisateur peut être supprimé")
    with INBOX_LOCK:
        runs = [r for r in RUNS.values() if cv_id in r["cv_ids"]]
        if any(r["status"] in ("running", "deciding") for r in runs):
            raise HTTPException(409, "Une analyse de ce CV est en cours. Réessayez quand elle est terminée.")
        for run in runs:
            for key, field in (("ranking", "id"), ("interviews", "candidate_id"), ("rejections", "candidate_id")):
                run[key] = [x for x in run[key] if x[field] != cv_id]
            for key in ("cv_ids", "suggested_shortlist", "shortlist"):
                run[key] = run[key] and [c for c in run[key] if c != cv_id]
            run.update(messages=[], drafts=[], progress={"done": len(run["cv_ids"]), "total": len(run["cv_ids"])})
            add_rank_ranges(run["ranking"])
            CHATS.pop(run["run_id"], None)
            for thread in (run["run_id"], f"chat-{run['run_id']}"):   # l'état du graphe est reconstruit à la validation
                MEMORY.delete_thread(thread)
            (OLD_RUNS_DIR / f"{run['run_id']}.json").unlink(missing_ok=True)
            if run["cv_ids"]:
                _save(run)
            else:   # le lot ne contenait que ce candidat
                del RUNS[run["run_id"]]
                db.delete_run(run["run_id"])
        for job_id in [j for j, job in CANDIDATES.items() if job["cv_id"] == cv_id]:
            del CANDIDATES[job_id]
        db.delete_candidate(cv_id)
        for folder in ("cv", "scoring", "llm", "guard"):   # profils et citations : simple cache, recalculable
            shutil.rmtree(PRIVATE_CACHE_DIR / folder, ignore_errors=True)
        for ext in ("pdf", "txt"):
            (UPLOAD_DIR / f"{cv_id}.{ext}").unlink(missing_ok=True)
    return {"deleted": cv_id, "runs_updated": len(runs)}


def _error_message(e: Exception) -> str:
    if is_daily_limit(e):
        return "Quota Groq du jour épuisé sur les deux modèles. Réessayez plus tard (les résultats déjà obtenus sont en cache)."
    if is_rate_limit(e):
        return "Limite Groq par minute atteinte. Attendez une minute puis réessayez."
    return str(e)[:300]


# ─── Mode recruteur ─────────────────────────────────────────────────
class OfferText(BaseModel):
    offer_text: str


@app.post("/offers/criteria")
def extract_criteria(req: OfferText):
    """Lit une offre collée et propose ses critères, à relire par le recruteur avant la notation."""
    if not req.offer_text.strip():
        raise HTTPException(400, "Collez d'abord le texte de l'offre")
    try:
        return _offer(None, req.offer_text)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, _error_message(e)) from e


@app.post("/offers/pdf")
async def offer_from_pdf(file: UploadFile = File(...)):
    """Texte d'une offre en PDF, à relire avant d'en extraire les critères."""
    content = await _read_pdf_upload(file)
    try:
        text = await run_in_threadpool(read_pdf_text, content)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "Ce PDF est illisible ou protégé") from e
    if len(text) < 50:
        raise HTTPException(400, "Ce PDF ne contient pas de texte (document scanné ?). Collez le texte de l'offre.")
    return {"text": text}


class RecruiterRunRequest(BaseModel):
    offer_id: str | None = None
    offer_text: str | None = None
    cv_ids: list[str]
    criteria: list[Criterion] | None = None   # critères modifiés par le recruteur ; sinon ceux de l'offre
    anonymize: bool = True
    reflection: bool = True
    use_guard: bool = True


def _config(run_id: str) -> dict:
    return {"configurable": {"thread_id": run_id}, "max_concurrency": 2}


def _save(run: dict) -> None:
    db.save_run(run)


def _new_run(offer_id: str | None, offer_text: str | None, cv_ids: list[str], options: dict) -> dict:
    return {"run_id": uuid.uuid4().hex[:8], "created_at": datetime.now().isoformat(timespec="seconds"),
            "offer_id": offer_id, "offer_text": offer_text, "offer": None,
            "criteria_mode": "none", "cv_ids": cv_ids, "options": options,
            "status": "running", "error": None, "progress": {"done": 0, "total": len(cv_ids)},
            "ranking": [], "suggested_shortlist": [], "shortlist": None, "interviews": [], "rejections": [],
            "messages": [], "drafts": []}


def _get_run(run_id: str) -> dict:
    if run_id not in RUNS:
        raise HTTPException(404, "Lot inconnu")
    return RUNS[run_id]


def load_runs() -> None:
    """Recharge les lots enregistrés. Une analyse coupée par un arrêt du serveur est marquée en erreur."""
    runs = {r["run_id"]: r for r in db.load_runs()}
    for p in OLD_RUNS_DIR.glob("*.json"):
        if p.stem not in runs:
            runs[p.stem] = json.loads(p.read_text(encoding="utf-8"))
            _save(runs[p.stem])
    for run in runs.values():
        if run["status"] == "running":
            run.update(status="error", error="Analyse interrompue par un arrêt du serveur. Relancez-la : "
                                             "les CV déjà notés sont en cache.")
        for r in run["ranking"]:
            tracing.remember(PersonalInfo(name=r.get("name"), email=r.get("email")))
        add_rank_ranges(run["ranking"])   # lots enregistrés avant l'ajout des quasi-égalités
        RUNS[run["run_id"]] = run


def _analyse(run: dict, req: RecruiterRunRequest, cv_paths: list[str]) -> None:
    """Exécute le graphe jusqu'à la validation humaine, en notant la progression CV par CV."""
    try:
        base = _offer(req.offer_id, req.offer_text)
        run["offer"] = {**base, "criteria": [c.model_dump() for c in req.criteria]} if req.criteria else base
        run["criteria_mode"] = edit_mode(OfferCriteria(**base), OfferCriteria(**run["offer"]))
        for update in recruiter_graph.stream(
                {"offer": run["offer"], "base_offer": base, "cv_paths": cv_paths, "options": run["options"]},
                _config(run["run_id"]), stream_mode="updates"):
            if "evaluate_cv" in update:
                run["progress"]["done"] += 1
            elif "rank" in update:
                run["ranking"] = update["rank"]["ranking"]
                for r in run["ranking"]:
                    if r.get("error"):
                        r["error"] = _error_message(Exception(r["error"]))
            elif "__interrupt__" in update:
                run["suggested_shortlist"] = update["__interrupt__"][0].value["suggested_shortlist"]
        run["status"] = "waiting_for_review"
    except Exception as e:  # noqa: BLE001 — l'erreur est montrée au recruteur
        run.update(status="error", error=_error_message(e))
    _save(run)


@app.post("/recruiter/runs", status_code=202)
def start_recruiter_run(req: RecruiterRunRequest):
    """Lance l'analyse en arrière-plan. Suivre l'avancement avec GET /recruiter/runs/{run_id}."""
    if not req.cv_ids:
        raise HTTPException(400, "Choisissez au moins un CV")
    if not req.offer_id and not (req.offer_text or "").strip():
        raise HTTPException(400, "Choisissez une offre ou collez son texte")
    if req.criteria is not None:
        try:
            req.criteria = clean_criteria(req.criteria)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    cat = cv_catalog()
    cv_ids = list(dict.fromkeys(req.cv_ids))
    unknown = [c for c in cv_ids if c not in cat]
    if unknown:
        raise HTTPException(404, f"CV inconnus : {unknown}")
    run = _new_run(req.offer_id, None if req.offer_id else req.offer_text, cv_ids,
                   {"anonymize": req.anonymize, "reflection": req.reflection, "use_guard": req.use_guard})
    RUNS[run["run_id"]] = run
    _save(run)
    threading.Thread(target=_analyse, args=(run, req, [cat[c]["path"] for c in cv_ids]), daemon=True).start()
    return {"run_id": run["run_id"], "status": run["status"]}


@app.get("/recruiter/runs")
def list_runs():
    """Lots analysés, du plus récent au plus ancien."""
    return [{"run_id": r["run_id"], "created_at": r["created_at"], "offer_id": r["offer_id"], "status": r["status"],
             "title": (r["offer"] or {}).get("title") or "Offre en cours de lecture", "n_cvs": len(r["cv_ids"]),
             "source": r.get("source"), "updated_at": r.get("updated_at") or r["created_at"]}
            for r in sorted(list(RUNS.values()), key=lambda r: r.get("updated_at") or r["created_at"], reverse=True)]


@app.get("/recruiter/runs/{run_id}")
def get_run(run_id: str):
    return _get_run(run_id)


class Decision(BaseModel):
    shortlist: list[str]


@app.post("/recruiter/runs/{run_id}/decision")
def decide(run_id: str, decision: Decision):
    """Validation humaine : reprend le graphe avec la shortlist choisie par le recruteur."""
    run = _get_run(run_id)
    with INBOX_LOCK:   # une candidature qui arrive pendant la validation ouvre un nouveau lot
        if run["status"] != "waiting_for_review":
            raise HTTPException(409, "Ce lot n'attend pas de validation")
        run["status"] = "deciding"
    scored = {r["id"] for r in run["ranking"] if r.get("score") is not None}
    unknown = [c for c in decision.shortlist if c not in scored]
    if unknown:
        run["status"] = "waiting_for_review"
        raise HTTPException(400, f"Candidats absents du classement : {unknown}")
    config = _config(run_id)
    try:
        if not recruiter_graph.get_state(config).next:
            # Le serveur a redémarré : on remet le graphe en pause au même endroit, sans rien recalculer.
            recruiter_graph.update_state(config, {"offer": run["offer"], "options": run["options"],
                                                  "ranking": run["ranking"]}, as_node="rank")
            recruiter_graph.invoke(None, config)
        out = recruiter_graph.invoke(Command(resume={"shortlist": decision.shortlist}), config)
    except Exception as e:  # noqa: BLE001
        recruiter_graph.checkpointer.delete_thread(run_id)   # permet de valider à nouveau
        run["status"] = "waiting_for_review"
        raise HTTPException(503, _error_message(e)) from e
    run.update(status="done", shortlist=out["shortlist"], interviews=out.get("interviews", []),
               rejections=out.get("rejections", []))
    _save(run)
    db.journal("décision humaine", run_id=run_id, node="human_review",
               detail=json.dumps({"proposés": run["suggested_shortlist"], "retenus": run["shortlist"]}, ensure_ascii=False))
    return run


class ChatMessage(BaseModel):
    message: str


@app.post("/recruiter/runs/{run_id}/chat")
def chat(run_id: str, msg: ChatMessage):
    """Agent ReAct qui répond sur le lot analysé (il choisit ses outils)."""
    run = _get_run(run_id)
    if not run["ranking"]:
        raise HTTPException(409, "Ce lot n'est pas encore analysé")
    if run_id not in CHATS:
        session = {"offer": run["offer"], "ranking": run["ranking"], "drafts": run["drafts"]}
        CHATS[run_id] = {"agent": build_chat_agent(session, MEMORY)}
    try:
        res = CHATS[run_id]["agent"].invoke({"messages": [("user", msg.message)]},
                                            {"configurable": {"thread_id": f"chat-{run_id}"}})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, _error_message(e)) from e
    last_user = max(i for i, m in enumerate(res["messages"]) if m.type == "human")
    tools = [c["name"] for m in res["messages"][last_user:] for c in (getattr(m, "tool_calls", None) or [])]
    answer = res["messages"][-1].content
    run["messages"] += [{"role": "user", "text": msg.message}, {"role": "assistant", "text": answer, "tools": tools}]
    _save(run)
    return {"answer": answer, "tools_used": tools, "drafts": run["drafts"]}


# ─── Mode candidat ──────────────────────────────────────────────────
class CandidateRequest(BaseModel):
    cv_id: str


CANDIDATE_KEYS = ("profile", "guard", "query", "retrieved", "grades", "relevant_ids", "web_results", "gaps",
                  "target_offer_id", "letter", "letter_reviews", "trace")


def _match(job: dict, cv_path: str) -> None:
    try:
        for state in candidate_graph.stream({"cv_path": cv_path}, {"configurable": {"thread_id": job["job_id"]}},
                                            stream_mode="values"):
            job.update({k: state[k] for k in CANDIDATE_KEYS if k in state})
        job["status"] = "done"
    except Exception as e:  # noqa: BLE001
        job.update(status="error", error=_error_message(e))
    finally:
        MEMORY.delete_thread(job["job_id"])   # le profil du candidat n'est pas conservé


@app.post("/candidate/runs", status_code=202)
def start_candidate_match(req: CandidateRequest):
    """Lance la recherche en arrière-plan. Suivre les étapes avec GET /candidate/runs/{job_id}."""
    cat = cv_catalog()
    if req.cv_id not in cat:
        raise HTTPException(404, "CV inconnu")
    job = {"job_id": uuid.uuid4().hex[:8], "cv_id": req.cv_id, "status": "running", "error": None, "trace": []}
    CANDIDATES[job["job_id"]] = job
    threading.Thread(target=_match, args=(job, cat[req.cv_id]["path"]), daemon=True).start()
    return {"job_id": job["job_id"], "status": job["status"]}


@app.get("/candidate/runs/{job_id}")
def get_candidate_match(job_id: str):
    if job_id not in CANDIDATES:
        raise HTTPException(404, "Recherche inconnue")
    return CANDIDATES[job_id]


@app.get("/journal")
def journal():
    """Appels LLM par étape : nombre, tokens, coût estimé et durée moyenne."""
    return db.journal_summary()


# ─── Évaluation ─────────────────────────────────────────────────────
@app.get("/evaluation")
def evaluation():
    """Résultats mesurés (eval/results.json) ; une valeur nulle n'a pas encore été mesurée."""
    if not EVAL_FILE.exists():
        raise HTTPException(404, "Aucun résultat d'évaluation")
    return json.loads(EVAL_FILE.read_text(encoding="utf-8"))


# ─── Annotation humaine du golden set ───────────────────────────────
TASKS_FILE = GOLDEN_DIR / "tasks.json"
ANNOTATIONS_FILE = GOLDEN_DIR / "annotations.json"
ANNOTATIONS_LOCK = threading.Lock()


def _golden(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


@app.get("/golden")
def golden():
    """Tâches d'annotation et réponses déjà données. Aucun score de l'agent n'est renvoyé."""
    offers = offers_by_id()
    wanted = {i for t in _golden(TASKS_FILE, []) for i in t.get("offer_ids", [t.get("offer_id")])}
    return {"tasks": _golden(TASKS_FILE, []), "annotations": _golden(ANNOTATIONS_FILE, {}),
            "offers": {i: {"title": offers[i]["title"], "text": offer_to_text(offers[i])} for i in wanted}}


class Annotation(BaseModel):
    task_id: str
    grade: int | None = Field(None, ge=0, le=4)   # tâche « screen » : adéquation du CV
    relevant: list[str] | None = None             # tâche « search » : offres pertinentes


@app.post("/golden/annotations")
def annotate(a: Annotation):
    task = next((t for t in _golden(TASKS_FILE, []) if t["id"] == a.task_id), None)
    if not task:
        raise HTTPException(404, "Tâche inconnue")
    if task["type"] == "screen" and a.grade is None or task["type"] == "search" and a.relevant is None:
        raise HTTPException(400, "Réponse incomplète")
    if task["type"] == "search" and not set(a.relevant) <= set(task["offer_ids"]):
        raise HTTPException(400, "Offre hors de la tâche")
    with ANNOTATIONS_LOCK:
        done = _golden(ANNOTATIONS_FILE, {})
        done[a.task_id] = a.grade if task["type"] == "screen" else sorted(a.relevant)
        ANNOTATIONS_FILE.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    return done


# ─── Point d'entrée pour n8n : un CV reçu → une évaluation ──────────
def _add_to_inbox(offer_id: str, offer: dict, row: dict) -> str:
    """Range une candidature dans le lot ouvert de son offre (un nouveau lot si le précédent est validé)."""
    row["received_at"] = datetime.now().isoformat(timespec="seconds")
    with INBOX_LOCK:
        run = next((r for r in list(RUNS.values()) if r.get("source") == "n8n" and r["offer_id"] == offer_id
                    and r["status"] == "waiting_for_review"), None)
        if run is None:
            run = _new_run(offer_id, None, [], {"anonymize": True, "reflection": True, "use_guard": True})
            run.update(source="n8n", offer=offer, status="waiting_for_review")
            RUNS[run["run_id"]] = run
        ranking = rank_candidates([r for r in run["ranking"] if r["id"] != row["id"]] + [row])
        cv_ids = [r["id"] for r in ranking]
        run.update(ranking=ranking, cv_ids=cv_ids, suggested_shortlist=suggest_shortlist(ranking),
                   progress={"done": len(cv_ids), "total": len(cv_ids)},
                   updated_at=datetime.now().isoformat(timespec="seconds"))
        CHATS.pop(run["run_id"], None)
        MEMORY.delete_thread(f"chat-{run['run_id']}")   # l'assistant doit relire le nouveau classement
        _save(run)
        return run["run_id"]


@app.post("/screen")
async def screen(file: UploadFile = File(...), offer_id: str = Form(...)):
    """Évalue un CV envoyé (PDF) pour une offre et l'ajoute aux candidatures reçues, visibles dans la présélection.

    Réponse compacte, prête pour un tableur."""
    up = await upload_cv(file)
    path = UPLOAD_DIR / f"{up['id']}.pdf"
    offer = None
    try:   # dans un thread : l'interface reste disponible pendant la notation
        offer = await run_in_threadpool(_offer, offer_id, None)
        r = await run_in_threadpool(evaluate_cv, path, OfferCriteria(**offer))
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        if offer:   # le recruteur voit aussi les candidatures qui n'ont pas pu être notées
            _add_to_inbox(offer_id, offer, {"id": up["id"], "error": _error_message(e), "score": None})
        raise HTTPException(503, _error_message(e)) from e
    run_id = _add_to_inbox(offer_id, offer, ranking_row(up["id"], r))
    ev = r["evaluation"]
    return {
        "cv_id": up["id"], "offer_id": offer_id, "run_id": run_id,
        "name": r["profile"]["personal"].get("name"), "email": r["profile"]["personal"].get("email"),
        "headline": r["profile"]["headline"], "score": ev["score"], "label": ev["label"],
        "missing_must_haves": ", ".join(ev["missing_must_haves"]),
        "strengths": " | ".join(ev["strengths"]), "gaps": " | ".join(ev["gaps"]), "summary": ev["summary"],
        "suspicious": bool(r["guard"] and r["guard"]["suspicious"]),
        "decision": "à valider par le recruteur",
    }


@app.get("/recap")
def recap(day: date | None = None):
    """Bilan des candidatures reçues par n8n dans la journée, sans aucun nom (appelé chaque soir par n8n)."""
    day = day or date.today()
    offers, total = [], {"recues": 0, "prioritaires": 0, "suspectes": 0, "en_erreur": 0, "a_valider": 0}
    for run in list(RUNS.values()):
        rows = [r for r in run["ranking"] if (r.get("received_at") or "").startswith(day.isoformat())]
        if not rows:
            continue
        n = {"recues": len(rows), "prioritaires": sum((r.get("score") or 0) >= 50 and not r.get("suspicious") for r in rows),
             "suspectes": sum(bool(r.get("suspicious")) for r in rows), "en_erreur": sum(r.get("score") is None for r in rows),
             "a_valider": len(rows) if run["status"] == "waiting_for_review" else 0}
        total = {k: total[k] + n[k] for k in total}
        offers.append(f"{run['offer']['title']} : {n['recues']}")
    return {"jour": day.isoformat(), **total, "detail": " | ".join(offers) or "Aucune candidature reçue"}


@app.post("/route")
def route_request(msg: ChatMessage):
    return {"mode": route(msg.message)}


# ─── Interface web (montée en dernier : les routes de l'API restent prioritaires) ───
class WebFiles(StaticFiles):
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"   # une mise à jour est visible sans vider le cache
        return response


load_runs()
app.mount("/", WebFiles(directory=WEB_DIR, html=True), name="web")


if __name__ == "__main__":
    threading.Thread(target=warm_up, daemon=True).start()   # la première recherche n'attend pas les modèles
    uvicorn.run(app, host="127.0.0.1", port=8000)
