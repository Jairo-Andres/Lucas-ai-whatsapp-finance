"""Indexa la carpeta `conocimiento/` en el almacén vectorial.

Uso: python -m app.ingesta
"""

from app import db
from app.embeddings import crear_embedder
from app.rag import ingestar
from app.vectores import AlmacenVectorial


def main() -> None:
    db.iniciar_bd()
    with db.SessionLocal() as s:
        n = ingestar(AlmacenVectorial(s, crear_embedder()))
    print(f"{n} fragmentos indexados")


if __name__ == "__main__":
    main()
