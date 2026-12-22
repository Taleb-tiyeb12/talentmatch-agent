"""Extrait en JSON les 30 CV (PDF) et les offres du mode recruteur.

Reprend où il s'est arrêté (cache disque) et espace les appels pour respecter le quota Groq
(8 000 tokens/minute, 100 requêtes/jour/modèle).

Sortie : data/processed/cvs_extracted.jsonl, data/processed/offres_recruteur.jsonl
Usage  : python scripts/extract_all.py [--offers-only]
"""

import json
import os
import sys
import time
from pathlib import Path

os.environ["TALENTMATCH_PUBLIC_CACHE"] = "1"   # jeu de données fictif : le cache peut être publié
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from talentmatch.config import PROCESSED_DIR  # noqa: E402
from talentmatch.extract import offer_to_text, parse_cv, parse_offer, read_pdf_text  # noqa: E402

# Offres utilisées pour le mode recruteur (choisies pour correspondre aux profils des CV)
RECRUITER_OFFERS = ["OF010", "OF020", "OF003"]  # support IT, développeur .NET, chef de projet digital
PAUSE_SECONDS = 25  # ~3 500 tokens par CV → 2 CV par minute max


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open(encoding="utf-8")]


def main() -> None:
    offers = {o["id"]: o for o in load_jsonl(PROCESSED_DIR / "offres.jsonl")}
    with (PROCESSED_DIR / "offres_recruteur.jsonl").open("w", encoding="utf-8") as f:
        for oid in RECRUITER_OFFERS:
            criteria, meta = parse_offer(offer_to_text(offers[oid]))
            print(f"{oid} {criteria.title} : {len(criteria.criteria)} critères {meta}", flush=True)
            f.write(json.dumps({"id": oid, **criteria.model_dump()}, ensure_ascii=False) + "\n")
            if not meta["cached"]:
                time.sleep(PAUSE_SECONDS)
    if "--offers-only" in sys.argv:
        return

    index = load_jsonl(PROCESSED_DIR / "cvs_index.jsonl")
    total_in = total_out = 0
    with (PROCESSED_DIR / "cvs_extracted.jsonl").open("w", encoding="utf-8") as f:
        for row in index:
            text = read_pdf_text(PROCESSED_DIR / row["file"])
            try:
                profile, meta = parse_cv(text)
            except Exception as e:  # noqa: BLE001 — on continue, le cache permettra de reprendre
                print(f"{row['id']} ÉCHEC : {str(e)[:200]}", flush=True)
                time.sleep(PAUSE_SECONDS)
                continue
            total_in += meta.get("input_tokens") or 0
            total_out += meta.get("output_tokens") or 0
            print(f"{row['id']} {profile.headline[:40]:40} {len(profile.skills):3} compétences {meta}", flush=True)
            f.write(json.dumps({"id": row["id"], **profile.model_dump()}, ensure_ascii=False) + "\n")
            if not meta["cached"]:
                time.sleep(PAUSE_SECONDS)
    print(f"Terminé. Tokens : {total_in} en entrée, {total_out} en sortie.")


if __name__ == "__main__":
    main()
