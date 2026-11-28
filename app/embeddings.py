"""Generación de embeddings.

- `fastembed`: modelo multilingüe local (ONNX), gratis y sin API. Se usa en producción.
- `hash`: vectores deterministas por n-gramas de caracteres. Sin descargas; sirve para
  tests y como línea base en las evaluaciones.
"""

import hashlib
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


@lru_cache(maxsize=1)
def crear_embedder() -> Embedder:
    return FastEmbedder() if settings.embeddings == "fastembed" else HashEmbedder()


def coseno(a: list[float], b: list[float]) -> float:
    """Ambos vectores ya vienen normalizados: el coseno es el producto punto."""
    return sum(x * y for x, y in zip(a, b))
