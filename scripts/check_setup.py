"""Vérifie que l'environnement est prêt : imports, clés, appel Groq."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from talentmatch import config  # noqa: E402


def check(label: str, ok: bool, detail: str = "") -> bool:
    print(f"[{'OK' if ok else '--'}] {label}{' — ' + detail if detail else ''}")
    return ok


def main() -> None:
    check("Python 3.11", sys.version_info[:2] == (3, 11), sys.version.split()[0])
    for mod in ["langchain", "langgraph", "langchain_groq", "chromadb",
                "sentence_transformers", "rank_bm25", "fitz", "fastapi", "streamlit", "fpdf"]:
        try:
            __import__(mod)
            check(f"import {mod}", True)
        except Exception as e:  # noqa: BLE001
            check(f"import {mod}", False, str(e))

    check("Fichier .env", (config.ROOT / ".env").exists())
    check("KAGGLE_USERNAME / KAGGLE_KEY", bool(os.getenv("KAGGLE_USERNAME") and os.getenv("KAGGLE_KEY")))
    if check("GROQ_API_KEY", bool(os.getenv("GROQ_API_KEY"))):
        try:
            reply = config.get_llm(fast=True).invoke("Réponds uniquement par : prêt").content
            check("Appel Groq", True, reply.strip()[:40])
        except Exception as e:  # noqa: BLE001
            check("Appel Groq", False, str(e)[:200])


if __name__ == "__main__":
    main()
