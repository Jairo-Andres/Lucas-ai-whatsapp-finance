import asyncio
import json

import pytest

from app.embeddings import HashEmbedder
from app.mcp_server import crear_servidor


@pytest.fixture
def servidor(session_factory):
    return crear_servidor(session_factory, telefono="573009998877", embedder=HashEmbedder(), llm=None)


def llamar(servidor, nombre, **args):
    r = asyncio.run(servidor.call_tool(nombre, args))
    assert not r.is_error, r
    return r.structured_content.get("result", r.structured_content) if r.structured_content else json.loads(r.content[0].text)


def test_expone_herramientas_con_anotaciones(servidor):
    herramientas = {t.name: t for t in asyncio.run(servidor.list_tools())}
    assert set(herramientas) == {"registrar_movimiento", "gastos_por_categoria", "resumen_mes",
                                 "buscar_movimientos", "buscar_conocimiento", "deshacer_ultimo"}
    assert herramientas["resumen_mes"].annotations.read_only_hint is True
    assert herramientas["deshacer_ultimo"].annotations.destructive_hint is True
    assert "periodo" in herramientas["gastos_por_categoria"].input_schema["properties"]


def test_flujo_completo(servidor):
    assert llamar(servidor, "registrar_movimiento", texto="almuerzo 20 mil")["monto"] == 20_000
    llamar(servidor, "registrar_movimiento", texto="taxi 15 mil")
    llamar(servidor, "registrar_movimiento", texto="salario 2.000.000")

    gastos = llamar(servidor, "gastos_por_categoria", periodo="este mes")
    assert gastos == {"periodo": "este mes", "total": 35_000, "por_categoria": {"comida": 20_000, "transporte": 15_000}}
    assert llamar(servidor, "resumen_mes")["balance"] == 1_965_000

    encontrados = llamar(servidor, "buscar_movimientos", consulta="almuerzo")
    assert encontrados[0]["descripcion"] == "almuerzo 20 mil"

    assert llamar(servidor, "deshacer_ultimo")["monto"] == 2_000_000
    assert llamar(servidor, "resumen_mes")["ingresos"] == 0


def test_texto_sin_monto_no_registra(servidor):
    assert llamar(servidor, "registrar_movimiento", texto="hola")["registrado"] is False


def test_buscar_conocimiento_devuelve_fuente(servidor):
    fragmentos = llamar(servidor, "buscar_conocimiento", pregunta="¿qué son los gastos hormiga?")
    assert fragmentos and fragmentos[0]["fuente"] and fragmentos[0]["url"].startswith("https://")


def test_periodo_invalido_es_rechazado(servidor):
    from mcp.server.mcpserver.exceptions import ToolError

    with pytest.raises(ToolError):
        asyncio.run(servidor.call_tool("gastos_por_categoria", {"periodo": "siglo"}))


def test_requiere_telefono(session_factory, monkeypatch):
    monkeypatch.delenv("MCP_TELEFONO", raising=False)
    with pytest.raises(SystemExit):
        crear_servidor(session_factory, embedder=HashEmbedder())
