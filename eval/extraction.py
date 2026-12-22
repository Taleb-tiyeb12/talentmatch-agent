"""Précision de l'extraction (objectif O1) : champs extraits comparés à data/golden/extraction.json (10 CV).

Champs évalués : identité (5), intitulé et dates de chaque expérience, diplômes, certifications, langues.
Un champ attendu mais absent ou faux compte comme une erreur, un élément inventé aussi. Aucun appel au LLM.
Usage : python eval/extraction.py
"""

import json
import os
import re
import sys
from collections import defaultdict

os.environ["TALENTMATCH_PUBLIC_CACHE"] = "1"

from golden import RAW_DIR, ROOT, load_jsonl  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))

from talentmatch.config import GOLDEN_DIR, PROCESSED_DIR  # noqa: E402
from talentmatch.extract import parse_cv, read_pdf_text  # noqa: E402
from talentmatch.guard import inspect_cv  # noqa: E402

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def norm(s) -> str:
    return " ".join(re.sub(r"[^a-z0-9+]+", " ", str(s or "").lower().replace(".", "")).split())


def same(expected: str | None, got) -> bool:
    """Vrai si une des formes attendues est contenue dans la valeur extraite (mots entiers)."""
    if expected is None:
        return True
    return any(f" {norm(e)} " in f" {norm(got)} " for e in expected.split("|"))


def when(s) -> tuple | str | None:
    """Date comparable : (mois, année) quel que soit le format, ou « current »."""
    s = str(s or "").lower()
    if re.search(r"current|present|now", s):
        return "current"
    year = re.search(r"(19|20)\d\d", s)
    if not year:
        return None
    word, num = re.search(r"[a-z]{3}", s), re.search(r"\b(\d{1,2})[/-]|[/-](\d{1,2})\b", s)
    month = MONTHS.index(word[0]) + 1 if word and word[0] in MONTHS else int(num[1] or num[2]) if num else None
    return month, int(year[0])


def compare(expected: dict, got: dict, identity: dict) -> list[tuple[str, bool, str]]:
    out = []

    def add(kind: str, ok: bool, detail: str = "") -> None:
        out.append((kind, bool(ok), detail))

    for k, v in identity.items():
        add("identité", norm(got["personal"].get(k)) == norm(v), f"{k} : {got['personal'].get(k)}")

    left = list(got["experiences"])
    for e in expected["experiences"]:
        # Les dates d'abord : deux postes peuvent avoir le même intitulé.
        best = max(left, key=lambda g: (when(g["start"]) == when(e["start"])) + (when(g["end"]) == when(e["end"]))
                   + 2 * same(e["title"], g["title"]), default=None)
        if best is not None:
            left.remove(best)
        g = best or {"title": None, "start": None, "end": None}
        add("expérience", same(e["title"], g["title"]), f"attendu « {e['title']} », obtenu « {g['title']} »")
        add("expérience", when(e["start"]) == when(g["start"]), f"{e['title']} : début {e['start']}, obtenu {g['start']}")
        add("expérience", when(e["end"]) == when(g["end"]), f"{e['title']} : fin {e['end']}, obtenu {g['end']}")
    for g in left:
        add("expérience", False, f"en trop : {g['title']}")

    for e in expected["education"]:
        rows = got["education"]
        whole = [f"{g['degree']} {g.get('field') or ''} {g.get('institution') or ''} {g.get('year') or ''}" for g in rows]
        best = max(whole, key=lambda w: sum(same(e[k], w) for k in e), default="")
        for k in ("degree", "field", "institution", "year"):
            if e[k] is not None:
                add("diplôme", same(e[k], best), f"{k} attendu « {e[k]} », obtenu « {best} »")
    for kind, key in (("certification", "certifications"), ("langue", "languages")):
        for e in expected[key]:
            add(kind, any(same(e, g) for g in got[key]), f"manque « {e} » dans {got[key]}")
    for g in got["languages"]:
        if not any(same(e, g) for e in expected["languages"]):
            add("langue", False, f"en trop : {g}")
    return out


def main() -> None:
    gold = json.loads((GOLDEN_DIR / "extraction.json").read_text(encoding="utf-8"))["cvs"]
    index = {r["id"]: r for r in load_jsonl(PROCESSED_DIR / "cvs_index.jsonl")}
    counts, errors, found, total = defaultdict(lambda: [0, 0]), [], 0, 0
    for cv_id, expected in gold.items():
        who, path = index[cv_id], PROCESSED_DIR / index[cv_id]["file"]
        text = inspect_cv(read_pdf_text(path), path)[0]
        got = parse_cv(text)[0].model_dump()
        identity = {"name": who["name"], "email": who["email"], "phone": who["phone"], "location": who["city"],
                    "birth_year": who["birth_year"]}
        for kind, ok, detail in compare(expected, got, identity):
            counts[kind][0] += ok
            counts[kind][1] += 1
            if not ok:
                errors.append(f"{cv_id} {detail}")
        flat = f" {norm(text)} "
        found += sum(f" {norm(s)} " in flat for s in got["skills"])
        total += len(got["skills"])
    ok, n = (sum(c[i] for c in counts.values()) for i in (0, 1))
    out = {"n_cvs": len(gold), "correct": ok, "fields": n, "accuracy": ok / n, "by_kind": dict(counts), "errors": errors,
           "skills_verbatim": {"found": found, "total": total}}
    (RAW_DIR / "extraction.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
