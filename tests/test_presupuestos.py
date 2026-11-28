"""Presupuestos por categoría: comandos, seguimiento al registrar y alertas."""

from datetime import datetime, timezone

import pytest

from app import db, presupuestos
from app.agent import Intencion, clasificar_intencion
from tests.test_webhook import cliente, post  # noqa: F401

AHORA = datetime(2026, 11, 20, 15, tzinfo=timezone.utc)


def _texto(mensaje_id: str, texto: str) -> dict:
    return {"entry": [{"changes": [{"value": {"messages": [
        {"id": mensaje_id, "from": "573001112233", "type": "text", "text": {"body": texto}}
    ]}}]}]}


@pytest.mark.parametrize("mensaje", ["presupuesto comida 400 mil", "presupuestos", "quitar presupuesto comida",
                                     "ponme un tope de 300 mil en transporte", "tope comida 200k"])
def test_intencion_presupuesto(mensaje):
    assert clasificar_intencion(mensaje, llm=None)[0] is Intencion.presupuesto


def test_crear_listar_y_quitar(session_factory):
    with session_factory() as s:
        u = db.obtener_o_crear_usuario(s, "57300")
        assert "Aún no tienes" in presupuestos.responder(s, u.id, "presupuestos", AHORA)
        assert "$400.000" in presupuestos.responder(s, u.id, "presupuesto comida 400 mil", AHORA)
        assert "$500.000" in presupuestos.responder(s, u.id, "presupuesto de comida 500 mil", AHORA)  # actualiza
        assert len(presupuestos.listar(s, u.id)) == 1
        assert "comida: $0 de $500.000" in presupuestos.responder(s, u.id, "presupuestos", AHORA)
        assert "Quité" in presupuestos.responder(s, u.id, "quitar presupuesto comida", AHORA)
        assert presupuestos.listar(s, u.id) == []


def test_sin_categoria_pide_aclarar(session_factory):
    with session_factory() as s:
        u = db.obtener_o_crear_usuario(s, "57300")
        assert "¿Para qué categoría?" in presupuestos.responder(s, u.id, "presupuesto 400 mil", AHORA)


def test_registro_muestra_avance_y_avisa(cliente):  # noqa: F811
    post(cliente, _texto("w1", "presupuesto comida 100 mil"))
    post(cliente, _texto("w2", "almuerzo 50 mil"))
    assert "📊 · comida: $50.000 de $100.000 (50%)" in cliente.enviados[-1][1]
    post(cliente, _texto("w3", "mercado 40 mil"))
    assert "⚠️ Cerca del tope" in cliente.enviados[-1][1]
    post(cliente, _texto("w4", "restaurante 20 mil"))
    assert "🚨 Te pasaste" in cliente.enviados[-1][1]


def test_alertas_de_presupuesto(session_factory):
    with session_factory() as s:
        u = db.obtener_o_crear_usuario(s, "57300")
        presupuestos.responder(s, u.id, "presupuesto transporte 100 mil", AHORA)
        assert presupuestos.alertas(s, u.id, AHORA) == []
        s.add(db.Movimiento(usuario_id=u.id, mensaje_id="m1", tipo="gasto", monto=90_000,
                            categoria="transporte", descripcion="taxi", fuente="reglas", fecha=AHORA))
        s.commit()
        assert "90% del presupuesto" in presupuestos.alertas(s, u.id, AHORA)[0]
