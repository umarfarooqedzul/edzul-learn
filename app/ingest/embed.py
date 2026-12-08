from __future__ import annotations

import hashlib
import math
from typing import Protocol

from app.config import settings


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


_impl: Embedder | None = None


def get_embedder() -> Embedder:
    global _impl
    if _impl is None:
        if settings.embedding_provider.lower() == "fake":
            _impl = FakeEmbedder()
        else:
            _impl = VertexEmbedder()
    return _impl


def set_embedder(embedder: Embedder | None) -> None:
    global _impl
    _impl = embedder


class FakeEmbedder:
    def embed(self, texts: list[str]) -> list[list[float]]:
        return [_fake_vector(text) for text in texts]


class VertexEmbedder:
    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        out: list[list[float]] = []
        for i in range(0, len(texts), 16):
            out.extend(_vertex_batch(texts[i : i + 16]))
        return out


def _fake_vector(text: str) -> list[float]:
    seed = hashlib.sha256(text.encode("utf-8")).digest()
    values: list[float] = []
    while len(values) < 768:
        seed = hashlib.sha256(seed).digest()
        values.extend((byte / 127.5) - 1.0 for byte in seed)
    vec = values[:768]
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def _vertex_batch(texts: list[str]) -> list[list[float]]:
    import google.auth
    import httpx
    from google.auth.transport.requests import Request

    project = settings.google_cloud_project_id
    if not project:
        raise RuntimeError("GOOGLE_CLOUD_PROJECT_ID is required for embeddings.")
    location = settings.vertex_location
    model = settings.embedding_model
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    creds.refresh(Request())
    url = (
        f"https://{location}-aiplatform.googleapis.com/v1/projects/{project}"
        f"/locations/{location}/publishers/google/models/{model}:predict"
    )
    payload = {
        "instances": [{"content": text, "task_type": "RETRIEVAL_DOCUMENT"} for text in texts]
    }
    response = httpx.post(
        url,
        json=payload,
        headers={"Authorization": f"Bearer {creds.token}"},
        timeout=60.0,
    )
    response.raise_for_status()
    predictions = response.json().get("predictions") or []
    vectors: list[list[float]] = []
    for pred in predictions:
        values = None
        if isinstance(pred, dict):
            emb = pred.get("embeddings") or pred.get("embedding") or pred
            if isinstance(emb, dict):
                values = emb.get("values") or emb.get("value")
            elif isinstance(emb, list):
                values = emb
        if not values or len(values) != 768:
            raise RuntimeError("Embedding API returned a vector that is not 768-d.")
        vectors.append([float(v) for v in values])
    if len(vectors) != len(texts):
        raise RuntimeError("Embedding API returned the wrong number of vectors.")
    return vectors
