"""Demo web: sesiones aisladas en memoria, sin tocar la base real."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app import db, demo
from app.main import app


@pytest.fixture
def d():
    return demo.Demo()


def test_sesion_trae_datos_de_ejemplo_y_responde(d):
    sid = d.nueva_sesion()
    assert "Gasto registrado: $18.000" in d.responder(sid, "almuerzo 18 mil", llm=None)
    assert "comida" in d.responder(sid, "¿cuánto gasté en comida este mes?", llm=None)
    datos = d.datos_panel(sid)
    assert datos["total_movimientos"] > 20  # semilla + el almuerzo


def test_sesiones_aisladas(d):
    a, b = d.nueva_sesion(), d.nueva_sesion()
    d.responder(a, "presupuesto comida 400 mil", llm=None)
    assert "Aún no tienes presupuestos" in d.responder(b, "presupuestos", llm=None)


def test_panel_apunta_a_la_sesion_de_demo(d, monkeypatch):
    from app import agent, config, panel

    falsa = replace(config.settings, panel_secret="x")
    monkeypatch.setattr(agent, "settings", falsa)
    monkeypatch.setattr(panel, "settings", falsa)
    sid = d.nueva_sesion()
    assert d.responder(sid, "panel", llm=None) == f"📈 Tu panel de la demo:\n/panel?demo={sid}"


def test_limites_y_caducidad():
    reloj = [0.0]
    d = demo.Demo(reloj=lambda: reloj[0])
    sid = d.nueva_sesion()
    with pytest.raises(demo.ErrorDemo):
        d.responder(sid, "x" * (demo.MAX_CARACTERES + 1), llm=None)
    reloj[0] += demo.CADUCIDAD_S + 1
    with pytest.raises(KeyError):
        d.responder(sid, "hola", llm=None)
    with pytest.raises(KeyError):
        d.responder("no-es-un-id", "hola", llm=None)


def test_no_escribe_en_la_base_real(session_factory):
    with TestClient(app) as c:
        app.state.session_factory = session_factory
        sid = c.post("/api/demo/sesion").json()["sesion"]
        r = c.post("/api/demo/mensaje", json={"sesion": sid, "texto": "taxi 15 mil"})
        assert "Gasto registrado" in r.json()["respuesta"]
        assert c.post("/api/demo/mensaje", json={"sesion": "f" * 32, "texto": "hola"}).status_code == 404
        assert c.get("/api/demo/panel", params={"sesion": sid}).status_code == 200
        assert c.get("/demo").status_code == 200
    with session_factory() as s:
        assert s.query(db.Movimiento).count() == 0
