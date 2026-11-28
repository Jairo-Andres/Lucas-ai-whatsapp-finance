"""Cliente mínimo para cualquier API compatible con OpenAI (Groq, Gemini, OpenRouter...).

Cambiar de proveedor = cambiar LLM_BASE_URL, LLM_MODEL y LLM_API_KEY.
"""

import time

import httpx

from app.config import settings


class ClienteLLM:
    def __init__(self, api_key: str, base_url: str, modelo: str, timeout: float = 15.0):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
        self._modelo = modelo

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
        for intento in range(reintentos + 1):
            respuesta = self._http.post("/chat/completions", json=cuerpo)
            # 429 = límite de la capa gratuita: se espera lo que indique el proveedor y se reintenta.
            if respuesta.status_code != 429 or intento == reintentos:
                break
            time.sleep(min(float(respuesta.headers.get("retry-after", 2 ** intento)), 30))
        respuesta.raise_for_status()
        return respuesta.json()["choices"][0]["message"]["content"]


def crear_llm() -> ClienteLLM | None:
    if not settings.llm_api_key:
        return None
    return ClienteLLM(settings.llm_api_key, settings.llm_base_url, settings.llm_model)
