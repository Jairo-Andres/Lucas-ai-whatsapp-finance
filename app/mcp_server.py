"""Servidor MCP: expone tus finanzas a Claude Desktop o a cualquier cliente MCP.

Corre en local por stdio y actúa sobre UN usuario, identificado por MCP_TELEFONO
(el mismo número con el que escribes al bot, en formato internacional sin '+').
No se expone por HTTP: no tiene autenticación propia.

Uso: MCP_TELEFONO=573001112233 python -m app.mcp_server
"""

import os
import uuid
from datetime import timezone
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from app import db, rag
from app.agent import COLOMBIA, periodo_desde
from app.embeddings import Embedder, crear_embedder
from app.extraction import LLM, extraer
from app.llm import crear_llm
from app.vectores import AlmacenVectorial

Periodo = Literal["hoy", "ayer", "esta semana", "este mes", "este año"]

SOLO_LECTURA = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def crear_servidor(session_factory=None, telefono: str | None = None,
                   embedder: Embedder | None = None, llm: LLM | None = None) -> MCPServer:
    """Las dependencias son inyectables para poder probar el servidor sin red ni Postgres."""
    session_factory = session_factory or db.SessionLocal
    telefono = telefono or os.environ.get("MCP_TELEFONO", "")
    if not telefono:
        raise SystemExit("Define MCP_TELEFONO con tu número (ej. 573001112233)")
    embedder = embedder or crear_embedder()

    servidor = MCPServer(
        name="lucas-ai-whatsapp-finance",
        version="0.4.0",
        instructions=(
            "Herramientas sobre las finanzas personales del usuario (pesos colombianos). "
            "Los montos son enteros en COP. Para preguntas conceptuales usa buscar_conocimiento "
            "y cita la fuente que devuelve. No des asesoría de inversión personalizada."
        ),
    )

    def _usuario(s):
        return db.obtener_o_crear_usuario(s, telefono)

    @servidor.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
    def registrar_movimiento(texto: str) -> dict:
        """Registra un gasto o ingreso descrito en lenguaje natural, por ejemplo
        'almuerzo 18 mil' o 'me pagaron la quincena 1,2 millones'."""
        with session_factory() as s:
            usuario = _usuario(s)
            t = extraer(texto, llm)
            if t is None:
                s.commit()
                return {"registrado": False, "motivo": "No se encontró un monto en el texto"}
            mov = db.guardar_movimiento(s, usuario, f"mcp-{uuid.uuid4()}", t)
            AlmacenVectorial(s, embedder).agregar(f"mov:{usuario.id}", [(
                str(mov.id), t.descripcion, {"monto": t.monto, "tipo": t.tipo.value, "fecha": mov.fecha.isoformat()},
            )])
            return {"registrado": True, "id": mov.id, "tipo": t.tipo.value, "monto": t.monto,
                    "categoria": t.categoria.value, "descripcion": t.descripcion}

    @servidor.tool(annotations=SOLO_LECTURA)
    def gastos_por_categoria(periodo: Periodo = "este mes") -> dict:
        """Total gastado por categoría en el periodo indicado (hora de Colombia)."""
        desde, etiqueta = periodo_desde(periodo)
        with session_factory() as s:
            por_categoria = db.gastos_por_categoria(s, _usuario(s), desde.astimezone(timezone.utc))
            s.commit()
        return {"periodo": etiqueta, "total": sum(por_categoria.values()), "por_categoria": por_categoria}

    @servidor.tool(annotations=SOLO_LECTURA)
    def resumen_mes() -> dict:
        """Ingresos, gastos, balance y gasto por categoría del mes actual."""
        with session_factory() as s:
            r = db.resumen_mes(s, _usuario(s))
            s.commit()
        return {**r, "balance": r["ingresos"] - r["gastos"]}

    @servidor.tool(annotations=SOLO_LECTURA)
    def buscar_movimientos(consulta: str, limite: int = 5) -> list[dict]:
        """Búsqueda semántica en tus movimientos: 'lo del cine', 'droguería', 'salida del viernes'."""
        with session_factory() as s:
            usuario = _usuario(s)
            resultados = AlmacenVectorial(s, embedder).buscar(f"mov:{usuario.id}", consulta, k=max(1, min(limite, 20)))
            s.commit()
        return [{"descripcion": r.texto, **r.metadatos, "similitud": round(r.puntaje, 3)} for r in resultados]

    @servidor.tool(annotations=SOLO_LECTURA)
    def buscar_conocimiento(pregunta: str, limite: int = 3) -> list[dict]:
        """Fragmentos de la base de conocimiento (guía del bot y conceptos de finanzas
        personales) más relevantes para la pregunta, con su fuente para citarla."""
        umbral = rag.UMBRAL.get(embedder.nombre, 0.3)
        with session_factory() as s:
            almacen = AlmacenVectorial(s, embedder)
            if not almacen.buscar(rag.COLECCION_DOCS, "ayuda", k=1):
                rag.ingestar(almacen)
            resultados = almacen.buscar(rag.COLECCION_DOCS, pregunta, k=max(1, min(limite, 10)))
        return [{"titulo": r.metadatos.get("titulo"), "texto": r.texto, "fuente": r.metadatos.get("fuente"),
                 "url": r.metadatos.get("url"), "similitud": round(r.puntaje, 3)}
                for r in resultados if r.puntaje >= umbral]

    @servidor.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True,
                                               idempotent_hint=False, open_world_hint=False))
    def deshacer_ultimo() -> dict:
        """Borra el último movimiento registrado. Pide confirmación al usuario antes de usarla."""
        with session_factory() as s:
            usuario = _usuario(s)
            borrado = db.borrar_ultimo(s, usuario)
            if borrado is None:
                return {"borrado": False}
            AlmacenVectorial(s, embedder).borrar_ref(f"mov:{usuario.id}", str(borrado.id))
            return {"borrado": True, "tipo": borrado.tipo, "monto": borrado.monto, "descripcion": borrado.descripcion}

    @servidor.resource("conocimiento://indice", name="indice_conocimiento", mime_type="text/markdown")
    def indice_conocimiento() -> str:
        """Lista de secciones de la base de conocimiento con su fuente."""
        return "\n".join(f"- {f.titulo} ({f.fuente})" for f in rag.leer_carpeta())

    @servidor.prompt(name="analizar_mes", description="Análisis de los gastos del mes con sugerencias")
    def analizar_mes() -> str:
        return (
            "Usa resumen_mes y gastos_por_categoria('este mes') para analizar mis finanzas. "
            "Señala las 2 categorías con más gasto, compara gastos con ingresos y sugiere un ajuste "
            "concreto. Si mencionas conceptos (presupuesto, gastos hormiga, 50/30/20), "
            "apóyate en buscar_conocimiento y cita la fuente. Responde en español, breve."
        )

    return servidor


def main() -> None:
    db.iniciar_bd()
    crear_servidor(llm=crear_llm()).run("stdio")


if __name__ == "__main__":
    main()
