"""Copy the legacy OpenRouter collection to Qdrant Cloud without re-embedding PDFs."""

import math
from contextlib import closing
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ApiException, UnexpectedResponse
from qdrant_client.models import Distance, PointStruct, VectorParams

from app.core.config import settings
from app.features.knowledge.vector_store import KnowledgeStoreUnavailable, cloud_client


def _points(client: QdrantClient, name: str) -> dict:
    """Read the small demo collection, including every vector and its citation data."""
    points = {}
    offset = None
    while True:
        batch, offset = client.scroll(
            name, offset=offset, limit=64, with_payload=True, with_vectors=True
        )
        points.update((point.id, point) for point in batch)
        if offset is None:
            return points


def _verify(original: dict, remote: dict) -> None:
    for key, point in remote.items():
        other = original.get(key)
        if other is None or point.payload != other.payload or not isinstance(point.vector, list):
            raise ValueError("Cloud collection contains unexpected documents. Stopping.")
        # Qdrant normalizes cosine vectors on upload. Compare unit vectors so a
        # change in length alone does not look like a change in search results.
        local_norm = math.hypot(*other.vector)
        cloud_norm = math.hypot(*point.vector)
        if (
            len(point.vector) != len(other.vector) or not local_norm or not cloud_norm
            or not all(
                math.isclose(x / local_norm, y / cloud_norm, abs_tol=1e-7)
                for x, y in zip(other.vector, point.vector)
            )
        ):
            raise ValueError("Cloud vector differs from its local original. Stopping.")


def copy_collection(source: QdrantClient, target: QdrantClient, name: str, model: str) -> int:
    if not source.collection_exists(name):
        raise ValueError("Local document collection is missing.")
    params = source.get_collection(name).config.params.vectors
    if not isinstance(params, VectorParams) or params.distance != Distance.COSINE:
        raise ValueError("Expected one cosine vector per passage.")
    original = _points(source, name)
    if not original or any(
        not p.payload or p.payload.get("embedding_model") != model
        or not isinstance(p.vector, list) or len(p.vector) != params.size
        for p in original.values()
    ):
        raise ValueError("Local vectors are missing or use a different embedding model.")

    if target.collection_exists(name):
        existing = target.get_collection(name).config.params.vectors
        if not isinstance(existing, VectorParams) or (existing.size, existing.distance) != (
            params.size, params.distance
        ):
            raise ValueError("Cloud collection has a different vector configuration.")
    else:
        target.create_collection(name, vectors_config=VectorParams(size=params.size, distance=params.distance))

    # A retry after an interrupted upload only sends missing points.
    remote = _points(target, name)
    _verify(original, remote)
    missing = [
        PointStruct(id=p.id, vector=p.vector, payload=p.payload)
        for p in original.values() if p.id not in remote
    ]
    for start in range(0, len(missing), 64):
        target.upsert(name, points=missing[start : start + 64], wait=True)
    if missing:
        remote = _points(target, name)
        _verify(original, remote)
    if original.keys() != remote.keys():
        raise ValueError("Incomplete cloud upload. Run the migration again to resume.")
    return len(remote)


def main() -> None:
    if not (Path(settings.qdrant_path) / "meta.json").is_file():
        raise SystemExit("Local Qdrant data missing. Run from the backend directory.")
    with (
        closing(QdrantClient(path=settings.qdrant_path)) as source,
        closing(cloud_client(settings.qdrant_url, settings.qdrant_api_key)) as target,
    ):
        count = copy_collection(source, target, settings.openrouter_collection, settings.embedding_model)
    print(f"Verified {count} document vectors, IDs and payloads in Qdrant Cloud.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KnowledgeStoreUnavailable) as exc:
        raise SystemExit(str(exc)) from None
    except UnexpectedResponse as exc:
        raise SystemExit(f"Qdrant Cloud returned HTTP {exc.status_code}. Check the cluster and key permissions.") from None
    except ApiException:
        raise SystemExit("Qdrant Cloud request failed. Check connectivity and retry.") from None
