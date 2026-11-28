import hmac
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse

from app import agent, db, panel, rag, reportes, whatsapp
from app.config import settings
from app.embeddings import crear_embedder
from app.llm import crear_llm
from app.vectores import AlmacenVectorial

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("finanzas")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.iniciar_bd()
    app.state.session_factory = db.SessionLocal
    app.state.llm = crear_llm()
    app.state.enviar = whatsapp.enviar_texto
    app.state.embedder = crear_embedder()
    with db.SessionLocal() as s:  # primera vez: indexar la base de conocimiento
        almacen = AlmacenVectorial(s, app.state.embedder)
        if not almacen.buscar(rag.COLECCION_DOCS, "ayuda", k=1):
            log.info("Base de conocimiento indexada: %s fragmentos", rag.ingestar(almacen))
    log.info("LLM %s", "activo" if app.state.llm else "desactivado (solo reglas)")
    yield


app = FastAPI(title="Finanzas por WhatsApp con IA", version="0.3.0", lifespan=lifespan)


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
            respuesta = agent.responder(
                s, mensaje.remitente, mensaje.id, mensaje.texto, app_state.llm, getattr(app_state, "embedder", None)
            )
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


# ── Fase 5: tareas programadas (las dispara n8n) y panel web ────────────────

def _api_key(x_api_key: str = Header("", alias="X-API-Key")) -> None:
    if not settings.tareas_api_key:
        raise HTTPException(status_code=503, detail="Tareas desactivadas: falta TAREAS_API_KEY")
    if not hmac.compare_digest(x_api_key, settings.tareas_api_key):
        raise HTTPException(status_code=401, detail="API key inválida")


def _ejecutar_tarea(request: Request, generar) -> dict:
    """Recorre los usuarios contactables y envía lo que `generar` devuelva (o nada si es None)."""
    ahora = datetime.now(timezone.utc)
    enviados = sin_contenido = 0
    with request.app.state.session_factory() as s:
        usuarios, fuera_de_ventana = reportes.contactables(s, ahora)
        for u in usuarios:
            texto = generar(s, u.id, ahora)
            if texto is None:
                sin_contenido += 1
                continue
            request.app.state.enviar(u.destino, texto)
            enviados += 1
    return {"enviados": enviados, "sin_contenido": sin_contenido, "fuera_de_ventana": fuera_de_ventana}


def _resumen(s, usuario_id, ahora):
    r = reportes.resumen_semanal(s, usuario_id, ahora)
    return reportes.texto_resumen_semanal(r) if r["gastos"] or r["ingresos"] else None


def _alertas(s, usuario_id, ahora):
    lista = reportes.alertas(s, usuario_id, ahora)
    return reportes.texto_alertas(lista) if lista else None


@app.post("/tareas/resumen-semanal", dependencies=[Depends(_api_key)])
def tarea_resumen_semanal(request: Request):
    return _ejecutar_tarea(request, _resumen)


@app.post("/tareas/alertas", dependencies=[Depends(_api_key)])
def tarea_alertas(request: Request):
    return _ejecutar_tarea(request, _alertas)


@app.get("/panel", include_in_schema=False)
def pagina_panel():
    return FileResponse(Path(__file__).parent / "static" / "panel.html")


@app.get("/api/panel")
def api_panel(request: Request, t: str = Query(...)):
    usuario_id = panel.leer_token(t)
    if usuario_id is None:
        raise HTTPException(status_code=401, detail="Enlace inválido o vencido. Escribe *panel* al bot.")
    with request.app.state.session_factory() as s:
        return panel.datos(s, usuario_id)
