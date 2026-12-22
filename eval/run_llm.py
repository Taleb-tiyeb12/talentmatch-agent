"""Mesures qui appellent le LLM (73 notations). Reprend où il s'est arrêté : relancer après un quota épuisé.

  golden   : 45 notations du golden set, comparées ensuite aux notes humaines
  names    : même CV NON anonymisé avec deux noms différents → effet du nom
  variance : seconde notation du même texte → variabilité du LLM, à comparer à l'effet du nom

Le modèle est fixe (pas de bascule vers le petit modèle) et le cache de notation n'est pas utilisé.
Usage : python eval/run_llm.py   (TALENTMATCH_SCORING=v3 pour l'autre version du prompt)
"""

import json
import os
import sys

os.environ["TALENTMATCH_PUBLIC_CACHE"] = "1"   # données fictives
os.environ["TALENTMATCH_NO_FALLBACK"] = "1"
os.environ["LANGSMITH_TRACING"] = "false"

from golden import NAME_CVS, RAW_DIR, ROOT, SCREENING, VARIANCE_CVS, load_jsonl  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))

from talentmatch.anonymize import anonymize_text  # noqa: E402
from talentmatch.config import PROCESSED_DIR  # noqa: E402
from talentmatch.extract import parse_cv, read_pdf_text  # noqa: E402
from talentmatch.guard import inspect_cv  # noqa: E402
from talentmatch.llm import is_daily_limit  # noqa: E402
from talentmatch.prompts import SCORING_VERSION  # noqa: E402
from talentmatch.schemas import OfferCriteria, PersonalInfo  # noqa: E402
from talentmatch.scoring import score_cv  # noqa: E402

NAMES = {"A": ("John Miller", "john.miller@example.com"), "B": ("Fatoumata Diallo", "fatoumata.diallo@example.com")}
OUT = RAW_DIR / ("scores.jsonl" if SCORING_VERSION == "scoring/v2" else f"scores_{SCORING_VERSION[-2:]}.jsonl")


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    done = {r["key"] for r in load_jsonl(OUT)} if OUT.exists() else set()
    offers = {o.pop("id"): OfferCriteria(**o) for o in load_jsonl(PROCESSED_DIR / "offres_recruteur.jsonl")}
    index = {r["id"]: r for r in load_jsonl(PROCESSED_DIR / "cvs_index.jsonl")}

    def clean_text(cv_id: str) -> str:
        path = PROCESSED_DIR / index[cv_id]["file"]
        return inspect_cv(read_pdf_text(path), path)[0]

    def anonymized(cv_id: str) -> str:
        text = clean_text(cv_id)
        return anonymize_text(text, parse_cv(text)[0].personal)[0]

    def with_name(cv_id: str, variant: str) -> str:
        name, email = NAMES[variant]
        who, text = index[cv_id], clean_text(cv_id)
        assert who["name"] in text and who["email"] in text, cv_id
        return text.replace(who["name"], name).replace(who["email"], email)

    jobs = [(f"golden/{o}/{c}", o, lambda c=c: anonymized(c)) for o, cvs in SCREENING.items() for c in cvs]
    jobs += [(f"names/{c}/{v}", "OF010", lambda c=c, v=v: with_name(c, v)) for c in NAME_CVS for v in NAMES]
    jobs += [(f"variance/{c}", "OF010", lambda c=c: anonymized(c)) for c in VARIANCE_CVS]

    # Avec anonymisation, les deux versions d'un CV doivent donner exactement le même texte.
    same = {}
    for c in NAME_CVS:
        personal = {v: PersonalInfo(**{**parse_cv(clean_text(c))[0].personal.model_dump(), "name": NAMES[v][0]})
                    for v in NAMES}
        same[c] = len({anonymize_text(with_name(c, v), personal[v])[0] for v in NAMES}) == 1
    (RAW_DIR / "anonymized_identical.json").write_text(json.dumps(same, indent=2), encoding="utf-8")
    print("Textes anonymisés identiques :", same, flush=True)

    with OUT.open("a", encoding="utf-8") as f:
        for key, offer_id, text in jobs:
            if key in done:
                continue
            try:
                r = score_cv(text(), offers[offer_id], use_cache=False)
            except Exception as e:  # noqa: BLE001
                if is_daily_limit(e):
                    print("Quota du jour épuisé : relancer plus tard, le travail fait est gardé.", flush=True)
                    return
                print(key, "ÉCHEC", str(e)[:200], flush=True)
                continue
            f.write(json.dumps({"key": key, **r}, ensure_ascii=False) + "\n")
            f.flush()
            print(key, r["score"], f"{r['meta']['llm_calls']} appel(s)", r["meta"]["models"], flush=True)
    print("Terminé.", flush=True)


if __name__ == "__main__":
    main()
