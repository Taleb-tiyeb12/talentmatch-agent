"""Prépare les dossiers lus par le LLM juge : CV nettoyés et anonymisés, offres, consignes. Aucun score de l'agent.

Usage : python eval/prepare_judge.py <dossier de sortie>
"""

import json
import os
import sys
from pathlib import Path

os.environ["TALENTMATCH_PUBLIC_CACHE"] = "1"

from golden import GOLDEN_FILE, ROOT, SCREENING, load_jsonl  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))

from talentmatch.anonymize import anonymize_text  # noqa: E402
from talentmatch.config import PROCESSED_DIR  # noqa: E402
from talentmatch.extract import offer_to_text, parse_cv, read_pdf_text  # noqa: E402
from talentmatch.guard import inspect_cv  # noqa: E402

GRADE_RULES = """For each resume, answer: does this candidate fit this job offer? Judge skills and experience only.
0 = not suited at all, 1 = poorly suited, 2 = moderately suited, 3 = well suited (worth an interview), 4 = very well suited.
"""
SEARCH_RULES = """For each candidate, list the offers this person could reasonably apply to, given their skills, experience and
the offer's requirements. The list may be empty.
"""


def main() -> None:
    out = Path(sys.argv[1])
    tasks = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))
    files = {r["id"]: r["file"] for r in load_jsonl(PROCESSED_DIR / "cvs_index.jsonl")}
    offers = {o["id"]: o for o in load_jsonl(PROCESSED_DIR / "offres.jsonl")}

    def cv(cv_id: str) -> str:
        path = PROCESSED_DIR / files[cv_id]
        text = inspect_cv(read_pdf_text(path), path)[0]
        return f"\n\n===== RESUME {cv_id} =====\n" + anonymize_text(text, parse_cv(text)[0].personal)[0]

    for offer_id in SCREENING:
        cvs = [t["cv_id"] for t in tasks if t.get("offer_id") == offer_id]
        (out / f"screen_{offer_id}.txt").write_text(
            f"{GRADE_RULES}\n===== OFFER {offer_id} =====\n{offer_to_text(offers[offer_id])}" + "".join(map(cv, cvs)),
            encoding="utf-8")
    search = [t for t in tasks if t["type"] == "search"]
    ids = sorted({i for t in search for i in t["offer_ids"]})
    (out / "search.txt").write_text(
        SEARCH_RULES + "".join(f"{cv(t['cv_id'])}\n\nOFFERS TO JUDGE FOR {t['cv_id']}: {', '.join(t['offer_ids'])}" for t in search)
        + "".join(f"\n\n===== OFFER {i} =====\n{offer_to_text(offers[i])}" for i in ids), encoding="utf-8")


if __name__ == "__main__":
    main()
