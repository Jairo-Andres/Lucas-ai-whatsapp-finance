"""Agente conversacional con LangGraph.

    START ─► clasificar ─┬─► registrar ─┐
                         ├─► consultar ─┤
                         ├─► buscar ────┤   (búsqueda semántica en tus movimientos)
                         ├─► preguntar ─┤   (RAG sobre la base de conocimiento)
                         ├─► resumen ───┼─► END
                         ├─► deshacer ──┤
                         ├─► ayuda ─────┤
                         └─► no_entendi ┘

`clasificar` usa reglas y, solo si no deciden, el LLM (con salida validada).
Las dependencias (sesión de BD, LLM, embeddings) llegan por `config["configurable"]`,
así el grafo se compila una sola vez.
"""

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import db, panel, presupuestos, rag
from app.amounts import extraer_monto
from app.bot import AYUDA, pesos, texto_resumen
from app.config import settings
from app.embeddings import Embedder, HashEmbedder
from app.extraction import LLM, Categoria, Tipo, _sin_tildes, extraer
from app.vectores import AlmacenVectorial

log = logging.getLogger(__name__)

COLOMBIA = timezone(timedelta(hours=-5))  # sin horario de verano


class Intencion(str, Enum):
    registrar = "registrar"
    consultar = "consultar"
    buscar = "buscar"
    preguntar = "preguntar"
    resumen = "resumen"
    deshacer = "deshacer"
    panel = "panel"
    presupuesto = "presupuesto"
    ayuda = "ayuda"
    no_entendi = "no_entendi"


class Estado(TypedDict, total=False):
    texto: str
    telefono: str
    mensaje_id: str
    intencion: Intencion
    fuente_intencion: str
    respuesta: str | None


# ── Clasificación de intención ──────────────────────────────────────────────

_AYUDA = {"ayuda", "hola", "help", "/start", "menu", "buenas", "buenos dias"}
_RESUMEN = {"resumen", "saldo", "balance", "resumen del mes"}
_PANEL = {"panel", "dashboard", "graficas", "grafica", "mi panel", "ver panel"}
_DESHACER = re.compile(r"\b(deshacer|borra(r)? (el )?ultimo|elimina(r)? (el )?ultimo|me equivoque)\b")
_PREGUNTA = re.compile(r"(\?|^(cuanto|cuantos|en que|que tanto|dime cuanto)\b)")
_SOBRE_MIS_DATOS = re.compile(r"\b(cuanto|cuantos|cuanta|gaste|gastado|gane|ganado|llevo|se me fue|plata)\b")
_PREGUNTA_GENERAL = re.compile(r"^(como|que|por que|para que|puedo|debo|cual|cuales|sirve|explicame|dime)\b")
_BUSCAR = re.compile(r"^(busca|buscar|buscame|encuentra|encuentrame)\b\s*")

PROMPT_INTENCION = f"""Clasifica el mensaje de un usuario de un bot de finanzas personales.
Devuelve SOLO JSON: {{"intencion": "<una de {[i.value for i in Intencion]}>"}}
- registrar: reporta un gasto o ingreso con monto
- consultar: pregunta cuánto gastó o ganó (en un periodo o categoría)
- buscar: quiere encontrar un movimiento puntual que registró antes
- preguntar: pregunta general sobre el bot o sobre finanzas personales
- resumen: pide el resumen o balance general
- presupuesto: quiere crear, ver o quitar un presupuesto o tope de gasto por categoría
- panel: pide ver sus gráficas, dashboard o panel
- deshacer: quiere borrar o corregir el último registro
- ayuda: saluda o pide instrucciones
- no_entendi: cualquier otra cosa"""


class _RespuestaIntencion(BaseModel):
    intencion: Intencion


def clasificar_con_reglas(texto: str) -> Intencion | None:
    t = _sin_tildes(texto).strip().lstrip("¿¡").rstrip("!.")
    if t in _AYUDA:
        return Intencion.ayuda
    if t in _RESUMEN:
        return Intencion.resumen
    if t in _PANEL:
        return Intencion.panel
    if presupuestos.es_comando(t):
        return Intencion.presupuesto
    if _DESHACER.search(t):
        return Intencion.deshacer
    if _BUSCAR.search(t):
        return Intencion.buscar
    if _PREGUNTA.search(t) and _SOBRE_MIS_DATOS.search(t):
        return Intencion.consultar
    if "?" in t or _PREGUNTA_GENERAL.search(t):
        return Intencion.preguntar
    if extraer_monto(t) is not None:
        return Intencion.registrar
    return None


def clasificar_intencion(texto: str, llm: LLM | None) -> tuple[Intencion, str]:
    por_reglas = clasificar_con_reglas(texto)
    if por_reglas is not None:
        return por_reglas, "reglas"
    if llm is not None:
        try:
            r = _RespuestaIntencion.model_validate(json.loads(llm.completar_json(PROMPT_INTENCION, texto)))
            # Sin monto en el texto no se puede registrar, diga lo que diga el LLM.
            if r.intencion is not Intencion.registrar:
                return r.intencion, "llm"
        except Exception as exc:  # noqa: BLE001
            log.warning("Clasificación por LLM descartada: %s", type(exc).__name__)
    return Intencion.no_entendi, "reglas"


# ── Consultas: periodo y categoría ──────────────────────────────────────────

def periodo_desde(texto: str, ahora: datetime | None = None) -> tuple[datetime, str]:
    ahora = (ahora or datetime.now(COLOMBIA)).astimezone(COLOMBIA)
    hoy = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    t = _sin_tildes(texto)
    if "hoy" in t:
        return hoy, "hoy"
    if "ayer" in t:
        return hoy - timedelta(days=1), "desde ayer"
    if "semana" in t:
        return hoy - timedelta(days=hoy.weekday()), "esta semana"
    if "ano" in t.split() or "este ano" in t:
        return hoy.replace(month=1, day=1), "este año"
    return hoy.replace(day=1), "este mes"


def categoria_de_pregunta(texto: str) -> Categoria | None:
    from app.extraction import clasificar

    t = _sin_tildes(texto)
    for c in Categoria:
        if c.value in t:
            return c
    c = clasificar(texto)
    return None if c is Categoria.otros else c


# ── Nodos ───────────────────────────────────────────────────────────────────

def _deps(config: RunnableConfig) -> tuple[Session, LLM | None]:
    cfg = config["configurable"]
    return cfg["session"], cfg.get("llm")


def _almacen(config: RunnableConfig) -> AlmacenVectorial:
    cfg = config["configurable"]
    return AlmacenVectorial(cfg["session"], cfg.get("embedder") or HashEmbedder())


def _coleccion_movimientos(usuario: db.Usuario) -> str:
    return f"mov:{usuario.id}"


def nodo_clasificar(estado: Estado, config: RunnableConfig) -> Estado:
    _, llm = _deps(config)
    intencion, fuente = clasificar_intencion(estado["texto"], llm)
    return {"intencion": intencion, "fuente_intencion": fuente}


def nodo_registrar(estado: Estado, config: RunnableConfig) -> Estado:
    s, llm = _deps(config)
    usuario = db.obtener_o_crear_usuario(s, estado["telefono"])
    if db.ya_procesado(s, estado["mensaje_id"]):
        return {"respuesta": None}
    t = extraer(estado["texto"], llm)
    if t is None:
        s.commit()
        return {"respuesta": "No encontré un monto en tu mensaje 🤔 Prueba con algo como _taxi 15 mil_."}
    mov = db.guardar_movimiento(s, usuario, estado["mensaje_id"], t)
    if mov is None:
        return {"respuesta": None}
    try:  # indexar para la búsqueda semántica; si falla, el registro ya quedó guardado
        _almacen(config).agregar(_coleccion_movimientos(usuario), [(
            str(mov.id), t.descripcion,
            {"monto": t.monto, "tipo": t.tipo.value, "fecha": mov.fecha.isoformat()},
        )])
    except Exception:
        log.exception("No se pudo indexar el movimiento %s", mov.id)
        s.rollback()
    icono = "💸" if t.tipo is Tipo.gasto else "💰"
    respuesta = (f"{icono} {t.tipo.value.capitalize()} registrado: {pesos(t.monto)} · "
                 f"{t.categoria.value} · {t.descripcion}\n_(escribe *deshacer* si me equivoqué)_")
    if t.tipo is Tipo.gasto and (seguimiento := presupuestos.estado(s, usuario.id, t.categoria.value)):
        respuesta += "\n" + seguimiento
    return {"respuesta": respuesta}


def nodo_consultar(estado: Estado, config: RunnableConfig) -> Estado:
    s, _ = _deps(config)
    usuario = db.obtener_o_crear_usuario(s, estado["telefono"])
    texto = _sin_tildes(estado["texto"])
    desde, etiqueta = periodo_desde(texto)
    tipo = "ingreso" if re.search(r"\b(gane|ingres|recibi|me pagaron)", texto) else "gasto"
    categoria = categoria_de_pregunta(texto) if tipo == "gasto" else None
    total, n = db.total_en_periodo(s, usuario, desde.astimezone(timezone.utc), tipo, categoria.value if categoria else None)
    s.commit()
    verbo = "Ganaste" if tipo == "ingreso" else "Gastaste"
    en = f" en {categoria.value}" if categoria else ""
    return {"respuesta": f"🔎 {verbo} {pesos(total)}{en} {etiqueta} ({n} movimiento{'s' if n != 1 else ''})."}


def nodo_resumen(estado: Estado, config: RunnableConfig) -> Estado:
    s, _ = _deps(config)
    usuario = db.obtener_o_crear_usuario(s, estado["telefono"])
    r = db.resumen_mes(s, usuario)
    s.commit()
    return {"respuesta": texto_resumen(r)}


def nodo_deshacer(estado: Estado, config: RunnableConfig) -> Estado:
    s, _ = _deps(config)
    usuario = db.obtener_o_crear_usuario(s, estado["telefono"])
    borrado = db.borrar_ultimo(s, usuario)
    s.commit()
    if borrado is None:
        return {"respuesta": "No tienes movimientos para borrar."}
    _almacen(config).borrar_ref(_coleccion_movimientos(usuario), str(borrado.id))
    return {"respuesta": f"🗑️ Borré: {borrado.tipo} de {pesos(borrado.monto)} · {borrado.descripcion}"}


UMBRAL_BUSQUEDA = {"fastembed": 0.3, "gemini": 0.5, "hash": 0.1}


def nodo_buscar(estado: Estado, config: RunnableConfig) -> Estado:
    s, _ = _deps(config)
    usuario = db.obtener_o_crear_usuario(s, estado["telefono"])
    consulta = _BUSCAR.sub("", _sin_tildes(estado["texto"]).strip()) or estado["texto"]
    almacen = _almacen(config)
    umbral = UMBRAL_BUSQUEDA.get(almacen.embedder.nombre, 0.3)
    resultados = [r for r in almacen.buscar(_coleccion_movimientos(usuario), consulta, k=3) if r.puntaje >= umbral]
    s.commit()
    if not resultados:
        return {"respuesta": "No encontré movimientos parecidos 🔍"}
    lineas = ["🔍 *Movimientos parecidos*"]
    for r in resultados:
        fecha = datetime.fromisoformat(r.metadatos["fecha"])
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        lineas.append(f"• {fecha.astimezone(COLOMBIA):%d/%m} · {pesos(r.metadatos['monto'])} · {r.texto}")
    return {"respuesta": "\n".join(lineas)}


def nodo_preguntar(estado: Estado, config: RunnableConfig) -> Estado:
    _, llm = _deps(config)
    return {"respuesta": rag.responder_pregunta(estado["texto"], _almacen(config), llm)}


def nodo_presupuesto(estado: Estado, config: RunnableConfig) -> Estado:
    s, _ = _deps(config)
    usuario = db.obtener_o_crear_usuario(s, estado["telefono"])
    return {"respuesta": presupuestos.responder(s, usuario.id, estado["texto"])}


def nodo_panel(estado: Estado, config: RunnableConfig) -> Estado:
    s, _ = _deps(config)
    usuario = db.obtener_o_crear_usuario(s, estado["telefono"])
    s.commit()
    if not settings.panel_secret:
        return {"respuesta": "El panel no está disponible en este momento."}
    url = panel.enlace(usuario.id)
    return {"respuesta": f"📈 Tu panel (válido {panel.VIGENCIA_HORAS} h):\n{url}"}


def nodo_ayuda(estado: Estado, config: RunnableConfig) -> Estado:
    return {"respuesta": AYUDA}


def nodo_no_entendi(estado: Estado, config: RunnableConfig) -> Estado:
    return {"respuesta": "No te entendí 🤔 Escribe *ayuda* para ver ejemplos."}


def construir_grafo():
    g = StateGraph(Estado)
    nodos = {
        Intencion.registrar: nodo_registrar,
        Intencion.consultar: nodo_consultar,
        Intencion.buscar: nodo_buscar,
        Intencion.preguntar: nodo_preguntar,
        Intencion.resumen: nodo_resumen,
        Intencion.deshacer: nodo_deshacer,
        Intencion.panel: nodo_panel,
        Intencion.presupuesto: nodo_presupuesto,
        Intencion.ayuda: nodo_ayuda,
        Intencion.no_entendi: nodo_no_entendi,
    }
    g.add_node("clasificar", nodo_clasificar)
    for intencion, funcion in nodos.items():
        g.add_node(intencion.value, funcion)
        g.add_edge(intencion.value, END)
    g.add_edge(START, "clasificar")
    g.add_conditional_edges("clasificar", lambda e: e["intencion"].value, {i.value: i.value for i in nodos})
    return g.compile()


GRAFO = construir_grafo()


def responder(
    s: Session, telefono: str, mensaje_id: str, texto: str, llm: LLM | None, embedder: Embedder | None = None
) -> str | None:
    """Respuesta para el usuario, o None si el mensaje es un reintento ya atendido."""
    if not db.marcar_procesado(s, mensaje_id):
        return None
    db.registrar_contacto(s, telefono)
    final = GRAFO.invoke(
        {"texto": texto, "telefono": telefono, "mensaje_id": mensaje_id},
        config={"configurable": {"session": s, "llm": llm, "embedder": embedder}},
    )
    return final.get("respuesta")
