"""Notas de voz y fotos de recibos: parseo del webhook, conversión a texto y respuesta."""

import json
from dataclasses import replace

import httpx
import pytest

from app import config, multimedia
from app.main import NO_ENTENDI_MEDIA, app
from app.whatsapp import mensajes_entrantes
from tests.test_webhook import cliente, post  # noqa: F401  (fixture reutilizada)


def _payload(tipo: str, media: dict, mensaje_id: str = "wamid.m1") -> dict:
    return {"entry": [{"changes": [{"value": {"messages": [
        {"id": mensaje_id, "from": "573001112233", "type": tipo, tipo: media}
    ]}}]}]}


def test_parsea_audio_e_imagen_con_su_media_id():
    [audio] = mensajes_entrantes(_payload("audio", {"id": "A1", "mime_type": "audio/ogg"}))
    [imagen] = mensajes_entrantes(_payload("image", {"id": "I1", "caption": "almuerzo"}))
    assert (audio.tipo, audio.media_id, audio.texto) == ("audio", "A1", "")
    assert (imagen.tipo, imagen.media_id, imagen.texto) == ("image", "I1", "almuerzo")


def test_nota_de_voz_se_registra_como_texto(cliente):  # noqa: F811
    app.state.convertir_media = lambda m: "gasté 30 mil en almuerzo"
    post(cliente, _payload("audio", {"id": "A1"}))
    [(_, respuesta)] = cliente.enviados
    assert respuesta.startswith("🎙️ Escuché: «gasté 30 mil en almuerzo»")
    assert "$30.000" in respuesta


def test_adjunto_ilegible_responde_con_mensaje_claro(cliente):  # noqa: F811
    def falla(_):
        raise multimedia.ErrorMultimedia("No es un recibo legible")

    app.state.convertir_media = falla
    post(cliente, _payload("image", {"id": "I1"}))
    assert cliente.enviados[0][1] == NO_ENTENDI_MEDIA["image"]


@pytest.fixture
def con_claves(monkeypatch):
    monkeypatch.setattr(multimedia, "settings", replace(config.settings, gemini_api_key="g", llm_api_key="k"))


def _mock(monkeypatch, cuerpo: dict):
    def post(url, **kwargs):
        return httpx.Response(200, json=cuerpo, request=httpx.Request("POST", url))
    monkeypatch.setattr(multimedia.httpx, "post", post)


def _gemini(datos: dict) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(datos)}]}}]}


def test_recibo_se_convierte_en_texto_con_monto_colombiano(monkeypatch, con_claves):
    _mock(monkeypatch, _gemini({"es_recibo": True, "comercio": "Éxito", "total": 154900, "categoria": "comida"}))
    texto = multimedia.leer_recibo(b"img", "image/jpeg")
    assert texto == "Recibo Éxito comida 154.900"
    from app.amounts import extraer_monto
    assert extraer_monto(texto) == 154_900


@pytest.mark.parametrize("datos", [
    {"es_recibo": False},
    {"es_recibo": True, "total": 0},
    {"es_recibo": True, "total": "abc"},
])
def test_recibo_invalido_se_rechaza(monkeypatch, con_claves, datos):
    _mock(monkeypatch, _gemini(datos))
    with pytest.raises(multimedia.ErrorMultimedia):
        multimedia.leer_recibo(b"img", "image/jpeg")


def test_transcripcion(monkeypatch, con_claves):
    _mock(monkeypatch, {"text": " me pagaron la quincena "})
    assert multimedia.transcribir(b"ogg", "audio/ogg; codecs=opus") == "me pagaron la quincena"
