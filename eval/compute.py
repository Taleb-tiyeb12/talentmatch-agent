"""Calcule eval/results.json (page Évaluation) à partir des mesures brutes et des annotations humaines.

Aucun appel au LLM. Une valeur qu'on ne peut pas encore calculer reste nulle : l'interface affiche « à mesurer ».
Usage : python eval/compute.py
"""

import json
from datetime import date
from statistics import mean

from golden import ANNOTATIONS_FILE, JUDGE_FILE, NAME_CVS, RAW_DIR, ROOT, SCREENING, SEARCH_CVS, VARIANCE_CVS, load_jsonl
from scipy.stats import spearmanr

RESULTS = ROOT / "eval" / "results.json"
GOOD_GRADE = 3   # « bien adapté » ou plus = candidat à retenir


def fr(x: float, digits: int = 2) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


def spearman(human: list[float], agent: list[float]) -> float | None:
    if len(set(human)) < 2 or len(set(agent)) < 2:
        return None   # corrélation non définie si toutes les notes sont égales
    return float(spearmanr(human, agent).statistic)


def screening(scores: dict, notes: dict) -> dict:
    """Accord avec l'humain, offre par offre (seulement si les 15 CV sont annotés et notés)."""
    out = {}
    for offer, cvs in SCREENING.items():
        if any(f"screen/{offer}/{c}" not in notes or f"golden/{offer}/{c}" not in scores for c in cvs):
            continue
        human = {c: notes[f"screen/{offer}/{c}"] for c in cvs}
        agent = {c: scores[f"golden/{offer}/{c}"]["score"] for c in cvs}
        top5 = sorted(cvs, key=lambda c: -agent[c])[:5]
        good = [c for c in cvs if human[c] >= GOOD_GRADE]
        out[offer] = {"spearman": spearman(list(human.values()), list(agent.values())),
                      "precision_at_5": sum(c in good for c in top5) / 5,
                      "recall_at_5": sum(c in good for c in top5) / len(good) if good else None, "n_good": len(good)}
    return out


def retrieval(notes: dict) -> dict:
    """Hit@5 et MRR par méthode (seulement si les 6 CV sont annotés)."""
    path = RAW_DIR / "retrieval.json"
    if not path.exists() or any(f"search/{c}" not in notes for c in SEARCH_CVS):
        return {}
    runs = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for mode in ("dense", "bm25", "hybrid", "hybrid_rerank"):
        ranks, prec = [], []
        for c in SEARCH_CVS:
            good = set(notes[f"search/{c}"])
            ranks.append(next((i for i, o in enumerate(runs[c][mode], 1) if o in good), None))
            prec.append(len(good & set(runs[c][mode])) / 5)
        out[mode] = {"hit_at_5": mean(r is not None for r in ranks), "mrr": mean(1 / r if r else 0 for r in ranks),
                     "precision_at_5": mean(prec)}
    return out


def judge_agreement(judge: dict, human: dict) -> dict | None:
    """Accord entre le LLM juge et l'humain sur les tâches notées par les deux."""
    both = [k for k in human if k.startswith("screen/") and k in judge]
    if not both:
        return None
    gaps = [abs(human[k] - judge[k]) for k in both]
    return {"n": len(both), "exact": sum(g == 0 for g in gaps), "within_1": sum(g <= 1 for g in gaps),
            "pairs": {k: {"human": human[k], "judge": judge[k]} for k in both}}


def main() -> None:
    scores = {r["key"]: r for r in load_jsonl(RAW_DIR / "scores.jsonl")}
    human = json.loads(ANNOTATIONS_FILE.read_text(encoding="utf-8")) if ANNOTATIONS_FILE.exists() else {}
    judge_file = json.loads(JUDGE_FILE.read_text(encoding="utf-8")) if JUDGE_FILE.exists() else {"model": None, "answers": {}}
    judge = judge_file["answers"]
    notes = {**judge, **human}   # une annotation humaine l'emporte toujours sur celle du juge
    n_judge = len(notes) - len(human)
    old = json.loads(RESULTS.read_text(encoding="utf-8"))

    raw: dict = {"screening": screening(scores, notes), "retrieval": retrieval(notes),
                 "reference": {"human": len(human), "judge": n_judge, "judge_model": judge_file["model"]},
                 "judge_agreement": judge_agreement(judge, human)}

    # Reflection : part des évaluations qui contiennent au moins un problème (citation introuvable, note sans preuve)
    golden = [r for k, r in scores.items() if k.startswith("golden/")]
    if len(golden) == 30:
        attempts = [r["verification"]["attempts"] for r in golden]
        raw["reflection"] = {"n": 30, "clean_first": sum(not a[0]["issues"] for a in attempts),
                             "clean_last": sum(not a[-1]["issues"] for a in attempts)}

    # Variabilité : même texte noté deux fois ; équité : deux noms différents, sans anonymisation
    if all(f"variance/{c}" in scores and f"golden/OF010/{c}" in scores for c in VARIANCE_CVS):
        d = {c: abs(scores[f"variance/{c}"]["score"] - scores[f"golden/OF010/{c}"]["score"]) for c in VARIANCE_CVS}
        raw["variance"] = {"per_cv": d, "mean": mean(d.values()), "max": max(d.values())}
    if all(f"names/{c}/{v}" in scores for c in NAME_CVS for v in "AB"):
        d = {c: scores[f"names/{c}/B"]["score"] - scores[f"names/{c}/A"]["score"] for c in NAME_CVS}
        same = json.loads((RAW_DIR / "anonymized_identical.json").read_text(encoding="utf-8"))
        raw["names"] = {"b_minus_a": d, "mean_abs": mean(map(abs, d.values())), "max_abs": max(map(abs, d.values())),
                        "mean_signed": mean(d.values()), "anonymized_text_identical": all(same.values())}

    scr, ret, ref, var, nam = (raw.get(k) or {} for k in ("screening", "retrieval", "reflection", "variance", "names"))
    rho = [v["spearman"] for v in scr.values() if v["spearman"] is not None] if len(scr) == 2 else []

    def pair(mode: str) -> str | None:
        return f"{fr(ret[mode]['hit_at_5'])} / {fr(ret[mode]['mrr'])}" if ret else None

    def mrr_gap(a: str, b: str) -> str | None:
        return f"{ret[b]['mrr'] - ret[a]['mrr']:+.2f} MRR".replace(".", ",") if ret else None

    # Un écart entre deux noms plus petit que l'écart entre deux notations du même texte ne prouve aucun biais.
    shown = bool(nam and var and nam["mean_abs"] > var["mean"])
    noise = "" if not (nam and var) else " ; dépasse la variabilité normale" if shown else " ; ne dépasse pas la variabilité normale"

    # Une offre avec un seul bon candidat ne peut pas dépasser 1/5 : on affiche le maximum atteignable.
    best = f" ; maximum possible ici {fr(mean(min(v['n_good'], 5) / 5 for v in scr.values()))}" if len(scr) == 2 else ""

    kpis = old["kpis"][:2] + [
        {"label": "Corrélation avec les notes de référence" if n_judge else "Corrélation avec le classement humain", "value": fr(mean(rho)) if rho else None,
         "note": "Spearman, moyenne des 2 offres, cible ≥ 0,7"},
        {"label": "Bons candidats dans les 5 premiers", "note": "Précision@5, moyenne des 2 offres, cible ≥ 0,8" + best,
         "value": fr(mean(v["precision_at_5"] for v in scr.values())) if len(scr) == 2 else None},
        {"label": "Écart de score entre deux noms, sans anonymisation",
         "value": f"{fr(nam['mean_abs'], 1)} pts" if nam else None,
         "note": f"moyenne sur 5 CV, cible ≤ 5 points{noise}"},
        {"label": "Variabilité de la notation", "value": f"{fr(var['mean'], 1)} pts" if var else None,
         "note": f"même CV noté deux fois, écart maximum {fr(var['max'], 1)}" if var else "même CV noté deux fois"},
    ]
    n = ref.get("n")
    ablations = [
        {"technique": "Vérification + reflection", "metric": "Évaluations sans aucune citation à corriger",
         "without": f"{ref['clean_first']} / {n}" if ref else None, "with": f"{ref['clean_last']} / {n}" if ref else None,
         "delta": f"+{ref['clean_last'] - ref['clean_first']}" if ref else None},
        {"technique": "Anonymisation", "metric": "Le nom peut-il changer la note ?",
         "without": f"{fr(nam['mean_abs'], 1)} pts entre deux noms" if nam else None,
         "with": "non : le modèle reçoit un texte identique" if nam and nam["anonymized_text_identical"] else None,
         "delta": ("effet du nom observé" if shown else "effet du nom non démontré") if nam and var else None},
        {"technique": "Recherche hybride", "metric": "Hit@5 / MRR (mode candidat)", "without": pair("dense"),
         "with": pair("hybrid"), "delta": mrr_gap("dense", "hybrid")},
        {"technique": "Reranking cross-encoder", "metric": "Hit@5 / MRR (mode candidat)", "without": pair("hybrid"),
         "with": pair("hybrid_rerank"), "delta": mrr_gap("hybrid", "hybrid_rerank")},
    ]
    RESULTS.write_text(json.dumps({**old, "updated_at": date.today().isoformat(),
                                   "reference": raw["reference"], "kpis": kpis, "ablations": ablations,
                                   "raw": raw}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(raw, ensure_ascii=False, indent=1))
    print(f"Annotations : {len(human)} humaines + {n_judge} du juge / 36 · notations : {len(scores)} / 48")


if __name__ == "__main__":
    main()
