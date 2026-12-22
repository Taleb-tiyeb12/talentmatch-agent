"""Configuration centrale : chemins, variables d'environnement et fabrique de LLM."""

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

from . import tracing

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
tracing.setup()   # ici et pas dans l'API : aucun script ne peut envoyer de trace sans le masquage

DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
GOLDEN_DIR = DATA_DIR / "golden"
CHROMA_DIR = ROOT / "chroma_db"
PUBLIC_CACHE_DIR = PROCESSED_DIR / "extracted"   # publié sur GitHub : jeu de données fictif uniquement
PRIVATE_CACHE_DIR = DATA_DIR / "cache_prive"     # ignoré par Git : CV envoyés par les utilisateurs
DB_PATH = Path(os.getenv("TALENTMATCH_DB", ROOT / "talentmatch.sqlite"))

LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
LLM_MODEL_FAST = os.getenv("LLM_MODEL_FAST", "openai/gpt-oss-20b")
RERANKER_MODEL = os.getenv("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
EMBEDDING_MODEL = os.getenv(
    "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
)


def cache_file(kind: str, name: str) -> Path:
    """Emplacement d'un résultat en cache. Tout nouveau résultat est PRIVÉ par défaut : un vrai CV ne peut
    pas se retrouver sur GitHub. Seuls les scripts du jeu de données posent TALENTMATCH_PUBLIC_CACHE=1."""
    public = PUBLIC_CACHE_DIR / kind / name
    if public.exists() or os.getenv("TALENTMATCH_PUBLIC_CACHE") == "1":
        return public
    return PRIVATE_CACHE_DIR / kind / name


@lru_cache(maxsize=1)
def _journal():
    from .db import JournalHandler
    return JournalHandler()


def get_llm(fast: bool = False, temperature: float = 0.0):
    """Renvoie un chat model Groq. `fast=True` pour les tâches simples (routage, traduction)."""
    from langchain_groq import ChatGroq

    if not os.getenv("GROQ_API_KEY"):
        raise RuntimeError("GROQ_API_KEY manquante : copiez .env.example en .env et remplissez-la.")
    return ChatGroq(
        model=LLM_MODEL_FAST if fast else LLM_MODEL,
        temperature=temperature,
        callbacks=[_journal()],
        max_retries=2,
    )
