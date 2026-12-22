"""Évaluation RAGas du mode candidat (module 3) sur les 10 CV de recherche.

  faithfulness      : chaque « acquis » ou « manque » annoncé pour l'offre recommandée est-il prouvé par le profil et l'offre ?
  answer_relevancy  : l'analyse répond-elle à la question posée ?
  context_precision : les bonnes offres (référence du golden set) sont-elles en tête des 5 offres trouvées ?

Le juge (Qwen) est d'une autre famille que l'agent (gpt-oss) : l'agent ne se note pas lui-même.
Qwen n'a que 1 000 tokens de sortie par minute (offre gratuite) : compter environ 1 h 30, en arrière-plan.
Reprend où il s'est arrêté. Usage : python eval/run_ragas.py
"""

import json
import math
import os
import sys
import warnings

os.environ["TALENTMATCH_PUBLIC_CACHE"] = "1"   # données fictives
os.environ["TALENTMATCH_NO_FALLBACK"] = "1"
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["RAGAS_DO_NOT_TRACK"] = "true"
warnings.filterwarnings("ignore")

from golden import JUDGE_FILE, RAW_DIR, ROOT, SEARCH_CVS, load_jsonl  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))

from langchain_groq import ChatGroq  # noqa: E402
from langchain_huggingface import HuggingFaceEmbeddings  # noqa: E402
from ragas import EvaluationDataset, RunConfig, evaluate  # noqa: E402
from ragas.embeddings import LangchainEmbeddingsWrapper  # noqa: E402
from ragas.exceptions import LLMDidNotFinishException  # noqa: E402
from ragas.llms import LangchainLLMWrapper  # noqa: E402
from ragas.metrics import (  # noqa: E402
    Faithfulness,
    LLMContextPrecisionWithReference,
    ResponseRelevancy,
)
from ragas.metrics._faithfulness import NLIStatementOutput, StatementGeneratorOutput  # noqa: E402

from talentmatch.config import EMBEDDING_MODEL, PROCESSED_DIR  # noqa: E402
from talentmatch.extract import offer_to_text  # noqa: E402
from talentmatch.graphs import candidate as c  # noqa: E402
from talentmatch.rag import offers_by_id  # noqa: E402

JUDGE = "qwen/qwen3.8-27b"
OUT = RAW_DIR / "ragas.jsonl"
QUESTION = "Which requirements of these job offers does the candidate meet, and which ones are missing?"


class ChunkedFaithfulness(Faithfulness):
    """Faithfulness de RAGas, avec deux adaptations au quota de sortie du juge :
    l'analyse est déjà une liste d'affirmations (pas besoin de la découper), jugées par paquets de 4."""

    async def _create_statements(self, row, callbacks):
        return StatementGeneratorOutput(statements=row["response"].split("\n"))

    async def _create_verdicts(self, row, statements, callbacks):
        answers = []
        for i in range(0, len(statements), 4):
            try:
                part = await super()._create_verdicts(row, statements[i:i + 4], callbacks)
                answers += part.statements
            except LLMDidNotFinishException:   # réponse trop longue pour le quota : une affirmation à la fois
                for one in statements[i:i + 4]:
                    answers += (await super()._create_verdicts(row, [one], callbacks)).statements
        self.last = [a.model_dump() for a in answers]   # gardé pour relire les verdicts
        return NLIStatementOutput(statements=answers)


def run_agent(path) -> dict:
    """Les vrais nœuds du graphe candidat, sans la lettre de motivation (non évaluée ici)."""
    s: dict = {"cv_path": str(path)}
    for node in (c.read_cv, c.make_query, c.retrieve, c.grade):
        s.update(node(s))
    if c.route_after_grade(s) == "broaden_query":
        for node in (c.broaden_query, c.retrieve, c.grade):
            s.update(node(s))
    s.update(c.gap_analysis(s))
    return s


def samples(s: dict, good: list[str]) -> dict[str, dict]:
    offers = offers_by_id()
    text = {i: f"[{i}] " + offer_to_text(offers[i])[:1800] for i in offers}   # même coupe que dans le prompt de l'agent
    top = s["gaps"][0]
    claims = ([f"The candidate meets this requirement of the offer: {m}" for m in top["matched"]]
              + [f"The candidate profile does not show this requirement of the offer: {m}" for m in top["missing"]])
    facts = "\n".join(f"For the offer {g['title']}, the candidate meets: {'; '.join(g['matched']) or 'nothing'}. "
                      f"Missing from the profile: {'; '.join(g['missing']) or 'nothing'}." for g in s["gaps"])
    profile = "Candidate profile (complete):\n" + s["profile_text"]
    out = {"faithfulness": {"user_input": QUESTION, "response": "\n".join(claims),
                            "retrieved_contexts": [profile, text[top["offer_id"]]]},
           "answer_relevancy": {"user_input": QUESTION, "response": facts,
                                "retrieved_contexts": [profile] + [text[g["offer_id"]] for g in s["gaps"]]}}
    if good:
        out["context_precision"] = {
            "user_input": "Which job offers could this candidate realistically apply to?\n" + s["profile_text"][:1200],
            "retrieved_contexts": [text[r["id"]] for r in s["retrieved"]],
            "reference": "The suitable offers are: " + "; ".join(f"[{i}] {offers[i]['title']}" for i in good)}
    return out


def main() -> None:
    llm = LangchainLLMWrapper(ChatGroq(model=JUDGE, temperature=0, max_tokens=950, max_retries=10, reasoning_effort="none"),
                              bypass_n=True)
    emb = LangchainEmbeddingsWrapper(HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL))
    metrics = {"faithfulness": ChunkedFaithfulness(), "answer_relevancy": ResponseRelevancy(strictness=1),
               "context_precision": LLMContextPrecisionWithReference(name="context_precision")}
    done = {(r["cv_id"], r["metric"]) for r in load_jsonl(OUT)} if OUT.exists() else set()
    files = {r["id"]: r["file"] for r in load_jsonl(PROCESSED_DIR / "cvs_index.jsonl")}
    labels = json.loads(JUDGE_FILE.read_text(encoding="utf-8"))["answers"]

    states = {}
    for name, cv_id in ((m, c) for m in metrics for c in SEARCH_CVS):   # la fidélité (objectif O5) d'abord
        if (cv_id, name) not in done:
            state = states.get(cv_id) or states.setdefault(cv_id, run_agent(PROCESSED_DIR / files[cv_id]))
            sample = samples(state, labels[f"search/{cv_id}"]).get(name)
            if sample is None:   # aucune bonne offre dans la référence : précision non définie
                continue
            res = evaluate(EvaluationDataset.from_list([sample]), metrics=[metrics[name]], llm=llm, embeddings=emb,
                           run_config=RunConfig(max_workers=1, timeout=1500, max_retries=3), show_progress=False)
            value = float(res.to_pandas()[metrics[name].name].iloc[0])
            print(cv_id, name, round(value, 3), flush=True)
            if math.isnan(value):   # erreur du juge : pas enregistrée, sera refaite au prochain lancement
                continue
            with OUT.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"cv_id": cv_id, "metric": name, "value": value, "judge": JUDGE,
                                    "offers": [g["offer_id"] for g in state["gaps"]],
                                    **({"verdicts": metrics[name].last} if name == "faithfulness" else {})},
                                   ensure_ascii=False) + "\n")
    print("Terminé.", flush=True)


if __name__ == "__main__":
    main()
