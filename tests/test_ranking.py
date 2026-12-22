from talentmatch.ranking import rank_candidates


def r(id, score, missing=()):
    return {"id": id, "score": score, "missing_must_haves": list(missing)}


def test_order_ties_and_errors():
    out = rank_candidates([r("E", None), r("A", 50, ["Java"]), r("B", 70), r("C", 50)])
    assert [x["id"] for x in out] == ["B", "C", "A", "E"]    # à score égal, moins d'exigences manquantes d'abord
    assert [x.get("rank") for x in out] == [1, 2, 3, None]
    assert "rank_range" not in out[-1]


def test_rank_ranges_show_near_ties():
    out = rank_candidates([r("A", 80), r("B", 60), r("C", 55), r("D", 50), r("E", 42)])
    # B et D ont 10 points d'écart, C est proche des deux ; D et E ont exactement 8 points : pas une quasi-égalité.
    assert [x["rank_range"] for x in out] == [[1, 1], [2, 3], [2, 4], [3, 4], [5, 5]]


def test_no_candidate():
    assert rank_candidates([]) == []
