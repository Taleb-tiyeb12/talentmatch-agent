"""Recherche d'offres (module 3) : hybride BM25 + dense (Chroma) fusionnés par RRF, puis reranking cross-encoder.

Une offre = un document : les offres font ~2 400 caractères et forment une unité de sens,
le découpage en chunks n'apporterait rien ici (et compliquerait l'attribution d'un résultat à une offre).
Les modes `dense`, `hybrid` et `hybrid_rerank` sont comparés dans l'évaluation (jour 6).
"""

import json
import re
import threading
from functools import lru_cache

from .config import CHROMA_DIR, EMBEDDING_MODEL, PROCESSED_DIR, RERANKER_MODEL
from .extract import offer_to_text

COLLECTION = "offers"
RRF_K = 60
_LOAD_LOCK = threading.Lock()


def load_offers() -> list[dict]:
    return [json.loads(line) for line in (PROCESSED_DIR / "offres.jsonl").open(encoding="utf-8")]


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9+#.]+", text.lower())


@lru_cache(maxsize=1)
def _embeddings():
    from langchain_huggingface import HuggingFaceEmbeddings
    return HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL)


@lru_cache(maxsize=1)
def _reranker():
    from sentence_transformers import CrossEncoder
    return CrossEncoder(RERANKER_MODEL)


@lru_cache(maxsize=1)
def _store():
    """Index Chroma persistant ; construit au premier appel."""
    from langchain_chroma import Chroma
    from langchain_core.documents import Document

    store = Chroma(collection_name=COLLECTION, embedding_function=_embeddings(),
                   persist_directory=str(CHROMA_DIR), collection_metadata={"hnsw:space": "cosine"})
    if store._collection.count() == 0:
        offers = load_offers()
        docs = [Document(page_content=offer_to_text(o), metadata={"id": o["id"], "title": o["title"],
                                                                     "function": o["function"]}) for o in offers]
        store.add_documents(docs, ids=[o["id"] for o in offers])
    return store


@lru_cache(maxsize=1)
def _bm25():
    from rank_bm25 import BM25Okapi
    offers = load_offers()
    return BM25Okapi([_tokenize(offer_to_text(o)) for o in offers]), [o["id"] for o in offers]


@lru_cache(maxsize=1)
def offers_by_id() -> dict[str, dict]:
    return {o["id"]: o for o in load_offers()}


def warm_up() -> None:
    """Charge les modèles et l'index une seule fois (~40 s), même si plusieurs recherches arrivent ensemble."""
    with _LOAD_LOCK:
        _store()
        _bm25()


def dense_search(query: str, k: int = 20) -> list[str]:
    return [d.metadata["id"] for d in _store().similarity_search(query, k=k)]


def bm25_search(query: str, k: int = 20) -> list[str]:
    bm25, ids = _bm25()
    scores = bm25.get_scores(_tokenize(query))
    return [ids[i] for i in sorted(range(len(ids)), key=lambda i: -scores[i])[:k]]


def rrf(rankings: list[list[str]], k: int = RRF_K) -> list[str]:
    """Reciprocal Rank Fusion : score = Σ 1 / (k + rang)."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, 1):
            scores[doc_id] = scores.get(doc_id, 0) + 1 / (k + rank)
    return sorted(scores, key=lambda d: -scores[d])


def rerank(query: str, ids: list[str], top: int) -> list[tuple[str, float]]:
    offers = offers_by_id()
    pairs = [(query, offer_to_text(offers[i])[:2000]) for i in ids]
    scores = _reranker().predict(pairs)
    return sorted(zip(ids, map(float, scores)), key=lambda x: -x[1])[:top]


def search_offers(query: str, top: int = 5, mode: str = "hybrid", candidates: int = 20) -> list[dict]:
    """Renvoie les `top` offres : [{id, title, function, score}].

    L'hybride sans reranking est le réglage par défaut : sur les 10 CV du golden set, le cross-encoder (entraîné sur
    des questions courtes) classe moins bien les offres (voir eval/README.md).
    """
    warm_up()
    if mode == "hybrid_rerank":
        with _LOAD_LOCK:
            _reranker()
    if mode == "dense":
        ranked = [(i, None) for i in dense_search(query, top)]
    elif mode == "bm25":
        ranked = [(i, None) for i in bm25_search(query, top)]
    else:
        fused = rrf([dense_search(query, candidates), bm25_search(query, candidates)])
        ranked = [(i, None) for i in fused[:top]] if mode == "hybrid" else rerank(query, fused[:candidates], top)
    offers = offers_by_id()
    return [{"id": i, "title": offers[i]["title"], "function": offers[i]["function"],
             "score": None if s is None else round(s, 3)} for i, s in ranked]
