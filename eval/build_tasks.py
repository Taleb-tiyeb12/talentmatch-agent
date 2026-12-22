"""Prépare les tâches d'annotation : data/golden/tasks.json (ordre mélangé, sans aucun score de l'agent).

Pour la recherche d'offres, on réunit les 5 premiers résultats de chaque méthode (pooling) : l'annotateur
ne sait pas quelle méthode a trouvé quelle offre.
Usage : python eval/build_tasks.py
"""

import json
import os
import random
import sys

os.environ["TALENTMATCH_PUBLIC_CACHE"] = "1"

from golden import GOLDEN_FILE, RAW_DIR, ROOT, SCREENING, SEARCH_CVS, load_jsonl  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))

from talentmatch import prompts  # noqa: E402
from talentmatch.config import PROCESSED_DIR  # noqa: E402
from talentmatch.extract import parse_cv, read_pdf_text  # noqa: E402
from talentmatch.graphs.candidate import profile_to_text  # noqa: E402
from talentmatch.guard import inspect_cv  # noqa: E402
from talentmatch.llm import text_call  # noqa: E402
from talentmatch.rag import search_offers  # noqa: E402

MODES = ("dense", "bm25", "hybrid", "hybrid_rerank")


def main() -> None:
    rng = random.Random(42)
    index = {r["id"]: r for r in load_jsonl(PROCESSED_DIR / "cvs_index.jsonl")}
    tasks = []
    for offer_id in ("OF020", "OF010", "OF003"):
        cvs = list(SCREENING[offer_id])
        rng.shuffle(cvs)
        tasks += [{"id": f"screen/{offer_id}/{c}", "type": "screen", "offer_id": offer_id, "cv_id": c} for c in cvs]

    retrieval = {}
    for cv_id in SEARCH_CVS:
        path = PROCESSED_DIR / index[cv_id]["file"]
        profile = parse_cv(inspect_cv(read_pdf_text(path), path)[0])[0].model_dump()
        query = text_call(prompts.HYDE, {"profile": profile_to_text(profile)}, fast=True, version=prompts.HYDE_VERSION)
        retrieval[cv_id] = {m: [r["id"] for r in search_offers(query, top=5, mode=m)] for m in MODES}
        pool = sorted({i for ids in retrieval[cv_id].values() for i in ids})
        rng.shuffle(pool)
        tasks.append({"id": f"search/{cv_id}", "type": "search", "cv_id": cv_id, "offer_ids": pool})
        print(cv_id, len(pool), "offres à juger", flush=True)

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    (RAW_DIR / "retrieval.json").write_text(json.dumps(retrieval, indent=1), encoding="utf-8")
    GOLDEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN_FILE.write_text(json.dumps(tasks, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(tasks), "tâches")


if __name__ == "__main__":
    main()
