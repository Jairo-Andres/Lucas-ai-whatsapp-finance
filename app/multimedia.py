"""Notas de voz y fotos de recibos → texto, para que pasen por el mismo agente que un mensaje escrito.

- Voz: Whisper en Groq (capa gratuita, API compatible con OpenAI).
- Recibos: Gemini (capa gratuita) lee la foto y devuelve comercio, total y categoría.

Convertir todo a texto mantiene una sola ruta de extracción: el monto que sale de la foto
se vuelve a validar con las mismas reglas que un mensaje escrito.
"""

import base64
import json
import logging

import httpx

from app.config import settings
from app.extraction import Categoria

log = logging.getLogger(__name__)

PROMPT_RECIBO = f"""Eres un lector de recibos y facturas colombianas. Mira la imagen y devuelve SOLO JSON:
{{"es_recibo": true|false, "comercio": "nombre corto", "total": entero en pesos sin decimales,
 "categoria": una de {[c.value for c in Categoria]}}}
- total: el TOTAL A PAGAR final (no subtotales, no IVA, no propina sugerida si no se pagó).
- Si la imagen no es un recibo o no se lee el total, es_recibo=false."""


class ErrorMultimedia(Exception):
    """El adjunto no se pudo convertir a texto (se responde al usuario con un mensaje claro)."""


def transcribir(audio: bytes, mime: str) -> str:
    if not settings.llm_api_key:
        raise ErrorMultimedia("Transcripción desactivada: falta LLM_API_KEY")
    extension = "ogg" if "ogg" in mime else mime.split("/")[-1].split(";")[0]
    respuesta = httpx.post(
        f"{settings.llm_base_url.rstrip('/')}/audio/transcriptions",
        headers={"Authorization": f"Bearer {settings.llm_api_key}"},
        files={"file": (f"nota.{extension}", audio, mime)},
        data={"model": settings.whisper_model, "language": "es", "temperature": "0",
              # Vocabulario esperado: mejora montos y jerga colombiana.
              "prompt": "Gasto de 45 mil pesos en almuerzo. Me pagaron la quincena, 1,2 millones. Lucas, palos."},
        timeout=60,
    )
    respuesta.raise_for_status()
    texto = respuesta.json().get("text", "").strip()
    if not texto:
        raise ErrorMultimedia("Transcripción vacía")
    return texto


def leer_recibo(imagen: bytes, mime: str) -> str:
    """Devuelve un texto tipo «Recibo de Éxito 54.900» listo para el agente."""
    if not settings.gemini_api_key:
        raise ErrorMultimedia("Lectura de recibos desactivada: falta GEMINI_API_KEY")
    respuesta = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{settings.vision_model}:generateContent",
        headers={"x-goog-api-key": settings.gemini_api_key},
        json={
            "contents": [{"parts": [
                {"text": PROMPT_RECIBO},
                {"inline_data": {"mime_type": mime, "data": base64.b64encode(imagen).decode()}},
            ]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
        },
        timeout=60,
    )
    respuesta.raise_for_status()
    try:
        texto = respuesta.json()["candidates"][0]["content"]["parts"][0]["text"]
        datos = json.loads(texto)
    except (KeyError, IndexError, json.JSONDecodeError) as exc:
        raise ErrorMultimedia("Respuesta de visión inválida") from exc
    total = datos.get("total")
    if not datos.get("es_recibo") or not isinstance(total, int) or total <= 0:
        raise ErrorMultimedia("No es un recibo legible")
    comercio = str(datos.get("comercio") or "recibo")[:60]
    categoria = datos.get("categoria") if datos.get("categoria") in {c.value for c in Categoria} else ""
    # Formato que las reglas de montos entienden siempre (puntos de miles).
    return f"Recibo {comercio} {categoria} {total:,}".replace(",", ".").replace("  ", " ")
