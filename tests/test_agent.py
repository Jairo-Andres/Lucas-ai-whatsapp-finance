import json
from datetime import datetime
from pathlib import Path

import pytest

from app import agent
from app.agent import COLOMBIA, Intencion, clasificar_intencion, periodo_desde

INTENCIONES = [json.loads(l) for l in (Path(__file__).parent / "data" / "intenciones.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


@pytest.mark.parametrize("caso", INTENCIONES, ids=lambda c: c["mensaje"])
def test_intencion_con_reglas(caso):
    intencion, _ = clasificar_intencion(caso["mensaje"], llm=None)
    assert intencion.value == caso["intencion"]


class LLMFalso:
    def __init__(self, respuesta):
        self.respuesta = respuesta
        self.llamadas = 0

    def completar_json(self, sistema, usuario):
        self.llamadas += 1
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


def test_llm_solo_se_usa_si_las_reglas_no_deciden():
    llm = LLMFalso('{"intencion": "resumen"}')
    assert clasificar_intencion("almuerzo 18 mil", llm) == (Intencion.registrar, "reglas")
    assert llm.llamadas == 0
    assert clasificar_intencion("muéstrame cómo voy", llm) == (Intencion.resumen, "llm")


@pytest.mark.parametrize("respuesta", ['{"intencion": "registrar"}', '{"intencion": "hackear"}', "nada", TimeoutError()])
def test_llm_invalido_o_registrar_sin_monto_cae_a_no_entendi(respuesta):
    assert clasificar_intencion("muéstrame cómo voy", LLMFalso(respuesta))[0] is Intencion.no_entendi


def test_periodos():
    ahora = datetime(2026, 11, 27, 15, 0, tzinfo=COLOMBIA)  # viernes
    assert periodo_desde("hoy", ahora)[0].day == 27
    assert periodo_desde("esta semana", ahora)[0].day == 23  # lunes
    assert periodo_desde("cuanto gaste", ahora)[0].day == 1
    assert periodo_desde("este año", ahora)[0].month == 1


def conversar(session_factory, *mensajes, telefono="573000000001"):
    respuestas = []
    with session_factory() as s:
        for i, m in enumerate(mensajes):
            respuestas.append(agent.responder(s, telefono, f"m{i}-{m}", m, llm=None))
    return respuestas


def test_flujo_registrar_consultar_deshacer(session_factory):
    r = conversar(
        session_factory,
        "almuerzo 20 mil", "taxi 15 mil", "cena 30 mil",
        "¿cuánto gasté en comida este mes?",
        "deshacer",
        "¿cuánto gasté en comida este mes?",
        "¿cuánto gasté hoy?",
    )
    assert "Gastaste $50.000 en comida este mes (2 movimientos)" in r[3]
    assert "Borré: gasto de $30.000" in r[4]
    assert "Gastaste $20.000 en comida este mes (1 movimiento)" in r[5]
    assert "Gastaste $35.000 hoy" in r[6]


def test_consulta_de_ingresos(session_factory):
    r = conversar(session_factory, "salario 2.000.000", "almuerzo 20 mil", "cuánto gané este mes")
    assert "Ganaste $2.000.000 este mes" in r[-1]


def test_deshacer_sin_movimientos(session_factory):
    assert "No tienes movimientos" in conversar(session_factory, "deshacer")[0]


def test_reintento_de_deshacer_no_borra_dos_veces(session_factory):
    with session_factory() as s:
        for i, m in enumerate(["taxi 10 mil", "taxi 20 mil"]):
            agent.responder(s, "57", f"r{i}", m, None)
        assert agent.responder(s, "57", "del", "deshacer", None) is not None
        assert agent.responder(s, "57", "del", "deshacer", None) is None
        assert "Gastaste $10.000" in agent.responder(s, "57", "q", "cuanto gaste", None)


def test_grafo_tiene_todos_los_nodos():
    nodos = set(agent.GRAFO.get_graph().nodes)
    assert {i.value for i in Intencion} | {"clasificar"} <= nodos
