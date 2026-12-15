"""Offline checks for OpenRouter request formatting and failure handling."""

import httpx
import pytest

from app.agent.tools import search_clinic_documents
from app.core.config import settings
from app.features.knowledge.embeddings import Embedder, EmbeddingUnavailable
from app.features.knowledge.service import close_knowledge_base

MODEL = "nvidia/nemotron-3.5-embed-1b:free"


def test_batches_use_free_model_and_match_the_original_order(monkeypatch):
    calls = []

    def post(url, *, headers, json, timeout):
        assert url == "https://openrouter.ai/api/v1/embeddings"
        assert headers["Authorization"] == "Bearer fake"
        assert json["model"] == MODEL
        assert json["encoding_format"] == "float"
        calls.append((json["input_type"], len(json["input"])))
        data = [
            {"index": i, "embedding": [float(value), 1.0]}
            for i, value in enumerate(json["input"])
        ]
        return httpx.Response(200, json={"data": data[::-1]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    embedder = Embedder(MODEL, "fake")
    assert embedder.embed_documents([]) == []
    vectors = embedder.embed_documents([str(i) for i in range(35)])
    assert [v[0] for v in vectors] == list(range(35))
    assert embedder.embed_query("42") == [42, 1]
    assert calls == [("document", 32), ("document", 3), ("query", 1)]


def test_rejects_paid_model():
    with pytest.raises(EmbeddingUnavailable):
        Embedder(MODEL.removesuffix(":free"), "fake")


@pytest.mark.parametrize("data", [
    [], [{"index": 1, "embedding": [1]}], [{"index": 0, "embedding": []}],
    [{"index": 0, "embedding": [0, 0]}], [{"index": 0, "embedding": ["bad"]}],
    [{"index": 0, "embedding": [1]}, {"index": 0, "embedding": [1]}],
])
def test_invalid_vectors_are_rejected(monkeypatch, data):
    def post(url, **kwargs):
        return httpx.Response(200, json={"data": data}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(EmbeddingUnavailable):
        Embedder(MODEL, "fake").embed_query("test")


@pytest.mark.parametrize("status", [401, 429, 503, None])
def test_provider_failures_do_not_expose_input_or_retry(monkeypatch, status):
    calls = []

    def post(url, **kwargs):
        calls.append(url)
        if status is None:
            raise httpx.ReadTimeout("private")
        return httpx.Response(status, text="private", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(EmbeddingUnavailable) as error:
        Embedder(MODEL, "private").embed_query("private")
    assert "private" not in str(error.value)
    assert len(calls) == 1


async def test_missing_key_degrades_gracefully(client, monkeypatch):
    close_knowledge_base()
    monkeypatch.setattr(settings, "knowledge_search", "openrouter")
    monkeypatch.setattr(settings, "openrouter_api_key", None)
    response = await client.get("/api/v1/knowledge/search", params={"q": "parking"})
    assert response.status_code == 503
    assert "Do not guess" in await search_clinic_documents.ainvoke({"question": "parking"})
