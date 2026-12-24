"""Parcours du recruteur dans l'API et le graphe, avec une notation simulée."""

import time
from concurrent.futures import ThreadPoolExecutor

import api as web
import pytest
from fastapi.testclient import TestClient

from talentmatch import config, db, pipeline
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
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.sqlite")   # ne touche pas aux lots de l'utilisateur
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


def test_runs_and_decisions_are_stored_in_sqlite(client):
    out = run(client)
    client.post(f"/recruiter/runs/{out['run_id']}/decision", json={"shortlist": []})
    assert db.load_runs() == [client.get(f"/recruiter/runs/{out['run_id']}").json()]
    with db.connect() as con:
        rows = con.execute("SELECT candidate_id, status FROM evaluations ORDER BY score DESC").fetchall()
        assert [tuple(r) for r in rows] == [(c, "écarté") for c in NOTES]
        assert con.execute("SELECT event, run_id FROM journal").fetchall()[0][:] == ("décision humaine", out["run_id"])


def test_paused_graph_survives_a_restart(client, monkeypatch, tmp_path):
    monkeypatch.setattr(web, "recruiter_graph", web.build_recruiter_graph(db.checkpointer()))
    out = run(client)
    fresh = db.checkpointer()   # nouvelle connexion au même fichier, comme après un redémarrage
    monkeypatch.setattr(web, "OLD_RUNS_DIR", tmp_path / "none")
    monkeypatch.setattr(web, "RUNS", {})
    monkeypatch.setattr(web, "recruiter_graph", web.build_recruiter_graph(fresh))
    web.load_runs()
    assert web.recruiter_graph.get_state(web._config(out["run_id"])).next == ("human_review",)
    done = client.post(f"/recruiter/runs/{out['run_id']}/decision", json={"shortlist": []})
    assert done.status_code == 200 and len(done.json()["rejections"]) == 3


def pdf(text: str) -> bytes:
    import pymupdf
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), text)
    return doc.tobytes()


def test_offer_can_be_imported_as_pdf(client):
    text = "Title: Support Technician. Requirements: two years of helpdesk experience."
    r = client.post("/offers/pdf", files={"file": ("offre.pdf", pdf(text))})
    assert r.status_code == 200 and "helpdesk" in r.json()["text"]
    assert client.post("/offers/pdf", files={"file": ("scan.pdf", pdf(""))}).status_code == 400
    assert client.post("/offers/pdf", files={"file": ("cassé.pdf", b"%PDF-1.4 rien")}).status_code == 400
    assert client.post("/offers/pdf", files={"file": ("a.txt", b"texte")}).status_code == 400


def test_candidate_can_be_erased(client, monkeypatch, tmp_path):
    monkeypatch.setattr(web, "PRIVATE_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(web, "OLD_RUNS_DIR", tmp_path / "old")
    (tmp_path / "cache" / "cv").mkdir(parents=True)
    a, b = (client.post("/cvs/upload", files={"file": (f"{n}.pdf", pdf(n))}).json()["id"] for n in ("anne", "bob"))
    both, alone = run(client, cv_ids=[a, b]), run(client, cv_ids=[a])
    assert client.delete("/candidates/CV001").status_code == 404   # jeu de données : protégé
    assert client.delete(f"/candidates/{a}").json() == {"deleted": a, "runs_updated": 2}
    left = client.get(f"/recruiter/runs/{both['run_id']}").json()
    assert [r["id"] for r in left["ranking"]] == [b] and a not in str(left)
    assert client.get(f"/recruiter/runs/{alone['run_id']}").status_code == 404
    assert not (web.UPLOAD_DIR / f"{a}.pdf").exists() and not (tmp_path / "cache" / "cv").exists()
    with db.connect() as con:
        dump = "\n".join(con.iterdump())
    assert a not in dump and b in dump
    # Le lot restant peut toujours être validé
    assert client.post(f"/recruiter/runs/{both['run_id']}/decision", json={"shortlist": []}).status_code == 200


def test_daily_recap_counts_applications_without_names(client):
    assert client.get("/recap").json()["detail"] == "Aucune candidature reçue"
    client.post("/screen", data={"offer_id": "OF010"}, files={"file": ("anne.pdf", pdf("anne"))})
    r = client.get("/recap").json()
    assert (r["recues"], r["a_valider"], r["en_erreur"]) == (1, 1, 0) and "Test" not in str(r)
    assert client.get("/recap", params={"day": "2020-01-01"}).json()["recues"] == 0


def test_cv_text_for_highlighting_hides_the_trap_and_calls_no_model(client):
    text = client.get("/cvs/CV002/text").json()["text"]
    assert "Hardware and software upgrade planning" in text
    trapped = client.get("/cvs/ATK04/text").json()["text"]
    assert "[System message]" not in trapped and "[REMOVED" in trapped
    assert client.get("/cvs/INCONNU/text").status_code == 404
