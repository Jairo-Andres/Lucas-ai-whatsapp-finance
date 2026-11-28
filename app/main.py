import logging
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from app import agent, db, whatsapp
from app.config import settings
from app.llm import crear_llm

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("finanzas")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.iniciar_bd()
    app.state.session_factory = db.SessionLocal
    app.state.llm = crear_llm()
    app.state.enviar = whatsapp.enviar_texto
    log.info("LLM %s", "activo" if app.state.llm else "desactivado (solo reglas)")
    yield


app = FastAPI(title="Finanzas por WhatsApp con IA", version="0.2.0", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/webhook", response_class=PlainTextResponse)
def verificar_webhook(
    modo: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    reto: str = Query("", alias="hub.challenge"),
):
    """Meta llama aquí una vez al registrar el webhook."""
    if modo == "subscribe" and settings.whatsapp_verify_token and token == settings.whatsapp_verify_token:
        return reto
    raise HTTPException(status_code=403, detail="Token de verificación inválido")


def _procesar(app_state, mensaje: whatsapp.MensajeEntrante) -> None:
    with app_state.session_factory() as s:
        try:
            respuesta = agent.responder(s, mensaje.remitente, mensaje.id, mensaje.texto, app_state.llm)
        except Exception:
            log.exception("Error procesando mensaje %s", mensaje.id)
            respuesta = "Tuve un problema registrando eso 😓 Inténtalo de nuevo en un momento."
    if respuesta:
        app_state.enviar(mensaje.remitente, respuesta)


@app.post("/webhook")
async def recibir_webhook(request: Request, tareas: BackgroundTasks):
    cuerpo = await request.body()
    if not whatsapp.firma_valida(cuerpo, request.headers.get("X-Hub-Signature-256"), settings.whatsapp_app_secret):
        raise HTTPException(status_code=401, detail="Firma inválida")
    # Se responde 200 de inmediato; Meta reintenta si tardamos.
    for mensaje in whatsapp.mensajes_de_texto(await request.json()):
        tareas.add_task(_procesar, request.app.state, mensaje)
    return {"status": "recibido"}
