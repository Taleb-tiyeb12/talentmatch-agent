"""Parcours du recruteur dans l'API et le graphe, avec une notation simulée."""

import time
from concurrent.futures import ThreadPoolExecutor

import api as web
import pytest
from fastapi.testclient import TestClient

from talentmatch import pipeline
from talentmatch.schemas import CVProfile

NOTES = {"CV001": 9, "CV002": 6, "CV003": 1}


@pytest.fixture
def client(monkeypatch, tmp_path):
    calls = []

    def score_cv(text, offer, reflection=True):
        calls.append([c.name for c in offer.criteria])
        details = [{"criterion": c.name, "importance": c.importance, "weight": c.weight, "evidence": ["x"],
                    "justification": "", "score": NOTES.get(text, 7) if i == 0 else 5} for i, c in enumerate(offer.criteria)]
        return {**pipeline.reweight({"criteria": details}, offer), "strengths": [], "gaps": [], "summary": "",
                "confidence": 1, "verification": {}, "meta": {}}

    profile = CVProfile(personal={"name": "Test"}, headline="Tech", summary="", skills=[], experiences=[], education=[])
    monkeypatch.setattr(pipeline, "read_pdf_text", lambda p: web.Path(p).stem)
    monkeypatch.setattr(pipeline, "inspect_cv", lambda t, p: (t, type("G", (), {"to_dict": lambda self: {}})()))
    monkeypatch.setattr(pipeline, "parse_cv", lambda t: (profile, {}))
    monkeypatch.setattr(pipeline, "score_cv", score_cv)
    monkeypatch.setattr(web, "RUNS_DIR", tmp_path)            # ne touche pas aux lots de l'utilisateur
    monkeypatch.setattr(web, "RUNS", {})
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(web, "UPLOAD_DIR", tmp_path / "uploads")
    c = TestClient(web.app)
    c.calls = calls
    return c


def run(client, **body):
    r = client.post("/recruiter/runs", json={"offer_id": "OF010", "cv_ids": list(NOTES), **body})
    assert r.status_code == 202, r.text
    for _ in range(100):
        out = client.get(f"/recruiter/runs/{r.json()['run_id']}").json()
        if out["status"] != "running":
            assert out["status"] == "waiting_for_review", out["error"]
            return out
        time.sleep(0.05)
    raise AssertionError("analyse trop longue")


def base_criteria(client):
    return next(o for o in client.get("/offers/recruiter").json() if o["id"] == "OF010")["criteria"]


def test_new_weights_change_the_score_without_new_criteria_for_the_llm(client):
    first = run(client)
    assert (first["criteria_mode"], [r["id"] for r in first["ranking"]]) == ("none", list(NOTES))
    criteria = base_criteria(client)
    names = [c["name"] for c in criteria]
    for c in criteria[1:]:
        c["weight"] = 1
    second = run(client, criteria=criteria[:3])
    assert second["criteria_mode"] == "weights"
    assert client.calls[-1] == names                          # le LLM reçoit les critères d'origine, déjà en cache
    assert second["ranking"][0]["score"] == round(100 * (5 * 9 + 5 + 5) / 70, 1)
    assert len(second["ranking"][0]["criteria"]) == 3


def test_added_criterion_is_sent_to_the_llm(client):
    new = {"name": "Linux", "description": "Linux administration", "category": "other", "importance": "must_have", "weight": 5}
    out = run(client, criteria=base_criteria(client) + [new])
    assert out["criteria_mode"] == "full" and client.calls[-1][-1] == "Linux"


def test_discriminatory_criterion_is_refused(client):
    new = {"name": "Age under 30", "description": "", "category": "other", "importance": "must_have", "weight": 5}
    r = client.post("/recruiter/runs", json={"offer_id": "OF010", "cv_ids": ["CV001"], "criteria": [new]})
    assert r.status_code == 400 and "discriminant" in r.json()["detail"]
    assert client.calls == []


def test_nothing_is_decided_without_the_recruiter(client):
    out = run(client)
    assert out["shortlist"] is None and out["interviews"] == [] and out["rejections"] == []
    url = f"/recruiter/runs/{out['run_id']}/decision"
    assert client.post(url, json={"shortlist": ["CV999"]}).status_code == 400
    done = client.post(url, json={"shortlist": []}).json()    # personne n'est retenu : pas d'appel au LLM
    assert done["status"] == "done" and len(done["rejections"]) == 3
    assert all("not sent" in r["draft_email"]["status"] for r in done["rejections"])
    assert client.post(url, json={"shortlist": []}).status_code == 409


def deposit(client, content, offer="OF010"):
    return client.post("/screen", files={"file": ("cv.pdf", b"%PDF " + content)}, data={"offer_id": offer})


def inbox(client):
    return [client.get(f"/recruiter/runs/{r['run_id']}").json() for r in client.get("/recruiter/runs").json()
            if r["source"] == "n8n"]


def test_n8n_applications_are_grouped_by_offer(client):
    ids = [deposit(client, c).json()["cv_id"] for c in (b"one", b"two")]
    deposit(client, b"three", "OF020")
    runs = {r["offer_id"]: r for r in inbox(client)}
    assert sorted(runs["OF010"]["cv_ids"]) == sorted(ids) and len(runs["OF020"]["cv_ids"]) == 1
    assert runs["OF010"]["status"] == "waiting_for_review" and runs["OF010"]["shortlist"] is None


def test_same_file_sent_twice_appears_once(client):
    assert deposit(client, b"one").json()["cv_id"] == deposit(client, b"one").json()["cv_id"]
    assert [len(r["ranking"]) for r in inbox(client)] == [1]


def test_simultaneous_applications_are_all_kept(client):
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda i: deposit(client, b"cv%d" % i).status_code, range(12)))
    assert codes == [200] * 12
    assert [len(r["ranking"]) for r in inbox(client)] == [12]


def test_failed_application_is_visible_then_replaced(client, monkeypatch):
    def quota(*a, **k):
        raise RuntimeError("panne")
    with monkeypatch.context() as m:
        m.setattr(web, "evaluate_cv", quota)
        assert deposit(client, b"one").status_code == 503
    assert inbox(client)[0]["ranking"][0]["error"] == "panne"
    deposit(client, b"one")
    assert [r["score"] is not None for r in inbox(client)[0]["ranking"]] == [True]


def test_application_after_a_decision_opens_a_new_batch(client):
    deposit(client, b"one")
    run_id = inbox(client)[0]["run_id"]
    done = client.post(f"/recruiter/runs/{run_id}/decision", json={"shortlist": []})
    assert done.status_code == 200 and len(done.json()["rejections"]) == 1
    deposit(client, b"two")
    assert sorted((r["status"], len(r["cv_ids"])) for r in inbox(client)) == [("done", 1), ("waiting_for_review", 1)]
