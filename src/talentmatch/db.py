"""Base SQLite : offres, candidats, lots, évaluations, journal, et mémoire des graphes LangGraph.

Un seul fichier local, `talentmatch.sqlite` (ignoré par Git). Le journal garde les mesures de chaque appel LLM
(modèle, tokens, coût estimé, durée) et les décisions humaines, jamais le texte des CV.
"""

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.sqlite import SqliteSaver

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS offers (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, criteria TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS candidates (
    id TEXT PRIMARY KEY, name TEXT, email TEXT, headline TEXT, years_experience REAL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, offer_id TEXT, status TEXT NOT NULL, source TEXT, created_at TEXT NOT NULL,
    data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evaluations (
    run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    candidate_id TEXT NOT NULL, offer_id TEXT, score REAL, label TEXT, confidence REAL, attempts INTEGER,
    suspicious INTEGER, criteria TEXT, error TEXT,
    status TEXT NOT NULL CHECK (status IN ('proposé', 'non proposé', 'validé', 'écarté', 'en erreur')),
    PRIMARY KEY (run_id, candidate_id));
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, event TEXT NOT NULL, run_id TEXT, node TEXT, model TEXT,
    input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL, seconds REAL, detail TEXT);
CREATE INDEX IF NOT EXISTS journal_run ON journal(run_id);
"""

# Prix Groq en dollars par million de tokens (entrée, sortie) : estimation, l'offre gratuite ne facture rien.
PRICES = {"openai/gpt-oss-120b": (0.15, 0.60), "openai/gpt-oss-20b": (0.075, 0.30)}

_ready: set[Path] = set()
_lock = threading.Lock()


def _open(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA secure_delete = ON")   # une donnée supprimée est écrasée dans le fichier
    return con


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Une connexion par opération : utilisable depuis plusieurs threads. Tout est annulé en cas d'erreur."""
    path = Path(config.DB_PATH)
    con = _open(path)
    try:
        with _lock:
            if path not in _ready:
                con.execute("PRAGMA journal_mode = WAL")   # lectures possibles pendant une écriture
                con.executescript(SCHEMA)
                _ready.add(path)
        con.row_factory = sqlite3.Row
        with con:
            yield con
    finally:
        con.close()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ─── Lots et évaluations ────────────────────────────────────────────
def _status(row: dict, run: dict) -> str:
    if row.get("score") is None:
        return "en erreur"
    if run.get("shortlist") is not None:   # décision humaine
        return "validé" if row["id"] in run["shortlist"] else "écarté"
    return "proposé" if row["id"] in run["suggested_shortlist"] else "non proposé"


def save_run(run: dict) -> None:
    """Enregistre le lot complet et une ligne par candidat (pour les requêtes SQL)."""
    with connect() as con:
        con.execute("""INSERT INTO runs VALUES (:run_id, :offer_id, :status, :source, :created_at, :data)
                       ON CONFLICT(run_id) DO UPDATE SET status = excluded.status, data = excluded.data""",
                    {**{k: run.get(k) for k in ("run_id", "offer_id", "status", "source", "created_at")},
                     "data": json.dumps(run, ensure_ascii=False)})
        if run.get("offer") and run.get("offer_id"):
            con.execute("INSERT OR REPLACE INTO offers VALUES (?, ?, ?, ?)",
                        (run["offer_id"], run["offer"]["title"],
                         json.dumps(run["offer"]["criteria"], ensure_ascii=False), _now()))
        con.execute("DELETE FROM evaluations WHERE run_id = ?", (run["run_id"],))
        for r in run["ranking"]:
            if r.get("score") is not None:
                con.execute("INSERT OR REPLACE INTO candidates VALUES (?, ?, ?, ?, ?, ?)",
                            (r["id"], r.get("name"), r.get("email"), r.get("headline"), r.get("years_experience"), _now()))
            con.execute("INSERT INTO evaluations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (run["run_id"], r["id"], run.get("offer_id"), r.get("score"), r.get("label"), r.get("confidence"),
                         len((r.get("verification") or {}).get("attempts", [])), int(bool(r.get("suspicious"))),
                         json.dumps(r.get("criteria"), ensure_ascii=False), r.get("error"), _status(r, run)))


def load_runs() -> list[dict]:
    with connect() as con:
        return [json.loads(r["data"]) for r in con.execute("SELECT data FROM runs ORDER BY created_at")]


def delete_run(run_id: str) -> None:
    with connect() as con:
        con.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))


def delete_candidate(cv_id: str) -> None:
    with connect() as con:
        con.execute("DELETE FROM candidates WHERE id = ?", (cv_id,))
        con.execute("DELETE FROM evaluations WHERE candidate_id = ?", (cv_id,))
    journal("suppression d'un candidat")


# ─── Journal ────────────────────────────────────────────────────────
def journal(event: str, **values) -> None:
    keys = ("run_id", "node", "model", "input_tokens", "output_tokens", "cost_usd", "seconds", "detail")
    with connect() as con:
        con.execute(f"INSERT INTO journal (at, event, {', '.join(keys)}) VALUES (?, ?{', ?' * len(keys)})",
                    (_now(), event, *(values.get(k) for k in keys)))


def journal_summary() -> list[dict]:
    """Appels LLM regroupés par étape et par modèle."""
    with connect() as con:
        return [dict(r) for r in con.execute("""
            SELECT node, model, COUNT(*) AS calls, SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens,
                   ROUND(SUM(cost_usd), 5) AS cost_usd, ROUND(AVG(seconds), 2) AS mean_seconds
            FROM journal WHERE event = 'appel LLM' GROUP BY node, model ORDER BY calls DESC""")]


class JournalHandler(BaseCallbackHandler):
    """Callback LangChain : écrit une ligne de journal après chaque appel LLM."""

    def __init__(self):
        self.started: dict = {}

    def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs):
        self.started[run_id] = (time.perf_counter(), metadata or {})

    def _write(self, run_id, event: str, **values) -> None:
        t0, meta = self.started.pop(run_id, (time.perf_counter(), {}))
        try:
            journal(event, run_id=meta.get("thread_id"), node=meta.get("langgraph_node"),
                    seconds=round(time.perf_counter() - t0, 2), **{"model": meta.get("ls_model_name"), **values})
        except sqlite3.Error:
            pass   # le journal ne doit jamais bloquer l'agent

    def on_llm_end(self, response, *, run_id, **kwargs):
        message = response.generations[0][0].message
        usage = message.usage_metadata or {}
        model = (message.response_metadata or {}).get("model_name")
        tokens = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
        price = PRICES.get(model)
        values = {"model": model} if model else {}
        self._write(run_id, "appel LLM", **values, input_tokens=tokens[0], output_tokens=tokens[1],
                    cost_usd=sum(t * p for t, p in zip(tokens, price)) / 1e6 if price else None)

    def on_llm_error(self, error, *, run_id, **kwargs):
        self._write(run_id, "erreur LLM", detail=type(error).__name__)


# ─── Mémoire des graphes ────────────────────────────────────────────
def checkpointer() -> SqliteSaver:
    """État des graphes conservé après un redémarrage (pause `interrupt`, conversation de l'assistant)."""
    with connect():
        pass   # crée la base si besoin
    saver = SqliteSaver(_open(Path(config.DB_PATH)))
    saver.setup()
    return saver
