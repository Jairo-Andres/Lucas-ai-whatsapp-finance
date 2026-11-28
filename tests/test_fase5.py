"""Fase 5: resumen semanal, alertas, tareas para n8n y panel con enlace firmado."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import agent, config, db, panel, reportes
from app.db import Movimiento, Usuario
from app.main import app

AHORA = datetime(2026, 11, 25, 15, 0, tzinfo=timezone.utc)  # miércoles
CLAVE = "clave-de-tareas"
SECRETO = "secreto-del-panel"


@pytest.fixture
def ajustes(monkeypatch):
    nuevos = replace(config.settings, tareas_api_key=CLAVE, panel_secret=SECRETO, public_url="https://bot.test")
    for modulo in (config, panel, agent):
        monkeypatch.setattr(modulo, "settings", nuevos)
    import app.main as main
    monkeypatch.setattr(main, "settings", nuevos)
    return nuevos


def _usuario(s, destino="CO.abc", ultimo=AHORA) -> Usuario:
    u = Usuario(telefono_hash=f"h-{destino}", destino=destino, ultimo_mensaje=ultimo)
    s.add(u)
    s.commit()
    return u


def _mov(s, u, monto, categoria="comida", dias_atras=0, tipo="gasto", n=[0]):
    n[0] += 1
    s.add(Movimiento(usuario_id=u.id, mensaje_id=f"m{n[0]}", tipo=tipo, monto=monto, descripcion="x",
                     categoria=categoria, fuente="reglas", fecha=AHORA - timedelta(days=dias_atras)))
    s.commit()


def test_inicio_semana_es_lunes_en_hora_colombia():
    lunes = reportes.inicio_semana(AHORA)
    assert lunes == datetime(2026, 11, 23, 5, 0, tzinfo=timezone.utc)  # 00:00 en Bogotá


def test_resumen_semanal_compara_con_la_semana_previa(session_factory):
    with session_factory() as s:
        u = _usuario(s)
        _mov(s, u, 100_000, dias_atras=7)   # semana pasada (miércoles anterior)
        _mov(s, u, 50_000, "transporte", dias_atras=6)
        _mov(s, u, 100_000, dias_atras=14)  # semana previa
        _mov(s, u, 999_000, dias_atras=0)   # semana en curso: no cuenta
        r = reportes.resumen_semanal(s, u.id, AHORA)
    assert r["gastos"] == 150_000 and r["gastos_semana_previa"] == 100_000
    assert r["variacion"] == pytest.approx(0.5)
    assert r["top"][0] == ("comida", 100_000)
    assert "🔺 50%" in reportes.texto_resumen_semanal(r)


def test_alerta_solo_si_supera_el_promedio_y_el_minimo(session_factory):
    with session_factory() as s:
        u = _usuario(s)
        for semana in range(1, 5):  # promedio histórico: 40 mil/semana en comida y transporte
            _mov(s, u, 40_000, "comida", dias_atras=7 * semana)
            _mov(s, u, 40_000, "transporte", dias_atras=7 * semana)
        _mov(s, u, 120_000, "comida")      # 3× el promedio → alerta
        _mov(s, u, 45_000, "transporte")   # por debajo del factor y del mínimo → nada
        lista = reportes.alertas(s, u.id, AHORA)
    assert [(a.categoria, a.gasto_semana, a.promedio) for a in lista] == [("comida", 120_000, 40_000)]


def test_sin_historial_no_hay_alertas(session_factory):
    with session_factory() as s:
        u = _usuario(s)
        _mov(s, u, 500_000)
        assert reportes.alertas(s, u.id, AHORA) == []


def test_contactables_respeta_la_ventana_de_24h(session_factory):
    with session_factory() as s:
        _usuario(s, "CO.reciente", AHORA - timedelta(hours=2))
        _usuario(s, "CO.viejo", AHORA - timedelta(days=3))
        s.add(Usuario(telefono_hash="sin-destino", ultimo_mensaje=AHORA))
        s.commit()
        dentro, fuera = reportes.contactables(s, AHORA)
    assert [u.destino for u in dentro] == ["CO.reciente"] and [u.destino for u in fuera] == ["CO.viejo"]


def test_registrar_contacto_cifra_numeros(session_factory):
    with session_factory() as s:
        guardado = db.registrar_contacto(s, "573001112233", AHORA).destino
        assert guardado.startswith("enc:") and "573001112233" not in guardado and len(guardado) <= 128
        assert db.leer_destino(guardado) == "573001112233"
        assert db.registrar_contacto(s, "CO.xyz", AHORA).destino == "CO.xyz"
        assert db.leer_destino("enc:corrupto") is None


# ── Panel ───────────────────────────────────────────────────────────────────

def test_token_valido_caducado_y_alterado():
    t = panel.crear_token(7, SECRETO, ahora=1_000)
    assert panel.leer_token(t, SECRETO, ahora=2_000) == 7
    assert panel.leer_token(t, SECRETO, ahora=1_000 + 25 * 3600) is None
    assert panel.leer_token(t, "otro-secreto", ahora=2_000) is None
    assert panel.leer_token("basura", SECRETO) is None


def test_datos_del_panel(session_factory):
    with session_factory() as s:
        u = _usuario(s)
        _mov(s, u, 30_000, "comida")
        _mov(s, u, 2_000_000, "salario", tipo="ingreso")
        _mov(s, u, 80_000, "hogar", dias_atras=40)
        d = panel.datos(s, u.id, AHORA)
    assert d["mes_actual"] == "2026-11" and d["total_movimientos"] == 3
    assert d["categorias_mes"] == {"comida": 30_000}
    assert d["por_mes"][-1] == {"mes": "2026-11", "gasto": 30_000, "ingreso": 2_000_000}
    assert len(d["por_mes"]) == 2
    assert [m["descripcion"] for m in d["movimientos"]][-1] == "x" and len(d["movimientos"]) == 3


# ── Endpoints ───────────────────────────────────────────────────────────────

@pytest.fixture
def cliente(session_factory, ajustes):
    enviados = []
    with TestClient(app) as c:
        app.state.session_factory = session_factory
        app.state.llm = None
        app.state.enviar = lambda destino, texto: enviados.append((destino, texto))
        c.enviados = enviados
        yield c


def test_tareas_exigen_api_key(cliente):
    assert cliente.post("/tareas/resumen-semanal").status_code == 401
    assert cliente.post("/tareas/alertas", headers={"X-API-Key": "mala"}).status_code == 401


def test_tarea_resumen_envia_a_contactables(cliente, session_factory):
    ahora = datetime.now(timezone.utc)
    with session_factory() as s:
        activo = Usuario(telefono_hash="a", destino="CO.activo", ultimo_mensaje=ahora)
        inactivo = Usuario(telefono_hash="b", destino="CO.inactivo", ultimo_mensaje=ahora - timedelta(days=2))
        s.add_all([activo, inactivo])
        s.commit()
        s.add(Movimiento(usuario_id=activo.id, mensaje_id="w1", tipo="gasto", monto=20_000, descripcion="x",
                         categoria="comida", fuente="reglas", fecha=ahora - timedelta(days=7)))
        s.commit()
    r = cliente.post("/tareas/resumen-semanal", headers={"X-API-Key": CLAVE}).json()
    assert r == {"enviados": 1, "con_plantilla": 0, "sin_contenido": 0, "fuera_de_ventana": 1}
    assert cliente.enviados[0][0] == "CO.activo" and "Tu semana" in cliente.enviados[0][1]


def test_api_panel_con_y_sin_token(cliente, session_factory):
    with session_factory() as s:
        u = Usuario(telefono_hash="p")
        s.add(u)
        s.commit()
        uid = u.id
    assert cliente.get("/api/panel", params={"t": "falso"}).status_code == 401
    r = cliente.get("/api/panel", params={"t": panel.crear_token(uid, SECRETO)})
    assert r.status_code == 200 and r.json()["total_movimientos"] == 0
    assert "Mis finanzas" in cliente.get("/panel").text


def test_bot_entrega_enlace_del_panel(session_factory, ajustes):
    with session_factory() as s:
        respuesta = agent.responder(s, "CO.abc", "wamid.p1", "panel", None)
    assert "https://bot.test/panel?t=" in respuesta


def test_resumen_usa_plantilla_fuera_de_la_ventana(cliente, session_factory, ajustes, monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "settings", replace(ajustes, plantilla_resumen="resumen_semanal"))
    plantillas = []
    app.state.enviar_plantilla = lambda destino, nombre, params: plantillas.append((destino, nombre, params)) or True
    ahora = datetime.now(timezone.utc)
    with session_factory() as s:
        u = Usuario(telefono_hash="v", destino="CO.viejo", ultimo_mensaje=ahora - timedelta(days=3))
        s.add(u)
        s.commit()
        s.add(Movimiento(usuario_id=u.id, mensaje_id="w9", tipo="gasto", monto=80_000, descripcion="x",
                         categoria="comida", fuente="reglas", fecha=ahora - timedelta(days=7)))
        s.commit()
    r = cliente.post("/tareas/resumen-semanal", headers={"X-API-Key": CLAVE}).json()
    assert r["con_plantilla"] == 1 and r["fuera_de_ventana"] == 0 and cliente.enviados == []
    destino, nombre, params = plantillas[0]
    assert (destino, nombre) == ("CO.viejo", "resumen_semanal")
    assert params[1] == "$80.000" and params[2] == "Es tu primera semana con datos."
