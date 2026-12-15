"""Cloud configuration and migration checks using in-memory Qdrant instances."""

from contextlib import closing
from unittest.mock import Mock

import pytest
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException
from qdrant_client.models import Distance, PointStruct, VectorParams

from app.features.knowledge.vector_store import KnowledgeStoreUnavailable, VectorStore, cloud_client
from scripts.migrate_qdrant import _verify, copy_collection


def test_cosine_verification_allows_rescaling_but_detects_a_changed_direction():
    original = {1: PointStruct(id=1, vector=[0.60003, 0.80004])}
    _verify(original, {1: PointStruct(id=1, vector=[0.6, 0.8])})
    with pytest.raises(ValueError, match="differs"):
        _verify(original, {1: PointStruct(id=1, vector=[0.8, 0.6])})


@pytest.mark.parametrize("url,key", [
    (None, "test"), ("https://test.aws.cloud.qdrant.io", ""),
    ("http://test.aws.cloud.qdrant.io", "test"),
    ("https://test.cloud.qdrant.io.example.com", "test"),
    ("https://test.cloud.qdrant.io/dashboard", "test"),
])
def test_rejects_bad_endpoint_or_incomplete_credentials(url, key):
    with pytest.raises(KnowledgeStoreUnavailable):
        cloud_client(url, key)


def test_cloud_copy_resumes_and_never_replaces_other_data():
    name = "demo"
    points = [
        PointStruct(id=i, vector=[1.0, float(i)], payload={"embedding_model": "demo", "text": str(i)})
        for i in range(93)
    ]
    with closing(QdrantClient(":memory:")) as source, closing(QdrantClient(":memory:")) as dest:
        source.create_collection(name, vectors_config=VectorParams(size=2, distance=Distance.COSINE))
        source.upsert(name, points=points[:64])
        assert copy_collection(source, dest, name, "demo") == 64
        source.upsert(name, points=points[64:])
        assert copy_collection(source, dest, name, "demo") == 93
        assert copy_collection(source, dest, name, "demo") == 93
        with pytest.raises(KnowledgeStoreUnavailable):
            VectorStore(dest, name, cloud=True).check_ingest_target()
        dest.set_payload(name, payload={"text": "other"}, points=[0])
        with pytest.raises(ValueError, match="unexpected documents"):
            copy_collection(source, dest, name, "demo")
        assert dest.retrieve(name, [0])[0].payload["text"] == "other"
        assert source.retrieve(name, [0])[0].payload["text"] == "0"


def test_cloud_outage_hides_provider_response():
    client = Mock()
    client.get_collection.side_effect = ResponseHandlingException(Exception("private"))
    with pytest.raises(KnowledgeStoreUnavailable) as error:
        VectorStore(client, "test", cloud=True).search([1.0], 1, 0.0, "test")
    assert "private" not in str(error.value)
