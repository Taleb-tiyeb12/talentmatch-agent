"""Aucun test n'appelle un LLM ni le réseau : ils se lancent sans clé et sans quota."""

import os

import tempfile

os.environ["TALENTMATCH_DB"] = os.path.join(tempfile.mkdtemp(), "test.sqlite")   # jamais la vraie base
os.environ["LANGSMITH_TRACING"] = "false"
os.environ.setdefault("GROQ_API_KEY", "test")   # certains modules exigent une clé au chargement

import pytest  # noqa: E402
import requests  # noqa: E402

from talentmatch import scoring  # noqa: E402
from talentmatch.schemas import Criterion, CriterionScore, CVEvaluation, OfferCriteria  # noqa: E402

CV = "John Smith\nHelpdesk technician since 2015.\nInstalled and repaired 200 desktop computers.\nManaged Active Directory accounts."


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    """Garde-fou : un appel imprévu au LLM ou à Prompt Guard fait échouer le test."""
    def forbidden(*a, **k):
        raise AssertionError("Un test a essayé d'appeler un modèle")
    monkeypatch.setattr(scoring, "invoke_resilient", forbidden)
    monkeypatch.setattr("talentmatch.extract.invoke_resilient", forbidden)
    monkeypatch.setattr("talentmatch.llm.invoke_resilient", forbidden)
    monkeypatch.setattr(requests, "post", forbidden)


def criterion(name, weight=5, importance="must_have", description=None):
    return Criterion(name=name, category="skill", importance=importance, weight=weight,
                     description=description or f"{name} expected")


@pytest.fixture
def offer():
    return OfferCriteria(title="Technician", summary="Support role", criteria=[
        criterion("Hardware", 5), criterion("Active Directory", 3), criterion("VB6", 2, "nice_to_have")])


def evaluation(*scores):
    """scores : (critère, note, citations)"""
    return CVEvaluation(scores=[CriterionScore(criterion=c, score=s, evidence=e, justification="") for c, s, e in scores],
                        strengths=["repairs"], gaps=[], summary="ok", confidence=0.8)


@pytest.fixture
def good_evaluation():
    return evaluation(("Hardware", 8, ["repaired 200 desktop computers"]),
                      ("Active Directory", 6, ["Managed Active Directory accounts"]), ("VB6", 0, []))
