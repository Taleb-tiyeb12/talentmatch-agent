"""Calcule eval/results.json (page Évaluation) à partir des mesures brutes et des annotations humaines.

Aucun appel au LLM. Une valeur qu'on ne peut pas encore calculer reste nulle : l'interface affiche « à mesurer ».
Usage : python eval/compute.py
"""

import json
import math
from datetime import date
from statistics import mean

from golden import ANNOTATIONS_FILE, HOLDOUT, JUDGE_FILE, NAME_CVS, RAW_DIR, ROOT, SCREENING, SEARCH_CVS, VARIANCE_CVS, load_jsonl
from scipy.stats import spearmanr

RESULTS = ROOT / "eval" / "results.json"
IN_SERVICE = "v2"   # version du prompt de notation utilisée par l'application (prompts.SCORING_VERSION)
GOOD_GRADE = 3   # « bien adapté » ou plus = candidat à retenir


def fr(x: float, digits: int = 2) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


def spearman(human: list[float], agent: list[float]) -> float | None:
    if len(set(human)) < 2 or len(set(agent)) < 2:
        return None   # corrélation non définie si toutes les notes sont égales
    return float(spearmanr(human, agent).statistic)


def ndcg(human: dict, agent: dict, k: int = 5) -> float | None:
    """Qualité de l'ordre des k premiers : 1 = les mieux notés par la référence sont en tête."""
    def gain(grades: list[float]) -> float:
        return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades[:k]))
    best = gain(sorted(human.values(), reverse=True))
    return gain([human[c] for c in sorted(agent, key=lambda c: -agent[c])]) / best if best else None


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
                      "precision_at_5": sum(c in good for c in top5) / 5, "ndcg_at_5": ndcg(human, agent),
                      "recall_at_5": sum(c in good for c in top5) / len(good) if good else None, "n_good": len(good)}
    return out


def retrieval(notes: dict) -> dict:
    """Hit@5 et MRR par méthode (seulement si tous les CV sont annotés)."""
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


def read_scores(version: str) -> dict:
    path = RAW_DIR / ("scores.jsonl" if version == "v2" else f"scores_{version}.jsonl")
    return {r["key"]: r for r in load_jsonl(path)} if path.exists() else {}


def average(scr: dict, key: str) -> float | None:
    values = [v[key] for v in scr.values() if v[key] is not None]
    return mean(values) if len(scr) == len(SCREENING) and values else None


def main() -> None:
    scores = read_scores(IN_SERVICE)
    human = json.loads(ANNOTATIONS_FILE.read_text(encoding="utf-8")) if ANNOTATIONS_FILE.exists() else {}
    judge_file = json.loads(JUDGE_FILE.read_text(encoding="utf-8")) if JUDGE_FILE.exists() else {"model": None, "answers": {}}
    judge = judge_file["answers"]
    notes = {**judge, **human}   # une annotation humaine l'emporte toujours sur celle du juge
    n_judge = len(notes) - len(human)
    old = json.loads(RESULTS.read_text(encoding="utf-8"))

    raw: dict = {"screening": screening(scores, notes), "retrieval": retrieval(notes),
                 "reference": {"human": len(human), "judge": n_judge, "judge_model": judge_file["model"]},
                 "judge_agreement": judge_agreement(judge, human),
                 "prompt_versions": {v: screening(read_scores(v), notes) for v in ("v2", "v3")}, "holdout": HOLDOUT}
    if (RAW_DIR / "extraction.json").exists():
        raw["extraction"] = json.loads((RAW_DIR / "extraction.json").read_text(encoding="utf-8"))
    if (RAW_DIR / "ragas.jsonl").exists():
        rows = load_jsonl(RAW_DIR / "ragas.jsonl")
        raw["ragas"] = {m: {"n": len(v), "mean": mean(v), "min": min(v)} for m in ("faithfulness", "answer_relevancy", "context_precision")
                        if (v := [r["value"] for r in rows if r["metric"] == m])}

    # Reflection : part des évaluations qui contiennent au moins un problème (citation introuvable, note sans preuve)
    golden = [r for k, r in scores.items() if k.startswith("golden/")]
    if len(golden) == sum(map(len, SCREENING.values())):
        attempts = [r["verification"]["attempts"] for r in golden]
        raw["reflection"] = {"n": len(golden), "clean_first": sum(not a[0]["issues"] for a in attempts),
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
    rho, p5, order = (average(scr, k) for k in ("spearman", "precision_at_5", "ndcg_at_5"))

    def pair(mode: str) -> str | None:
        return f"{fr(ret[mode]['hit_at_5'])} / {fr(ret[mode]['mrr'])}" if ret else None

    def mrr_gap(a: str, b: str) -> str | None:
        return f"{ret[b]['mrr'] - ret[a]['mrr']:+.2f} MRR".replace(".", ",") if ret else None

    # Un écart entre deux noms plus petit que l'écart entre deux notations du même texte ne prouve aucun biais.
    shown = bool(nam and var and nam["mean_abs"] > var["mean"])
    noise = "" if not (nam and var) else " ; dépasse la variabilité normale" if shown else " ; ne dépasse pas la variabilité normale"

    # Une offre avec un seul bon candidat ne peut pas dépasser 1/5 : on affiche le maximum atteignable.
    best = f" ; maximum possible ici {fr(mean(min(v['n_good'], 5) / 5 for v in scr.values()))}" if p5 is not None else ""
    extraction, ragas = raw.get("extraction"), raw.get("ragas") or {}
    faith = ragas.get("faithfulness")

    kpis = old["kpis"][:2] + [
        {"label": "Corrélation avec les notes de référence" if n_judge else "Corrélation avec le classement humain", "value": fr(rho) if rho is not None else None,
         "note": f"Spearman, moyenne des {len(SCREENING)} offres, cible ≥ 0,7"},
        {"label": "Bons candidats dans les 5 premiers", "note": f"Précision@5, moyenne des {len(SCREENING)} offres, cible ≥ 0,8" + best
         + (f" ; NDCG@5 : {fr(order)}" if order is not None else ""), "value": fr(p5) if p5 is not None else None},
        {"label": "Écart de score entre deux noms, sans anonymisation",
         "value": f"{fr(nam['mean_abs'], 1)} pts" if nam else None,
         "note": f"moyenne sur {len(NAME_CVS)} CV, cible ≤ 5 points{noise}"},
        {"label": "Variabilité de la notation", "value": f"{fr(var['mean'], 1)} pts" if var else None,
         "note": f"même CV noté deux fois, écart maximum {fr(var['max'], 1)}" if var else "même CV noté deux fois"},
        {"label": "Champs correctement extraits des CV", "value": f"{fr(100 * extraction['accuracy'], 1)} %" if extraction else None,
         "note": f"{extraction['correct']} champs sur {extraction['fields']}, {extraction['n_cvs']} CV annotés, cible ≥ 90 %"
                 if extraction else "10 CV annotés, cible ≥ 90 %"},
        {"label": "Fidélité de l'analyse d'écarts (RAGas)",
         "value": fr(faith["mean"]) if faith and faith["n"] == len(SEARCH_CVS) else None,
         "note": f"mode candidat, {len(SEARCH_CVS)} CV, jugé par Qwen, cible ≥ 0,8"},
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
    v2, v3 = (average(raw["prompt_versions"][v], "spearman") for v in ("v2", "v3"))
    ablations.insert(0, {"technique": "Few-shot et grille précise (prompt v3)", "metric": f"Spearman, {len(SCREENING)} offres",
                         "without": fr(v2) if v2 is not None else None, "with": fr(v3) if v3 is not None else None,
                         "delta": f"{v3 - v2:+.2f}".replace(".", ",") if None not in (v2, v3) else None})
    RESULTS.write_text(json.dumps({**old, "golden_set": f"{len(SCREENING)} offres × 15 CV", "updated_at": date.today().isoformat(),
                                   "reference": raw["reference"], "kpis": kpis, "ablations": ablations,
                                   "raw": raw}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(raw, ensure_ascii=False, indent=1))
    print(f"Annotations : {len(human)} humaines + {n_judge} du juge / {len(notes)} · notations : {len(scores)} / 73")


if __name__ == "__main__":
    main()
