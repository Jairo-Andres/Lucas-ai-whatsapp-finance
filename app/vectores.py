"""Almacén vectorial sobre la misma base de datos.

- Postgres (Supabase): columna `vector(384)` de pgvector, búsqueda por distancia
  coseno en SQL con índice HNSW (ver `sql/001_pgvector.sql`).
- SQLite (local y tests): el vector se guarda como JSON y el coseno se calcula en Python.

Las colecciones separan los datos: "docs" para documentos y "mov:<usuario_id>"
para los movimientos de cada usuario (nunca se mezclan usuarios).
"""

from dataclasses import dataclass

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, Float, Integer, String, Text, delete, literal, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base
from app.embeddings import DIMENSIONES, Embedder, coseno


class Vector_(Base):
    __tablename__ = "vectores"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    coleccion: Mapped[str] = mapped_column(String(64), index=True)
    ref: Mapped[str] = mapped_column(String(128))  # id externo: fragmento o movimiento
    texto: Mapped[str] = mapped_column(Text)
    metadatos: Mapped[dict] = mapped_column(JSON, default=dict)
    embedding: Mapped[list] = mapped_column(JSON().with_variant(Vector(DIMENSIONES), "postgresql"))


def distancia_coseno(q: list[float]):
    """`embedding <=> :q` de pgvector. Se arma a mano porque la columna usa `with_variant`
    (JSON en SQLite) y su comparador no expone `cosine_distance`."""
    return Vector_.embedding.op("<=>", return_type=Float)(literal(q, type_=Vector(DIMENSIONES)))


@dataclass(frozen=True)
class Resultado:
    ref: str
    texto: str
    metadatos: dict
    puntaje: float  # similitud coseno, de -1 a 1


class AlmacenVectorial:
    def __init__(self, s: Session, embedder: Embedder):
        self.s = s
        self.embedder = embedder
        self.es_postgres = s.get_bind().dialect.name == "postgresql"

    def agregar(
        self, coleccion: str, items: list[tuple[str, str, dict]], textos_a_vectorizar: list[str] | None = None
    ) -> int:
        """items = [(ref, texto, metadatos)]. Por defecto se vectoriza el mismo texto que se
        guarda; `textos_a_vectorizar` permite indexar algo más rico (p. ej. título + texto)."""
        if not items:
            return 0
        vectores = self.embedder.vectorizar(textos_a_vectorizar or [texto for _, texto, _ in items])
        self.s.add_all(
            Vector_(coleccion=coleccion, ref=ref, texto=texto, metadatos=meta, embedding=v)
            for (ref, texto, meta), v in zip(items, vectores)
        )
        self.s.commit()
        return len(items)

    def vaciar(self, coleccion: str) -> None:
        self.s.execute(delete(Vector_).where(Vector_.coleccion == coleccion))
        self.s.commit()

    def borrar_ref(self, coleccion: str, ref: str) -> None:
        self.s.execute(delete(Vector_).where(Vector_.coleccion == coleccion, Vector_.ref == ref))
        self.s.commit()

    def buscar(self, coleccion: str, consulta: str, k: int = 3) -> list[Resultado]:
        q = self.embedder.vectorizar([consulta])[0]
        if self.es_postgres:
            distancia = distancia_coseno(q)
            filas = self.s.execute(
                select(Vector_, distancia).where(Vector_.coleccion == coleccion).order_by(distancia).limit(k)
            ).all()
            return [Resultado(v.ref, v.texto, v.metadatos, 1 - float(d)) for v, d in filas]

        filas = self.s.scalars(select(Vector_).where(Vector_.coleccion == coleccion)).all()
        puntuados = sorted(((coseno(q, v.embedding), v) for v in filas), key=lambda x: -x[0])[:k]
        return [Resultado(v.ref, v.texto, v.metadatos, p) for p, v in puntuados]
