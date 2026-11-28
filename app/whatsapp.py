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
    media_id: str | None = None  # nota de voz o foto: hay que descargarla y procesarla
    tipo: str = "text"  # "text", "audio" o "image"


def mensajes_entrantes(payload: dict) -> list[MensajeEntrante]:
    """Extrae texto, notas de voz e imágenes del webhook; ignora estados y otros tipos."""
    salida: list[MensajeEntrante] = []
    for entrada in payload.get("entry", []):
        for cambio in entrada.get("changes", []):
            valor = cambio.get("value", {})
            contactos = valor.get("contacts") or [{}]
            for msg in valor.get("messages", []):
                if msg.get("type") not in ("text", "audio", "image"):
                    continue
                # Meta puede ocultar el número y enviar solo el ID de usuario por empresa (BSUID).
                remitente = (msg.get("from") or contactos[0].get("wa_id")
                             or msg.get("from_user_id") or contactos[0].get("user_id"))
                if not remitente:
                    log.warning("Mensaje sin número de remitente; claves: %s / contacto: %s",
                                sorted(msg), sorted(contactos[0]))
                    continue
                if msg["type"] == "text":
                    salida.append(MensajeEntrante(msg["id"], remitente, msg["text"]["body"]))
                else:
                    media = msg[msg["type"]]
                    salida.append(MensajeEntrante(msg["id"], remitente, media.get("caption", ""),
                                                  media["id"], msg["type"]))
    return salida


def _enviar(destino: str, contenido: dict) -> bool:
    if not (settings.whatsapp_token and settings.whatsapp_phone_number_id):
        log.info("WhatsApp sin configurar; mensaje no enviado: %s", contenido)
        return False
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
            **contenido,
        },
        timeout=10,
    )
    if respuesta.is_error:
        log.error("Error enviando a WhatsApp: %s %s", respuesta.status_code, respuesta.text[:200])
    return not respuesta.is_error


def enviar_texto(destino: str, texto: str) -> None:
    _enviar(destino, {"type": "text", "text": {"body": texto}})


def enviar_plantilla(destino: str, nombre: str, parametros: list[str], idioma: str = "es") -> bool:
    """Mensaje con plantilla aprobada por Meta: el único permitido fuera de la ventana de 24 h."""
    return _enviar(destino, {"type": "template", "template": {
        "name": nombre, "language": {"code": idioma},
        "components": [{"type": "body", "parameters": [{"type": "text", "text": p} for p in parametros]}],
    }})


def descargar_media(media_id: str) -> tuple[bytes, str]:
    """Descarga un adjunto (dos pasos: la Graph API da una URL temporal que también exige el token)."""
    cabeceras = {"Authorization": f"Bearer {settings.whatsapp_token}"}
    info = httpx.get(f"https://graph.facebook.com/{settings.graph_api_version}/{media_id}",
                     headers=cabeceras, timeout=10)
    info.raise_for_status()
    datos = info.json()
    if int(datos.get("file_size", 0)) > MAX_MEDIA_BYTES:
        raise ValueError("Adjunto demasiado grande")
    archivo = httpx.get(datos["url"], headers=cabeceras, timeout=30)
    archivo.raise_for_status()
    return archivo.content, datos.get("mime_type", "application/octet-stream")


MAX_MEDIA_BYTES = 10 * 1024 * 1024
