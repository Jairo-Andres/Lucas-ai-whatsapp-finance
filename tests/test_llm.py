"""El cliente LLM no deja al usuario esperando cuando la cuota gratuita se agota."""

import httpx
import pytest

from app import llm


def _cliente(respuestas, reloj):
    llamadas = []

    def manejar(request):
        llamadas.append(request)
        return respuestas.pop(0)

    c = llm.ClienteLLM("k", "https://x", "m", reloj=lambda: reloj[0])
    c._http = httpx.Client(base_url="https://x", transport=httpx.MockTransport(manejar))
    return c, llamadas


def test_429_con_espera_larga_falla_rapido_y_pausa(monkeypatch):
    dormidas = []
    monkeypatch.setattr(llm.time, "sleep", dormidas.append)
    reloj = [0.0]
    c, llamadas = _cliente([httpx.Response(429, headers={"retry-after": "30"})], reloj)
    with pytest.raises(httpx.HTTPStatusError):
        c.completar_json("s", "u")
    assert dormidas == [] and len(llamadas) == 1
    with pytest.raises(llm.LLMSinCuota):  # durante la pausa ni siquiera se llama
        c.completar_json("s", "u")
    assert len(llamadas) == 1


def test_429_corto_se_reintenta(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    ok = httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
    c, llamadas = _cliente([httpx.Response(429, headers={"retry-after": "1"}), ok], [0.0])
    assert c.completar_json("s", "u") == "{}" and len(llamadas) == 2
