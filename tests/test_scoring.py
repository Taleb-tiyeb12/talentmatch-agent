"""Citations vérifiées, score global calculé en Python, boucle de correction."""

from types import SimpleNamespace

import pytest
from conftest import CV, evaluation

from talentmatch import scoring
from talentmatch.scoring import _normalize, aggregate, enforce, quote_in_text, reweight, verify


@pytest.mark.parametrize("quote, found", [
    ("repaired 200 desktop computers", True),
    ("REPAIRED  200\ndesktop computers.", True),            # casse, espaces et retours à la ligne ignorés
    ("repaired 500 servers in a data center", False),
    ("", False),
    ("...", False),
])
def test_quote_in_text(quote, found):
    assert quote_in_text(quote, _normalize(CV)) is found


def test_verify_accepts_real_quotes(good_evaluation, offer):
    assert verify(good_evaluation, offer, CV) == []


def test_verify_reports_each_problem(offer):
    issues = verify(evaluation(("Hardware", 9, ["ten years at Google"]), ("Active Directory", 7, [])), offer, CV)
    assert len(issues) == 3   # nombre de critères, citation inventée, note sans preuve


def test_enforce_removes_invented_quotes():
    ev, corrections = enforce(evaluation(("Hardware", 9, ["ten years at Google"]),
                                         ("Active Directory", 7, ["Managed Active Directory accounts", "invented quote"])), CV)
    assert (ev.scores[0].score, ev.scores[0].evidence) == (0, [])
    assert (ev.scores[1].score, ev.scores[1].evidence) == (7, ["Managed Active Directory accounts"])
    assert len(corrections) == 3


def test_aggregate_is_a_weighted_mean(good_evaluation, offer):
    r = aggregate(good_evaluation, offer)
    assert r["score"] == 58.0                                # (5×8 + 3×6 + 2×0) / (10 × 10)
    assert r["label"] == "possible match"
    assert r["missing_must_haves"] == []                     # VB6 vaut 0 mais n'est que souhaité


def test_missing_must_have_prevents_a_strong_label(offer):
    r = aggregate(evaluation(("Hardware", 10, ["x"]), ("Active Directory", 2, ["x"]), ("VB6", 10, ["x"])), offer)
    assert r["score"] == 76.0
    assert (r["label"], r["missing_must_haves"]) == ("possible match", ["Active Directory"])


def test_reweight_matches_a_direct_calculation(good_evaluation, offer):
    edited = offer.model_copy(deep=True)
    edited.criteria[0].weight, edited.criteria[2].importance = 1, "must_have"
    first = aggregate(good_evaluation, offer)
    r = reweight(first, edited)
    assert r == aggregate(good_evaluation, edited)
    assert r["score"] == 43.3 and r["missing_must_haves"] == ["VB6"]
    assert first["score"] == 58.0                            # le résultat d'origine (en cache) n'est pas modifié


def test_reweight_can_drop_a_criterion(good_evaluation, offer):
    edited = offer.model_copy(update={"criteria": offer.criteria[:2]})
    assert reweight(aggregate(good_evaluation, offer), edited)["score"] == 72.5


def _fake_llm(monkeypatch, *answers):
    answers = list(answers)
    monkeypatch.setattr(scoring, "invoke_resilient",
                        lambda run, fast: ({"parsed": answers.pop(0), "raw": SimpleNamespace(usage_metadata={})}, False))
    return answers


def test_reflection_asks_again_until_quotes_are_real(monkeypatch, good_evaluation, offer):
    bad = evaluation(("Hardware", 9, ["ten years at Google"]), ("Active Directory", 0, []), ("VB6", 0, []))
    left = _fake_llm(monkeypatch, bad, good_evaluation)
    r = scoring.score_cv(CV, offer, use_cache=False)
    assert left == [] and r["score"] == 58.0
    assert [len(a["issues"]) for a in r["verification"]["attempts"]] == [1, 0]


def test_reflection_stops_after_two_revisions(monkeypatch, offer):
    bad = evaluation(("Hardware", 9, ["ten years at Google"]), ("Active Directory", 0, []), ("VB6", 0, []))
    left = _fake_llm(monkeypatch, *[bad.model_copy(deep=True) for _ in range(5)])
    r = scoring.score_cv(CV, offer, use_cache=False)
    assert len(left) == 2                                    # 1 notation + 2 corrections au maximum
    assert r["score"] == 0.0                                 # aucune citation inventée ne survit
