"""Embed short clinic passages and search questions through OpenRouter."""

import math

import httpx

_ENDPOINT = "https://openrouter.ai/api/v1/embeddings"
_BATCH_SIZE = 32


class EmbeddingUnavailable(RuntimeError):
    """A safe message for the search API and the indexing script."""


class Embedder:
    def __init__(self, model_name: str, api_key: str | None):
        if not api_key or not api_key.strip():
            raise EmbeddingUnavailable("Set OPENROUTER_API_KEY in the backend environment.")
        if not model_name.endswith(":free"):
            raise EmbeddingUnavailable("The demo requires a free OpenRouter embedding model.")
        self.name = model_name
        self._key = api_key.strip()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for start in range(0, len(texts), _BATCH_SIZE):
            vectors.extend(self._embed(texts[start : start + _BATCH_SIZE], "document"))
        if vectors and any(len(v) != len(vectors[0]) for v in vectors):
            raise EmbeddingUnavailable("Embedding dimensions changed during indexing.")
        return vectors

    def embed_query(self, question: str) -> list[float]:
        return self._embed([question], "query")[0]

    def _embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        try:
            response = httpx.post(
                _ENDPOINT,
                headers={"Authorization": f"Bearer {self._key}"},
                json={
                    "model": self.name,
                    "input": texts,
                    "input_type": input_type,
                    "encoding_format": "float",
                },
                timeout=httpx.Timeout(10 if input_type == "query" else 60, connect=5),
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise EmbeddingUnavailable(
                f"OpenRouter embedding request failed (HTTP {exc.response.status_code})."
            ) from None
        except httpx.RequestError:
            raise EmbeddingUnavailable("OpenRouter embedding service is unreachable.") from None

        # Match each vector to its source even when the provider reorders a batch.
        try:
            items = sorted(response.json()["data"], key=lambda item: item["index"])
            if [item["index"] for item in items] != list(range(len(texts))):
                raise ValueError
            vectors = [item["embedding"] for item in items]
            for vector in vectors:
                if not isinstance(vector, list) or not vector or len(vector) != len(vectors[0]):
                    raise ValueError
                if not all(math.isfinite(value) for value in vector) or not any(vector):
                    raise ValueError
            return vectors
        except (KeyError, TypeError, ValueError, OverflowError):
            raise EmbeddingUnavailable("OpenRouter returned invalid embedding data.") from None
