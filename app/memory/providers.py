"""Embedding provider interface and OpenAI-compatible HTTP implementation."""

from __future__ import annotations

import json
import os
from typing import Protocol, Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class EmbeddingProvider(Protocol):
    """Produces one fixed-width vector for each supplied text, in input order."""

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class EmbeddingProviderError(RuntimeError):
    pass


class OpenAICompatibleEmbeddingProvider:
    """Adapter for providers exposing POST /embeddings with OpenAI response shape.

    Configure EMBEDDING_BASE_URL, EMBEDDING_MODEL, and EMBEDDING_API_KEY. The
    API key is only sent in the Authorization header and is never logged.
    """

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str,
        timeout_seconds: float = 30,
    ) -> None:
        if not base_url.startswith(("https://", "http://")):
            raise ValueError("Embedding base URL must use HTTP or HTTPS")
        if not model or not api_key:
            raise ValueError("Embedding model and API key are required")
        self._endpoint = base_url.rstrip("/") + "/embeddings"
        self._model = model
        self._api_key = api_key
        self._timeout = timeout_seconds

    @classmethod
    def from_environment(cls) -> OpenAICompatibleEmbeddingProvider:
        return cls(
            base_url=os.environ["EMBEDDING_BASE_URL"],
            model=os.environ["EMBEDDING_MODEL"],
            api_key=os.environ["EMBEDDING_API_KEY"],
            timeout_seconds=float(os.environ.get("EMBEDDING_TIMEOUT", "30")),
        )

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        body = json.dumps({"model": self._model, "input": list(texts)}).encode()
        request = Request(
            self._endpoint,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=self._timeout) as response:
                payload = json.loads(response.read())
        except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            # Do not include exception text: HTTP libraries may include request details.
            raise EmbeddingProviderError(
                f"Embedding request failed ({type(exc).__name__})"
            ) from None
        try:
            rows = sorted(payload["data"], key=lambda row: row["index"])
            vectors = [[float(value) for value in row["embedding"]] for row in rows]
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingProviderError("Embedding response has an invalid shape") from exc
        if len(vectors) != len(texts) or not vectors or not vectors[0]:
            raise EmbeddingProviderError("Embedding response count or dimensions are invalid")
        dimensions = len(vectors[0])
        if any(len(vector) != dimensions for vector in vectors):
            raise EmbeddingProviderError("Embedding vectors have inconsistent dimensions")
        return vectors


class ChromaDefaultEmbeddingProvider:
    """Local Chroma ONNX embedding model for deployments without an API provider.

    Chroma downloads its default all-MiniLM-L6-v2 model into its normal cache on
    first use. No API key or application `.env` changes are required.
    """

    def __init__(self, embedding_function=None) -> None:
        if embedding_function is None:
            try:
                from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
            except ImportError as exc:
                raise RuntimeError("Install chromadb to use local semantic embeddings") from exc
            embedding_function = DefaultEmbeddingFunction()
        self._embedding_function = embedding_function

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            raw = self._embedding_function(list(texts))
            vectors = [[float(value) for value in row] for row in raw]
        except Exception as exc:
            raise EmbeddingProviderError(
                f"Local Chroma embedding failed ({type(exc).__name__})"
            ) from None
        if len(vectors) != len(texts) or not vectors or not vectors[0]:
            raise EmbeddingProviderError("Local embedding count or dimensions are invalid")
        dimensions = len(vectors[0])
        if any(len(vector) != dimensions for vector in vectors):
            raise EmbeddingProviderError("Local embedding vectors have inconsistent dimensions")
        return vectors


def embedding_provider_from_environment() -> EmbeddingProvider:
    """Select the configured remote adapter or Chroma's local model fallback."""
    names = ("EMBEDDING_BASE_URL", "EMBEDDING_MODEL", "EMBEDDING_API_KEY")
    present = [bool(os.environ.get(name)) for name in names]
    if not any(present):
        return ChromaDefaultEmbeddingProvider()
    if not all(present):
        raise ValueError("Configure EMBEDDING_BASE_URL, EMBEDDING_MODEL, and EMBEDDING_API_KEY together")
    return OpenAICompatibleEmbeddingProvider.from_environment()


class ChromaEmbeddingFunction:
    """Bridges the provider abstraction to Chroma's embedding-function contract."""

    def __init__(self, provider: EmbeddingProvider) -> None:
        self._provider = provider

    def __call__(self, input: list[str]) -> list[list[float]]:
        return self._provider.embed(input)
