"""
Thin ChromaDB wrapper (per the updated tech stack: "Vector Search | ChromaDB").

Used two ways by the pipeline, deliberately kept in separate collections:
  - TranslatorAgent uses a "clauses" collection for few-shot context retrieval over
    the circular corpus.
  - ImpactAnalyzerAgent uses an "obligations" collection of *confirmed* obligations,
    to diff new extractions against - see ImpactAnalyzerAgent.index_confirmed().

chromadb is imported lazily so this module (and anything importing it) stays
importable even before `pip install chromadb` has been run.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

logger = logging.getLogger("anupalan.vector_store")


class VectorStore:
    def __init__(self, collection_name: str, persist_dir: Optional[str] = None):
        try:
            import chromadb
        except ImportError as exc:
            raise RuntimeError("chromadb package not installed - pip install chromadb") from exc

        persist_dir = persist_dir or os.getenv("CHROMA_PERSIST_DIR", ".chroma")
        self._client = chromadb.PersistentClient(path=persist_dir)
        self._collection = self._client.get_or_create_collection(collection_name)

    def upsert(self, doc_id: str, text: str, metadata: Optional[dict] = None) -> None:
        self._collection.upsert(ids=[doc_id], documents=[text], metadatas=[metadata or {}])

    def upsert_many(self, ids: list[str], texts: list[str],
                     metadatas: Optional[list[dict]] = None) -> None:
        if not ids:
            return
        self._collection.upsert(ids=ids, documents=texts, metadatas=metadatas or [{} for _ in ids])

    def query(self, text: str, top_k: int = 5, where: Optional[dict] = None) -> list[dict]:
        """Returns matches sorted by similarity (highest first), each with
        id / text / metadata / similarity (1 - cosine distance, so higher is closer)."""
        result = self._collection.query(query_texts=[text], n_results=top_k, where=where)
        ids = result.get("ids", [[]])[0]
        docs = result.get("documents", [[]])[0]
        metas = result.get("metadatas", [[]])[0]
        dists = result.get("distances", [[]])[0]

        matches = []
        for doc_id, doc, meta, dist in zip(ids, docs, metas, dists):
            similarity = (1 - dist) if dist is not None else None
            matches.append({"id": doc_id, "text": doc, "metadata": meta, "similarity": similarity})
        return matches
