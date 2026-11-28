"""Cliente mínimo para cualquier API compatible con OpenAI (Groq, Gemini, OpenRouter...).

Cambiar de proveedor = cambiar LLM_BASE_URL, LLM_MODEL y LLM_API_KEY.
"""

import time

import httpx

from app.config import settings


class LLMSinCuota(RuntimeError):
    """El proveedor pidió esperar demasiado; quien llama usa su respaldo."""


class ClienteLLM:
    # Con cuota agotada, Groq pide esperar decenas de segundos: mejor responder ya con el respaldo
    # (reglas o respuesta extractiva) que dejar al usuario esperando.
    MAX_ESPERA_S = 6.0

    def __init__(self, api_key: str, base_url: str, modelo: str, timeout: float = 15.0, reloj=time.monotonic):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
        self._modelo = modelo
        self._reloj = reloj
        self._pausa_hasta = 0.0  # tras un 429 largo no se vuelve a llamar hasta que pase la pausa

    def completar_json(self, sistema: str, usuario: str, reintentos: int = 3, temperatura: float = 0) -> str:
        cuerpo = {
            "model": self._modelo,
            "temperature": temperatura,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": sistema},
                {"role": "user", "content": usuario},
            ],
        }
        if self._reloj() < self._pausa_hasta:
            raise LLMSinCuota("LLM en pausa por límite de cuota")
        esperado = 0.0
        for intento in range(reintentos + 1):
            respuesta = self._http.post("/chat/completions", json=cuerpo)
            # 429 = límite de la capa gratuita: se reintenta solo si la espera es corta.
            if respuesta.status_code != 429 or intento == reintentos:
                break
            espera = float(respuesta.headers.get("retry-after", 2 ** intento))
            if esperado + espera > self.MAX_ESPERA_S:
                self._pausa_hasta = self._reloj() + min(espera, 120)
                break
            time.sleep(espera)
            esperado += espera
        respuesta.raise_for_status()
        return respuesta.json()["choices"][0]["message"]["content"]


def crear_llm() -> ClienteLLM | None:
    if not settings.llm_api_key:
        return None
    return ClienteLLM(settings.llm_api_key, settings.llm_base_url, settings.llm_model)
