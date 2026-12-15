"""Эмбеддинги и векторный поиск.

Провайдеры:
- local  — детерминированная хэш-векторизация (слова + символьные n-граммы). Работает без сети и ключей,
           подходит для лексически-семантического поиска; качество ниже нейросетевых моделей.
- voyage — нейросетевые мультиязычные эмбеддинги Voyage AI (рекомендуется для продакшена).
Эмбеддинги переиспользуются: пересчитываются только при изменении текста (embedding_hash).
"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata

import numpy as np

from .config import settings

DIM = 768
_WORD = re.compile(r"[\wáàâãéêíóôõúçñü]+", re.IGNORECASE)


def text_hash(text: str) -> str:
    return hashlib.sha256(f"{settings.embeddings_provider}:{text}".encode()).hexdigest()


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower()
    return text


def _stem(w: str) -> str:
    # грубый стемминг для ru/pt/en/es: обрезаем окончания, чтобы «интервью/интервью-формат», «roliki/rolik» сближались
    return w[:6] if len(w) > 6 else w


def _local_embed(text: str) -> list[float]:
    vec = np.zeros(DIM, dtype=np.float32)
    words = _WORD.findall(_normalize(text))
    for w in words:
        for tok, weight in ((f"w:{_stem(w)}", 1.0), (f"f:{w}", 0.5)):
            h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "little")
            vec[h % DIM] += weight if (h >> 63) & 1 == 0 else -weight
        padded = f"#{w}#"
        for i in range(len(padded) - 2):
            g = padded[i:i + 3]
            h = int.from_bytes(hashlib.blake2b(("c:" + g).encode(), digest_size=8).digest(), "little")
            vec[h % DIM] += 0.25 if (h >> 63) & 1 == 0 else -0.25
    n = float(np.linalg.norm(vec))
    if n > 0:
        vec /= n
    return vec.tolist()


def _voyage_embed(texts: list[str], input_type: str) -> list[list[float]]:
    import httpx2 as httpx

    r = httpx.post("https://api.voyageai.com/v1/embeddings",
                   headers={"Authorization": f"Bearer {settings.voyage_api_key}"},
                   json={"input": texts, "model": settings.voyage_model, "input_type": input_type}, timeout=60)
    r.raise_for_status()
    return [d["embedding"] for d in r.json()["data"]]


def embed(text: str, input_type: str = "document") -> list[float]:
    return embed_many([text], input_type)[0]


def embed_many(texts: list[str], input_type: str = "document") -> list[list[float]]:
    if settings.embeddings_provider == "voyage" and settings.voyage_api_key:
        return _voyage_embed(texts, input_type)
    return [_local_embed(t) for t in texts]


def cosine(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    va, vb = np.asarray(a, dtype=np.float32), np.asarray(b, dtype=np.float32)
    na, nb = float(np.linalg.norm(va)), float(np.linalg.norm(vb))
    if na == 0 or nb == 0:
        return 0.0
    return float(va @ vb / (na * nb))


def top_k(query_vec: list[float], items: list[tuple[object, list[float] | None]], k: int = 10,
          min_score: float = -1.0) -> list[tuple[object, float]]:
    scored = [(obj, cosine(query_vec, v)) for obj, v in items if v]
    scored = [s for s in scored if s[1] >= min_score and not math.isnan(s[1])]
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:k]
