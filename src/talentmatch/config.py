"""Configuration centrale : chemins, variables d'environnement et fabrique de LLM."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
GOLDEN_DIR = DATA_DIR / "golden"
CHROMA_DIR = ROOT / "chroma_db"
DB_PATH = ROOT / "talentmatch.sqlite"

LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
LLM_MODEL_FAST = os.getenv("LLM_MODEL_FAST", "openai/gpt-oss-20b")
RERANKER_MODEL = os.getenv("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
EMBEDDING_MODEL = os.getenv(
    "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
)


def get_llm(fast: bool = False, temperature: float = 0.0):
    """Renvoie un chat model Groq. `fast=True` pour les tâches simples (routage, traduction)."""
    from langchain_groq import ChatGroq

    if not os.getenv("GROQ_API_KEY"):
        raise RuntimeError("GROQ_API_KEY manquante : copiez .env.example en .env et remplissez-la.")
    return ChatGroq(
        model=LLM_MODEL_FAST if fast else LLM_MODEL,
        temperature=temperature,
        max_retries=2,
    )
