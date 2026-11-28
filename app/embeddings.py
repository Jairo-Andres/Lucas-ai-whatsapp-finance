"""Generación de embeddings.

- `fastembed`: modelo multilingüe local (ONNX), gratis y sin API. Requiere ~600 MB de RAM.
- `gemini`: API gratuita de Google AI Studio. Se usa en Render (poca memoria).
- `hash`: vectores deterministas por n-gramas de caracteres. Sin descargas; sirve para
  tests y como línea base en las evaluaciones.
"""

import hashlib
import logging
import math
import re
import unicodedata
from functools import lru_cache
from typing import Protocol

from app.config import settings

MODELO_FASTEMBED = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DIMENSIONES = 384


class Embedder(Protocol):
    nombre: str

    def vectorizar(self, textos: list[str]) -> list[list[float]]: ...


def _normalizar(v: list[float]) -> list[float]:
    norma = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norma for x in v]


class HashEmbedder:
    nombre = "hash"

    def __init__(self, dimensiones: int = DIMENSIONES):
        self.dimensiones = dimensiones

    def _uno(self, texto: str) -> list[float]:
        texto = "".join(
            c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn"
        )
        v = [0.0] * self.dimensiones
        for palabra in re.findall(r"\w+", texto):
            marcada = f"#{palabra}#"
            for n in (3, 4):
                for i in range(len(marcada) - n + 1):
                    h = int.from_bytes(hashlib.md5(marcada[i:i + n].encode()).digest()[:4], "little")
                    v[h % self.dimensiones] += 1.0
        return _normalizar(v)

    def vectorizar(self, textos: list[str]) -> list[list[float]]:
        return [self._uno(t) for t in textos]


class FastEmbedder:
    nombre = "fastembed"

    def __init__(self, modelo: str = MODELO_FASTEMBED):
        from fastembed import TextEmbedding  # import perezoso: el modelo pesa ~220 MB

        self._modelo = TextEmbedding(modelo)

    def vectorizar(self, textos: list[str]) -> list[list[float]]:
        return [_normalizar(v.tolist()) for v in self._modelo.embed(textos)]


class GeminiEmbedder:
    """Embeddings por API (capa gratuita de Google AI Studio). Para servidores con poca
    memoria: fastembed no cabe en los 512 MB del plan gratis de Render."""

    nombre = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/models/{modelo}:batchEmbedContents"

    def __init__(self, api_key: str, modelo: str = "gemini-embedding-001", timeout: float = 20.0):
        import httpx

        self._modelo = modelo
        self._http = httpx.Client(timeout=timeout, headers={"x-goog-api-key": api_key})

    def vectorizar(self, textos: list[str]) -> list[list[float]]:
        salida: list[list[float]] = []
        for i in range(0, len(textos), 100):  # límite de la API por lote
            r = self._http.post(self.URL.format(modelo=self._modelo), json={"requests": [
                {"model": f"models/{self._modelo}", "content": {"parts": [{"text": t}]},
                 "outputDimensionality": DIMENSIONES}
                for t in textos[i:i + 100]
            ]})
            r.raise_for_status()
            # Al recortar dimensiones el vector deja de estar normalizado: se normaliza aquí.
            salida += [_normalizar(e["values"]) for e in r.json()["embeddings"]]
        return salida


@lru_cache(maxsize=1)
def crear_embedder() -> Embedder:
    if settings.embeddings == "fastembed":
        return FastEmbedder()
    if settings.embeddings == "gemini":
        if settings.gemini_api_key:
            return GeminiEmbedder(settings.gemini_api_key)
        logging.getLogger(__name__).warning("EMBEDDINGS=gemini sin GEMINI_API_KEY: se usan embeddings hash")
    return HashEmbedder()


def coseno(a: list[float], b: list[float]) -> float:
    """Ambos vectores ya vienen normalizados: el coseno es el producto punto."""
    return sum(x * y for x, y in zip(a, b))
