import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app.main import app

SECRETO = "secreto-de-prueba"


def payload(texto: str, mensaje_id: str = "wamid.1", telefono: str = "573001112233") -> dict:
    return {"entry": [{"changes": [{"value": {"messages": [
        {"id": mensaje_id, "from": telefono, "type": "text", "text": {"body": texto}}
    ]}}]}]}


def firmar(cuerpo: bytes) -> str:
    return "sha256=" + hmac.new(SECRETO.encode(), cuerpo, hashlib.sha256).hexdigest()


@pytest.fixture
def cliente(session_factory):
    enviados: list[tuple[str, str]] = []
    with TestClient(app) as c:
        app.state.session_factory = session_factory
        app.state.llm = None
        app.state.enviar = lambda destino, texto: enviados.append((destino, texto))
        c.enviados = enviados
        yield c


def post(cliente, data: dict, firma: str | None = "auto"):
    cuerpo = json.dumps(data).encode()
    headers = {"Content-Type": "application/json"}
    if firma == "auto":
        headers["X-Hub-Signature-256"] = firmar(cuerpo)
    elif firma:
        headers["X-Hub-Signature-256"] = firma
    return cliente.post("/webhook", content=cuerpo, headers=headers)


def test_health(cliente):
    assert cliente.get("/health").json() == {"status": "ok"}


def test_verificacion_de_meta(cliente):
    r = cliente.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "token-de-prueba", "hub.challenge": "123"})
    assert r.status_code == 200 and r.text == "123"


def test_verificacion_con_token_incorrecto(cliente):
    r = cliente.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "otro", "hub.challenge": "123"})
    assert r.status_code == 403


@pytest.mark.parametrize("firma", [None, "sha256=falsa", "md5=abc"])
def test_rechaza_firma_invalida(cliente, firma):
    assert post(cliente, payload("taxi 10 mil"), firma).status_code == 401
    assert cliente.enviados == []


def test_registra_gasto_y_responde(cliente):
    assert post(cliente, payload("pagué 45 lucas de taxi")).status_code == 200
    destino, texto = cliente.enviados[-1]
    assert destino == "573001112233"
    assert "Gasto registrado: $45.000" in texto and "transporte" in texto


def test_reintento_de_meta_no_duplica(cliente):
    post(cliente, payload("taxi 10 mil", "wamid.X"))
    post(cliente, payload("taxi 10 mil", "wamid.X"))
    post(cliente, payload("resumen", "wamid.R"))
    assert "Gastos: $10.000" in cliente.enviados[-1][1]
    assert len(cliente.enviados) == 2  # registro + resumen, sin segunda confirmación


def test_resumen_separa_usuarios(cliente):
    post(cliente, payload("salario 2.000.000", "a1", telefono="571"))
    post(cliente, payload("almuerzo 20 mil", "a2", telefono="571"))
    post(cliente, payload("cine 30 mil", "b1", telefono="572"))
    post(cliente, payload("resumen", "a3", telefono="571"))
    texto = cliente.enviados[-1][1]
    assert "Ingresos: $2.000.000" in texto and "Gastos: $20.000" in texto and "Balance: $1.980.000" in texto
    assert "Entretenimiento" not in texto


def test_mensaje_sin_intencion_clara(cliente):
    post(cliente, payload("el perro se comió mi tarea", "x1"))
    assert "No te entendí" in cliente.enviados[-1][1]


def test_telefono_no_se_guarda_en_claro(cliente, session_factory):
    post(cliente, payload("taxi 10 mil", "p1"))
    from app.db import Usuario
    with session_factory() as s:
        assert "573001112233" not in s.query(Usuario).one().telefono_hash


def test_ignora_eventos_que_no_son_texto(cliente):
    data = {"entry": [{"changes": [{"value": {"statuses": [{"id": "s1", "status": "read"}]}}]}]}
    assert post(cliente, data).status_code == 200
    assert cliente.enviados == []


def test_acepta_remitente_con_id_de_usuario():
    """Formato nuevo de Meta: sin `from`, solo el ID de usuario por empresa (BSUID)."""
    from app.whatsapp import mensajes_entrantes

    payload = {"entry": [{"changes": [{"value": {
        "contacts": [{"profile": {"name": "X"}, "user_id": "CO.abc123"}],
        "messages": [{"from_user_id": "CO.abc123", "id": "wamid.1", "type": "text",
                      "text": {"body": "hola"}, "timestamp": "1"}],
    }}]}]}
    [m] = mensajes_entrantes(payload)
    assert m.remitente == "CO.abc123" and m.texto == "hola"


def test_rafaga_de_mensajes_se_limita(cliente):
    from app.limites import Limitador
    from app.main import LIMITE_MENSAJES, app

    app.state.limitador = Limitador(maximo=2, ventana_s=600)
    for i in range(4):
        post(cliente, payload("ayuda", mensaje_id=f"wamid.r{i}"))
    textos = [t for _, t in cliente.enviados]
    assert len(textos) == 3 and textos[-1] == LIMITE_MENSAJES
