"""Qdrant-hosted retrieval contracts. No external requests or local ML models."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from qdrant_client import models
from qdrant_client.http.exceptions import ResponseHandlingException

from app.agent.tools import search_clinic_documents
from app.core.config import settings
from app.features.knowledge import service
from app.features.knowledge.chunking import Chunk
from app.features.knowledge.inference import BM25, E5, MODELS, HostedIndex
from app.features.knowledge.vector_store import KnowledgeIndexOutdated, KnowledgeStoreUnavailable


def test_index_writes_both_named_vectors_and_idf():
    client = Mock()
    client.collection_exists.return_value = False
    client.count.return_value.count = 1
    chunk = Chunk("Guide", "guide.pdf", "Parking", "On the street.", [2], 1)
    HostedIndex(client, "test").ingest([chunk])
    config = client.create_collection.call_args.kwargs
    assert config["vectors_config"]["e5"].size == 384
    assert config["sparse_vectors_config"]["bm25"].modifier == models.Modifier.IDF
    point, = client.upsert.call_args.kwargs["points"]
    assert point.payload["models"] == MODELS
    assert {k: doc.model for k, doc in point.vector.items()} == MODELS
    assert all(doc.text == chunk.labelled_text for doc in point.vector.values())
    client.collection_exists.return_value = True
    with pytest.raises(KnowledgeStoreUnavailable):
        HostedIndex(client, "test").ingest([chunk])
    client.upsert.assert_called_once()
    client.delete_collection.assert_not_called()


@pytest.mark.parametrize("mode,model", [("e5", E5), ("bm25", BM25)])
def test_single_search_uses_named_vector(mode, model):
    client = Mock()
    client.query_points.return_value.points = []
    assert HostedIndex(client, "test", mode).search("parking", 4, None) == []
    params = client.query_points.call_args.kwargs
    assert params["query"] == models.Document(text="parking", model=model)
    assert params["using"] == mode
    assert "prefetch" not in params


def test_hybrid_uses_one_request_and_checks_results():
    client = Mock()
    client.query_points.return_value.points = [
        SimpleNamespace(score=0.8, payload={"models": MODELS}),
        SimpleNamespace(score=0.1, payload={"models": MODELS}),
    ]
    index = HostedIndex(client, "test")
    assert index.search("parking", 4, None) == [(0.8, {"models": MODELS})]
    client.query_points.assert_called_once()
    params = client.query_points.call_args.kwargs
    assert params["query"].fusion == models.Fusion.RRF
    assert {p.using: p.query.model for p in params["prefetch"]} == MODELS
    assert all(p.score_threshold > 0 for p in params["prefetch"])
    client.query_points.return_value.points[0].payload = {"models": {"e5": "old"}}
    with pytest.raises(KnowledgeIndexOutdated):
        index.search("parking", 4, None)


async def test_hosted_search_works_without_openrouter_and_fails_safely(client, monkeypatch):
    service.close_knowledge_base()
    remote = Mock()
    remote.query_points.side_effect = ResponseHandlingException(Exception("private"))
    connect = Mock(return_value=remote)
    monkeypatch.setattr(service, "cloud_client", connect)
    monkeypatch.setattr(settings, "knowledge_search", "hybrid")
    monkeypatch.setattr(settings, "openrouter_api_key", None)
    try:
        response = await client.get("/api/v1/knowledge/search", params={"q": "parking"})
        assert connect.call_args.kwargs["inference"] is True
        assert response.status_code == 503
        assert "private" not in response.text
        assert "Do not guess" in await search_clinic_documents.ainvoke({"question": "parking"})
        assert remote.query_points.call_count == 2
    finally:
        service.close_knowledge_base()
    remote.close.assert_called_once()
