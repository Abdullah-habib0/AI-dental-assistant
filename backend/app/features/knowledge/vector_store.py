"""Stores chunk vectors in Qdrant and searches them.

This is the only file that knows about Qdrant. Qdrant keeps each chunk's text and details
alongside its vector, so there is no separate table for chunks.

Cloud mode uses a cluster's HTTPS endpoint. Local mode keeps the index in a folder.
"""

import re
import threading
import uuid
from dataclasses import asdict

from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ApiException, UnexpectedResponse
from qdrant_client.models import Distance, PointStruct, VectorParams

from app.features.knowledge.chunking import Chunk

_UPLOAD_BATCH = 64


class KnowledgeStoreUnavailable(RuntimeError):
    """A storage error suitable for the search API."""


def cloud_client(url: str | None, api_key: str | None, *, inference: bool = False) -> QdrantClient:
    url = (url or "").strip().rstrip("/")
    if not re.fullmatch(r"https://[a-z0-9.-]+\.cloud\.qdrant\.io(?::(?:443|6333))?", url):
        raise KnowledgeStoreUnavailable("Set QDRANT_URL to the HTTPS Qdrant Cloud cluster endpoint.")
    if not api_key or not api_key.strip():
        raise KnowledgeStoreUnavailable("Set QDRANT_API_KEY to the cluster's Database API key.")
    return QdrantClient(
        url=url, port=443, api_key=api_key.strip(), timeout=10, cloud_inference=inference
    )


class KnowledgeNotIngested(Exception):
    """Search was asked for before the documents were loaded."""


class KnowledgeIndexOutdated(Exception):
    """The stored vectors were made by a different embedding model.

    Vectors from two different models can't be compared - the scores would be
    meaningless - so search refuses to run until the documents are ingested again.
    """


class VectorStore:
    def __init__(self, client: QdrantClient, collection: str, *, cloud: bool = False):
        self._client = client
        self._collection = collection
        self._cloud = cloud
        self._dimension: int | None = None
        self._lock = threading.Lock()  # one operation at a time on the shared client

    def check_ingest_target(self) -> None:
        """Reject a live cloud collection before consuming embedding requests."""
        if self._cloud and self._client.collection_exists(self._collection):
            raise KnowledgeStoreUnavailable(
                "Cloud collection already exists. Index into a new KNOWLEDGE_COLLECTION."
            )

    def replace_all(self, chunks: list[Chunk], vectors: list[list[float]], model_name: str) -> None:
        """Rebuild a local index or populate a fresh cloud collection."""
        if len(chunks) != len(vectors) or not chunks:
            raise ValueError("Need the same, non-zero number of chunks and vectors.")

        points = [
            PointStruct(
                # The same chunk always gets the same id, so re-running ingest is repeatable.
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{chunk.source}#{index}")),
                vector=vector,
                payload={**asdict(chunk), "label": chunk.label, "embedding_model": model_name},
            )
            for index, (chunk, vector) in enumerate(zip(chunks, vectors))
        ]
        with self._lock:
            if not self._cloud and self._client.collection_exists(self._collection):
                self._client.delete_collection(self._collection)
            self._dimension = None
            self._client.create_collection(
                self._collection,
                vectors_config=VectorParams(size=len(vectors[0]), distance=Distance.COSINE),
            )
            for start in range(0, len(points), _UPLOAD_BATCH):
                self._client.upsert(self._collection, points=points[start : start + _UPLOAD_BATCH])

    def search(self, vector: list[float], limit: int, min_score: float, model_name: str) -> list[tuple[float, dict]]:
        """The closest chunks, best first, leaving out any that score below min_score."""
        try:
            return self._search(vector, limit, min_score, model_name)
        except UnexpectedResponse as exc:
            if exc.status_code == 404:
                raise KnowledgeNotIngested("The clinic document collection is missing.") from None
            raise KnowledgeStoreUnavailable("The document index is unavailable.") from None
        except ApiException:
            raise KnowledgeStoreUnavailable("The document index is unavailable.") from None

    def _search(self, vector: list[float], limit: int, min_score: float, model_name: str) -> list[tuple[float, dict]]:
        with self._lock:
            # The cloud collection is immutable for this process. Only the first
            # search needs to fetch its configuration.
            if self._dimension is None:
                if not self._cloud and not self._client.collection_exists(self._collection):
                    raise KnowledgeNotIngested("The clinic documents haven't been loaded. Run the ingest script.")
                params = self._client.get_collection(self._collection).config.params.vectors
                if not isinstance(params, VectorParams) or params.distance != Distance.COSINE:
                    raise KnowledgeIndexOutdated("Expected a single cosine vector per document.")
                self._dimension = params.size
            if self._dimension != len(vector):
                raise KnowledgeIndexOutdated("Embedding dimensions changed. Run the ingest script again.")
            # No score cut-off here. The model check below has to see results even when
            # they would all be cut - otherwise vectors from the wrong model would just
            # look like "nothing relevant found", with no error.
            hits = self._client.query_points(
                self._collection, query=vector, limit=limit, with_payload=True
            ).points

        for hit in hits:
            if hit.payload.get("embedding_model") != model_name:
                raise KnowledgeIndexOutdated(
                    f"Stored vectors were made with {hit.payload.get('embedding_model')!r} but the "
                    f"app now uses {model_name!r}. Run the ingest script again."
                )
        return [(hit.score, hit.payload) for hit in hits if hit.score >= min_score]

    def close(self) -> None:
        """Release the Qdrant folder, so another program (like the ingest script) can use it."""
        with self._lock:
            self._client.close()

    def count(self) -> int:
        with self._lock:
            if not self._client.collection_exists(self._collection):
                return 0
            return self._client.count(self._collection).count
