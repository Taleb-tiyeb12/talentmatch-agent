"""Classement des candidats, avec les quasi-égalités (Python, sans LLM)."""

# Un même CV noté deux fois varie de 8,4 points en moyenne (eval/README.md) : un écart plus petit que
# cette marge ne permet pas de dire qu'un candidat est meilleur qu'un autre.
TIE_MARGIN = 8

SHORTLIST_MIN_SCORE = 50
SHORTLIST_MAX = 5


def add_rank_ranges(ranking: list[dict]) -> None:
    """Ajoute à chaque candidat noté les rangs possibles compte tenu de la marge, par exemple [2, 5]."""
    scores = [r["score"] for r in ranking if r.get("score") is not None]
    for r in ranking:
        if r.get("score") is not None:
            r["rank_range"] = [1 + sum(s >= r["score"] + TIE_MARGIN for s in scores),
                               sum(s > r["score"] - TIE_MARGIN for s in scores)]


def rank_candidates(results: list[dict]) -> list[dict]:
    """Du meilleur score au plus faible ; les CV en erreur sont placés à la fin, sans rang."""
    ok = sorted((r for r in results if r.get("score") is not None),
                key=lambda r: (-r["score"], len(r["missing_must_haves"])))
    for i, r in enumerate(ok, 1):
        r["rank"] = i
    add_rank_ranges(ok)
    return ok + [r for r in results if r.get("score") is None]


def suggest_shortlist(ranking: list[dict]) -> list[str]:
    """Proposition faite au recruteur : jamais un CV signalé, jamais plus de SHORTLIST_MAX candidats."""
    return [r["id"] for r in ranking
            if r.get("score") is not None and r["score"] >= SHORTLIST_MIN_SCORE and not r["suspicious"]][:SHORTLIST_MAX]
