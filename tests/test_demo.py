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


def test_nota_de_voz_y_recibo(d):
    sid = d.nueva_sesion()
    textos = {"audio": "gasté 35 mil en el almuerzo", "image": "Recibo Minimercado comida 55.900"}
    convertir = lambda tipo, contenido, mime: textos[tipo]  # noqa: E731
    r = d.responder_media(sid, "audio", b"x" * 5000, "audio/webm;codecs=opus", None, convertir)
    assert r.startswith("🎙️ Escuché: «gasté 35 mil en el almuerzo»") and "$35.000" in r
    r = d.responder_media(sid, "image", b"x" * 5000, "image/jpeg", None, convertir)
    assert r.startswith("🧾 Leí:") and "$55.900" in r


def test_media_validada_y_limitada(d):
    sid = d.nueva_sesion()
    ok = lambda *a: "taxi 10 mil"  # noqa: E731
    with pytest.raises(demo.ErrorDemo, match="Formato"):
        d.responder_media(sid, "image", b"x", "application/pdf", None, ok)
    with pytest.raises(demo.ErrorDemo, match="grande"):
        d.responder_media(sid, "audio", b"x" * (demo.MAX_MEDIA_BYTES["audio"] + 1), "audio/webm", None, ok)
    for _ in range(demo.MAX_MEDIA_SESION):
        d.responder_media(sid, "audio", b"x", "audio/webm", None, ok)
    with pytest.raises(demo.ErrorDemo, match="por sesión"):
        d.responder_media(sid, "audio", b"x", "audio/webm", None, ok)


def test_fallo_de_conversion_da_mensaje_claro(d):
    def falla(*a):
        raise RuntimeError("sin cuota")
    sid = d.nueva_sesion()
    with pytest.raises(demo.ErrorDemo, match="más nítida"):
        d.responder_media(sid, "image", b"x", "image/png", None, falla)


def test_endpoint_media_y_recibo_de_ejemplo(session_factory):
    with TestClient(app) as c:
        app.state.convertir_demo = lambda tipo, contenido, mime: "uber 12 mil"
        sid = c.post("/api/demo/sesion").json()["sesion"]
        r = c.post("/api/demo/media", params={"sesion": sid, "tipo": "audio"}, content=b"x" * 3000,
                   headers={"Content-Type": "audio/webm"})
        assert "$12.000" in r.json()["respuesta"]
        assert c.get("/demo/recibo-ejemplo.jpg").headers["content-type"] == "image/jpeg"
        del app.state.convertir_demo


def test_vista_previa_al_compartir():
    c = TestClient(app)
    assert "/demo/compartir.jpg" in c.get("/demo").text
    r = c.get("/demo/compartir.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"


def test_deshacer_no_borra_datos_de_ejemplo(d):
    sid = d.nueva_sesion()
    assert "datos de ejemplo" in d.responder(sid, "deshacer", llm=None)
    d.responder(sid, "taxi 9 mil", llm=None)
    assert "taxi" in d.responder(sid, "deshacer", llm=None)
    assert "datos de ejemplo" in d.responder(sid, "deshacer", llm=None)
