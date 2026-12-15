"""Qdrant-hosted retrieval. Both named vectors use the same text and point ID."""

import uuid
from dataclasses import asdict

from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ApiException, UnexpectedResponse

from app.features.knowledge.chunking import Chunk
from app.features.knowledge.vector_store import (
    KnowledgeIndexOutdated, KnowledgeNotIngested, KnowledgeStoreUnavailable,
)

E5 = "intfloat/multilingual-e5-small"
BM25 = "qdrant/bm25"
MODELS = {"e5": E5, "bm25": BM25}
MIN_SCORES = {"e5": 0.80, "bm25": 4.0, "hybrid": 0.45}


class HostedIndex:
    def __init__(self, client: QdrantClient, collection: str, mode: str = "hybrid"):
        self.client = client
        self.collection = collection
        self.mode = mode

    def ingest(self, chunks: list[Chunk]) -> None:
        if not chunks:
            raise ValueError("No document passages to index.")
        if self.client.collection_exists(self.collection):
            raise KnowledgeStoreUnavailable("Choose a new KNOWLEDGE_COLLECTION before rebuilding.")
        self.client.create_collection(
            self.collection,
            vectors_config={"e5": models.VectorParams(size=384, distance=models.Distance.COSINE)},
            sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        points = [
            models.PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{chunk.source}#{index}")),
                vector={
                    name: models.Document(text=chunk.labelled_text, model=model)
                    for name, model in MODELS.items()
                },
                payload={**asdict(chunk), "label": chunk.label, "models": MODELS},
            )
            for index, chunk in enumerate(chunks)
        ]
        for start in range(0, len(points), 16):
            self.client.upsert(self.collection, points=points[start:start + 16], wait=True, timeout=60)
        if self.client.count(self.collection, exact=True).count != len(points):
            raise KnowledgeStoreUnavailable("The new document index is incomplete.")

    def search(
        self, question: str, limit: int, min_score: float | None, *, mode: str | None = None
    ) -> list[tuple[float, dict]]:
        mode = mode or self.mode
        if min_score is None:
            min_score = MIN_SCORES[mode]
        if mode == "hybrid":
            # Fusion scores reflect rank, even for weak matches. Remove weak
            # candidates before fusion unless benchmarking the raw rankings.
            params = {
                "prefetch": [
                    models.Prefetch(
                        query=models.Document(text=question, model=model),
                        using=name, limit=max(10, limit),
                        score_threshold=MIN_SCORES[name] if min_score > 0 else None,
                    )
                    for name, model in MODELS.items()
                ],
                "query": models.FusionQuery(fusion=models.Fusion.RRF),
            }
        else:
            params = {"query": models.Document(text=question, model=MODELS[mode]), "using": mode}
        try:
            hits = self.client.query_points(
                self.collection, **params, limit=limit, with_payload=True, with_vectors=False
            ).points
        except UnexpectedResponse as exc:
            if exc.status_code == 404:
                raise KnowledgeNotIngested("The clinic document collection is missing.") from None
            raise KnowledgeStoreUnavailable("Qdrant inference is unavailable.") from None
        except ApiException:
            raise KnowledgeStoreUnavailable("Qdrant inference is unavailable.") from None
        if any(not h.payload or h.payload.get("models") != MODELS for h in hits):
            raise KnowledgeIndexOutdated("Document models changed. Rebuild the index.")
        return [(h.score, h.payload) for h in hits if h.score >= min_score]

    def close(self) -> None:
        self.client.close()
