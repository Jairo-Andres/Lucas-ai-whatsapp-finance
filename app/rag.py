"""RAG: ingesta de la base de conocimiento y respuestas con fuentes citadas."""

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from app.extraction import LLM
from app.vectores import AlmacenVectorial, Resultado

log = logging.getLogger(__name__)

CARPETA_CONOCIMIENTO = Path(__file__).resolve().parent.parent / "conocimiento"
COLECCION_DOCS = "docs"
# Similitud mínima para considerar que un fragmento responde la pregunta. Medido con
# `python -m evals.run`: con fastembed, las preguntas del dominio puntúan >= 0,35, pero varias ajenas
# cercanas a finanzas llegan a 0,61 (rechaza 13/20). Los embeddings "hash" son solo para tests.
# Gemini (preguntas_rag.jsonl, 20 ajenas): dentro de dominio mín. 0.626; rechaza 16/20 ajenas.
# Las 4 que pasan (0.618–0.638) son de finanzas sin respuesta en la base; ver README.
UMBRAL = {"fastembed": 0.30, "gemini": 0.61, "hash": 0.30}


@dataclass(frozen=True)
class Fragmento:
    id: str
    titulo: str
    texto: str
    fuente: str
    url: str


def leer_documento(ruta: Path) -> list[Fragmento]:
    """Divide un .md con encabezado (fuente, url) en un fragmento por sección '##'."""
    contenido = ruta.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    m = re.match(r"^---\n(.*?)\n---\n", contenido, re.DOTALL)
    if m:
        for linea in m.group(1).splitlines():
            clave, _, valor = linea.partition(":")
            meta[clave.strip()] = valor.strip()
        contenido = contenido[m.end():]

    fragmentos = []
    for i, bloque in enumerate(re.split(r"^## ", contenido, flags=re.MULTILINE)[1:]):
        titulo, _, cuerpo = bloque.partition("\n")
        cuerpo = " ".join(cuerpo.split())
        if cuerpo:
            fragmentos.append(Fragmento(
                id=f"{ruta.stem}#{i}", titulo=titulo.strip(), texto=cuerpo,
                fuente=meta.get("fuente", ruta.stem), url=meta.get("url", ""),
            ))
    return fragmentos


def leer_carpeta(carpeta: Path = CARPETA_CONOCIMIENTO) -> list[Fragmento]:
    return [f for ruta in sorted(carpeta.glob("*.md")) if ruta.name != "README.md" for f in leer_documento(ruta)]


def ingestar(almacen: AlmacenVectorial, carpeta: Path = CARPETA_CONOCIMIENTO) -> int:
    """Reemplaza la colección de documentos por el contenido actual de la carpeta."""
    fragmentos = leer_carpeta(carpeta)
    almacen.vaciar(COLECCION_DOCS)
    # Se indexa título + texto: el título aporta mucho contexto a fragmentos cortos.
    return almacen.agregar(
        COLECCION_DOCS,
        [(f.id, f.texto, {"titulo": f.titulo, "fuente": f.fuente, "url": f.url}) for f in fragmentos],
        textos_a_vectorizar=[f"{f.titulo}. {f.texto}" for f in fragmentos],
    )


PROMPT_RESPUESTA = """Eres el asistente de un bot de finanzas personales por WhatsApp.
Responde la pregunta usando SOLO los fragmentos numerados. Si no alcanzan para responder,
dilo. Máximo 3 frases, en español, tono cercano. No des asesoría de inversión personalizada.
Devuelve SOLO JSON: {"respuesta": "<texto>", "citas": [<números de los fragmentos usados>]}"""


class _RespuestaLLM(BaseModel):
    respuesta: str = Field(min_length=1, max_length=1200)
    citas: list[int] = Field(min_length=1)


def _fuentes(resultados: list[Resultado]) -> str:
    vistas: dict[str, str] = {}
    for r in resultados:
        vistas.setdefault(r.metadatos.get("fuente", ""), r.metadatos.get("url", ""))
    return "\n".join(f"📚 {f}" + (f": {u}" if u else "") for f, u in vistas.items())


def responder_pregunta(pregunta: str, almacen: AlmacenVectorial, llm: LLM | None, k: int = 3) -> str:
    umbral = UMBRAL.get(almacen.embedder.nombre, 0.3)
    resultados = [r for r in almacen.buscar(COLECCION_DOCS, pregunta, k) if r.puntaje >= umbral]
    if not resultados:
        return "No tengo información sobre eso en mi base de conocimiento 🤔 Escribe *ayuda* para ver lo que puedo hacer."

    if llm is not None:
        contexto = "\n\n".join(f"[{i}] {r.texto}" for i, r in enumerate(resultados, 1))
        try:
            datos = json.loads(llm.completar_json(PROMPT_RESPUESTA, f"Fragmentos:\n{contexto}\n\nPregunta: {pregunta}"))
            r = _RespuestaLLM.model_validate(datos)
            citados = [resultados[i - 1] for i in dict.fromkeys(r.citas) if 1 <= i <= len(resultados)]
            if citados:  # una respuesta sin citas válidas no se acepta
                return f"{r.respuesta}\n\n{_fuentes(citados)}"
        except Exception as exc:  # noqa: BLE001
            log.warning("Respuesta del LLM descartada (%s); se usa la extractiva", type(exc).__name__)

    # Sin LLM (o si falló): se devuelve el fragmento más relevante tal cual.
    mejor = resultados[0]
    return f"*{mejor.metadatos.get('titulo', '')}*\n{mejor.texto}\n\n{_fuentes([mejor])}"
