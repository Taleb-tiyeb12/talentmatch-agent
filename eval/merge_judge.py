"""Réunit les réponses du LLM juge dans data/golden/judge.json après vérification.

Usage : python eval/merge_judge.py <dossier des réponses> <nom du modèle juge>
"""

import json
import sys
from pathlib import Path

from golden import GOLDEN_FILE, JUDGE_FILE


def main() -> None:
    folder, model = Path(sys.argv[1]), sys.argv[2]
    out = {k: json.loads((folder / f"out_{k}.json").read_text(encoding="utf-8")) for k in ("OF010", "OF020", "search")}
    answers, reasons = {}, {}
    for t in json.loads(GOLDEN_FILE.read_text(encoding="utf-8")):
        r = out[t.get("offer_id", "search")][t["cv_id"]]
        value = r["grade"] if t["type"] == "screen" else sorted(r["relevant"])
        ok = (type(value) is int and 0 <= value <= 4) if t["type"] == "screen" else set(value) <= set(t["offer_ids"])
        if not ok:
            sys.exit(f"Réponse invalide : {t['id']} {value}")
        answers[t["id"]], reasons[t["id"]] = value, r["reason"]
    JUDGE_FILE.write_text(json.dumps({"model": model, "blind": "CV anonymisés, sans les scores de l'agent",
                                      "answers": answers, "reasons": reasons}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(answers), "réponses du juge enregistrées")


if __name__ == "__main__":
    main()
