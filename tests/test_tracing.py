"""Les traces envoyées à LangSmith ne contiennent aucune donnée personnelle (envoi simulé, sans réseau)."""

import json

import langsmith
import pytest
from langchain_core.runnables import RunnableLambda

from talentmatch import tracing
from talentmatch.schemas import PersonalInfo


class FakeSession:
    """Remplace la session HTTP : garde tout ce qui serait envoyé."""

    def __init__(self):
        self.sent, self.headers = [], {}

    def request(self, method, url, **kwargs):
        data = kwargs.get("data")
        if hasattr(data, "read"):
            data = data.read()
        self.sent.append(data if isinstance(data, bytes) else str(data).encode())
        r = __import__("requests").Response()
        r.status_code, r._content = 202, b"{}"
        return r

    def mount(self, *a):
        pass

    def close(self):
        pass


@pytest.fixture
def traces(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test")
    monkeypatch.setattr(tracing, "_known", set())
    session = FakeSession()
    clients = []

    def make(**kwargs):
        clients.append(tracing.MaskingClient(api_url="http://localhost:1", session=session, auto_batch_tracing=False, **kwargs))
        return clients[0]

    assert tracing.setup(make)

    def sent():
        clients[0].flush()
        return b"".join(session.sent).decode()
    yield sent
    langsmith.configure(client=None, enabled=False)


def test_traces_are_sent_with_personal_data_masked(traces):
    tracing.remember(PersonalInfo(name="Mary Johnson", email="mary@example.com", location="Boston MA"))
    RunnableLambda(lambda x: {"letter": "Mary has worked in Boston MA", "mail": "mary@example.com", "score": 78.9},
                   name="etape_visible").invoke({"names": ["MARY JOHNSON"], "phone": "(555) 123-4567"})
    text = traces()
    assert "etape_visible" in text and "78.9" in text and json.dumps(tracing.MASK)[1:-1] in text or tracing.MASK in text
    for secret in ("mary", "johnson", "boston", "123-4567"):
        assert secret not in text.lower()


def test_unknown_objects_classes_and_errors_are_masked_too(traces):
    """Cas trouvés avec une vraie trace : Command de LangGraph (nom envoyé) et classe Pydantic (envoi en échec)."""
    from langgraph.types import Command
    tracing.remember(PersonalInfo(name="Mary Johnson"))
    RunnableLambda(lambda x: Command(update={"messages": ["Mary Johnson is first"]}), name="commande").invoke("x")
    RunnableLambda(lambda x: {"schema": PersonalInfo}, name="classe").invoke("x")

    def fail(x):
        raise ValueError("bad answer about Mary Johnson")
    with pytest.raises(ValueError):
        RunnableLambda(fail, name="erreur").invoke("x")
    text = traces()
    assert all(n in text for n in ("commande", "classe", "erreur", "is first", "bad answer about"))
    assert "mary" not in text.lower() and "johnson" not in text.lower()


def test_extraction_is_not_traced(traces):
    with tracing.untraced():
        RunnableLambda(lambda x: x, name="extraction").invoke("raw CV")
    assert "raw CV" not in traces()


def test_disabled_without_a_key(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    assert tracing.setup() is False


def test_masking_is_installed_as_soon_as_the_config_is_loaded(monkeypatch):
    """Un script qui n'utilise pas l'API ne doit pas pouvoir envoyer de trace non masquée."""
    import importlib

    from talentmatch import config
    called = []
    monkeypatch.setattr(tracing, "setup", lambda: called.append(True))
    importlib.reload(config)
    assert called
