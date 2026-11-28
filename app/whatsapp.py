"""Integración con WhatsApp Cloud API (oficial de Meta)."""

import hashlib
import hmac
import logging
from dataclasses import dataclass

import httpx

from app.config import settings

log = logging.getLogger(__name__)


def firma_valida(cuerpo: bytes, cabecera: str | None, secreto: str) -> bool:
    """Verifica X-Hub-Signature-256 = 'sha256=' + HMAC-SHA256(cuerpo, app_secret)."""
    if not cabecera or not cabecera.startswith("sha256=") or not secreto:
        return False
    esperado = hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecera.removeprefix("sha256="))


@dataclass(frozen=True)
class MensajeEntrante:
    id: str
    remitente: str  # número sin '+' o, si Meta lo oculta, el ID de usuario (BSUID)
    texto: str


def mensajes_de_texto(payload: dict) -> list[MensajeEntrante]:
    """Extrae los mensajes de texto del webhook; ignora estados, imágenes, etc."""
    salida: list[MensajeEntrante] = []
    for entrada in payload.get("entry", []):
        for cambio in entrada.get("changes", []):
            valor = cambio.get("value", {})
            contactos = valor.get("contacts") or [{}]
            for msg in valor.get("messages", []):
                if msg.get("type") != "text":
                    continue
                # Meta puede ocultar el número y enviar solo el ID de usuario por empresa (BSUID).
                remitente = (msg.get("from") or contactos[0].get("wa_id")
                             or msg.get("from_user_id") or contactos[0].get("user_id"))
                if not remitente:
                    log.warning("Mensaje sin número de remitente; claves: %s / contacto: %s",
                                sorted(msg), sorted(contactos[0]))
                    continue
                salida.append(MensajeEntrante(msg["id"], remitente, msg["text"]["body"]))
    return salida


def enviar_texto(destino: str, texto: str) -> None:
    if not (settings.whatsapp_token and settings.whatsapp_phone_number_id):
        log.info("WhatsApp sin configurar; respuesta no enviada: %s", texto)
        return
    url = (
        f"https://graph.facebook.com/{settings.graph_api_version}/"
        f"{settings.whatsapp_phone_number_id}/messages"
    )
    if not destino.isdigit() and settings.whatsapp_destino_prueba:
        destino = settings.whatsapp_destino_prueba
    respuesta = httpx.post(
        url,
        headers={"Authorization": f"Bearer {settings.whatsapp_token}"},
        json={
            "messaging_product": "whatsapp",
            # Número → `to`; ID de usuario (BSUID) → `recipient`.
            ("to" if destino.isdigit() else "recipient"): destino,
            "type": "text",
            "text": {"body": texto},
        },
        timeout=10,
    )
    if respuesta.is_error:
        log.error("Error enviando a WhatsApp: %s %s", respuesta.status_code, respuesta.text[:200])
