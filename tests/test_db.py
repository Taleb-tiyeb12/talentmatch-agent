"""Journal des appels LLM."""

from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from talentmatch import config, db


def test_journal_keeps_measures_but_no_text(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "j.sqlite")
    handler, run_id = db.JournalHandler(), uuid4()
    handler.on_chat_model_start({}, [["SECRET CV TEXT"]], run_id=run_id,
                                metadata={"langgraph_node": "evaluate_cv", "thread_id": "abc"})
    message = AIMessage("SECRET ANSWER", usage_metadata={"input_tokens": 1000, "output_tokens": 500, "total_tokens": 1500},
                        response_metadata={"model_name": "openai/gpt-oss-120b"})
    handler.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]]), run_id=run_id)
    with db.connect() as con:
        row = dict(con.execute("SELECT * FROM journal").fetchone())
    assert (row["run_id"], row["node"], row["input_tokens"], row["output_tokens"]) == ("abc", "evaluate_cv", 1000, 500)
    assert row["cost_usd"] == pytest.approx(0.00045)          # 1000 × 0,15 + 500 × 0,60 dollars par million
    assert "SECRET" not in str(row)
    assert db.journal_summary()[0]["calls"] == 1
