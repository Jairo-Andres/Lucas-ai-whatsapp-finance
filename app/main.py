import hmac
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import BackgroundTasks, Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse

from app import agent, db, demo, multimedia, panel, presupuestos, rag, reportes, whatsapp
from app.config import settings
from app.embeddings import crear_embedder
from app.limites import Limitador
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
    app.state.enviar_plantilla = whatsapp.enviar_plantilla
    app.state.convertir_media = convertir_media
    app.state.embedder = crear_embedder()
    app.state.limitador = Limitador(maximo=20, ventana_s=600)
    app.state.demo = demo.Demo(app.state.embedder)
    with db.SessionLocal() as s:  # primera vez: indexar la base de conocimiento
        almacen = AlmacenVectorial(s, app.state.embedder)
        if not almacen.buscar(rag.COLECCION_DOCS, "ayuda", k=1):
            log.info("Base de conocimiento indexada: %s fragmentos", rag.ingestar(almacen))
    log.info("LLM %s", "activo" if app.state.llm else "desactivado (solo reglas)")
    yield


app = FastAPI(title="Lucas AI · WhatsApp Finance", version="0.3.0", lifespan=lifespan)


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


NO_ENTENDI_MEDIA = {
    "audio": "No pude entender la nota de voz 🎙️ Intenta de nuevo o escríbemelo.",
    "image": "No pude leer un total en esa imagen 🧾 Envía una foto más nítida del recibo o escríbemelo.",
}


def convertir_media(mensaje: whatsapp.MensajeEntrante) -> str:
    contenido, mime = whatsapp.descargar_media(mensaje.media_id)
    if mensaje.tipo == "audio":
        return multimedia.transcribir(contenido, mime)
    return multimedia.leer_recibo(contenido, mime)


LIMITE_MENSAJES = "Vas muy rápido 😅 Espera unos minutos y vuelve a escribirme."


def _procesar(app_state, mensaje: whatsapp.MensajeEntrante) -> None:
    permitido, avisar = app_state.limitador.permitir(mensaje.remitente)
    if not permitido:
        log.warning("Límite de mensajes alcanzado; mensaje %s descartado", mensaje.id)
        if avisar:
            app_state.enviar(mensaje.remitente, LIMITE_MENSAJES)
        return
    texto, prefijo = mensaje.texto, ""
    if mensaje.media_id:
        try:
            texto = app_state.convertir_media(mensaje)
        except Exception as exc:  # noqa: BLE001
            log.warning("Adjunto %s no procesado: %s", mensaje.id, exc)
            app_state.enviar(mensaje.remitente, NO_ENTENDI_MEDIA[mensaje.tipo])
            return
        prefijo = f"🎙️ Escuché: «{texto}»\n" if mensaje.tipo == "audio" else f"🧾 Leí: {texto}\n"
    with app_state.session_factory() as s:
        try:
            respuesta = agent.responder(
                s, mensaje.remitente, mensaje.id, texto, app_state.llm, getattr(app_state, "embedder", None)
            )
        except Exception:
            log.exception("Error procesando mensaje %s", mensaje.id)
            respuesta = "Tuve un problema registrando eso 😓 Inténtalo de nuevo en un momento."
    if respuesta:
        app_state.enviar(mensaje.remitente, prefijo + respuesta)


@app.post("/webhook")
async def recibir_webhook(request: Request, tareas: BackgroundTasks):
    cuerpo = await request.body()
    if not whatsapp.firma_valida(cuerpo, request.headers.get("X-Hub-Signature-256"), settings.whatsapp_app_secret):
        raise HTTPException(status_code=401, detail="Firma inválida")
    # Se responde 200 de inmediato; Meta reintenta si tardamos.
    for mensaje in whatsapp.mensajes_entrantes(await request.json()):
        tareas.add_task(_procesar, request.app.state, mensaje)
    return {"status": "recibido"}


# ── Fase 5: tareas programadas (las dispara n8n) y panel web ────────────────

def _api_key(x_api_key: str = Header("", alias="X-API-Key")) -> None:
    if not settings.tareas_api_key:
        raise HTTPException(status_code=503, detail="Tareas desactivadas: falta TAREAS_API_KEY")
    if not hmac.compare_digest(x_api_key, settings.tareas_api_key):
        raise HTTPException(status_code=401, detail="API key inválida")


def _ejecutar_tarea(request: Request, generar, plantilla=None) -> dict:
    """Envía lo que `generar` devuelva a quien está dentro de la ventana de 24 h. A los de fuera
    solo se les escribe si hay `plantilla` (función que devuelve (nombre, parámetros) o None)."""
    ahora = datetime.now(timezone.utc)
    enviados = con_plantilla = sin_contenido = 0
    with request.app.state.session_factory() as s:
        dentro, fuera = reportes.contactables(s, ahora)
        for u in dentro:
            texto = generar(s, u.id, ahora)
            if texto is None:
                sin_contenido += 1
                continue
            if destino := db.leer_destino(u.destino):
                request.app.state.enviar(destino, texto)
            enviados += 1
        for u in fuera if plantilla else []:
            datos = plantilla(s, u.id, ahora)
            destino = db.leer_destino(u.destino)
            if datos and destino and request.app.state.enviar_plantilla(destino, *datos):
                con_plantilla += 1
    return {"enviados": enviados, "con_plantilla": con_plantilla, "sin_contenido": sin_contenido,
            "fuera_de_ventana": len(fuera) - con_plantilla}


def _resumen(s, usuario_id, ahora):
    r = reportes.resumen_semanal(s, usuario_id, ahora)
    return reportes.texto_resumen_semanal(r) if r["gastos"] or r["ingresos"] else None


def _plantilla_resumen(s, usuario_id, ahora):
    r = reportes.resumen_semanal(s, usuario_id, ahora)
    if not (r["gastos"] or r["ingresos"]):
        return None
    return settings.plantilla_resumen, reportes.parametros_plantilla(r)


def _alertas(s, usuario_id, ahora):
    lista = reportes.alertas(s, usuario_id, ahora)
    partes = [reportes.texto_alertas(lista)] if lista else []
    if topes := presupuestos.alertas(s, usuario_id, ahora):
        partes.append("🎯 *Presupuestos del mes*\n" + "\n".join(topes))
    return "\n\n".join(partes) or None


@app.post("/tareas/resumen-semanal", dependencies=[Depends(_api_key)])
def tarea_resumen_semanal(request: Request):
    return _ejecutar_tarea(request, _resumen, _plantilla_resumen if settings.plantilla_resumen else None)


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


# ── Demo web: el mismo agente con datos de ejemplo, en memoria y por sesión ──

@app.get("/", include_in_schema=False)
def inicio():
    return RedirectResponse("/demo")


@app.get("/demo", include_in_schema=False)
def pagina_demo():
    return FileResponse(Path(__file__).parent / "static" / "demo.html")


@app.post("/api/demo/sesion")
def demo_sesion(request: Request):
    permitido, _ = request.app.state.limitador.permitir(f"demo-sesion:{_ip(request)}")
    if not permitido:
        raise HTTPException(status_code=429, detail="Demasiadas sesiones; espera unos minutos.")
    return {"sesion": request.app.state.demo.nueva_sesion()}


@app.post("/api/demo/mensaje")
def demo_mensaje(request: Request, sesion: str = Body(...), texto: str = Body(...)):
    permitido, _ = request.app.state.limitador.permitir(f"demo:{_ip(request)}")
    if not permitido:
        raise HTTPException(status_code=429, detail=LIMITE_MENSAJES)
    try:
        return {"respuesta": request.app.state.demo.responder(sesion, texto, request.app.state.llm)}
    except KeyError:
        raise HTTPException(status_code=404, detail="La sesión caducó. Pulsa «Reiniciar».") from None
    except demo.ErrorDemo as exc:
        return {"respuesta": str(exc)}
    except Exception:
        log.exception("Error en la demo")
        return {"respuesta": "Tuve un problema con eso 😓 Inténtalo de nuevo."}


def _convertir_demo(tipo: str, contenido: bytes, mime: str) -> str:
    return multimedia.transcribir(contenido, mime) if tipo == "audio" else multimedia.leer_recibo(contenido, mime)


@app.post("/api/demo/media")
async def demo_media(request: Request, sesion: str = Query(...), tipo: str = Query(...)):
    """Cuerpo crudo (no multipart) para no añadir dependencias: el tipo MIME va en Content-Type."""
    permitido, _ = request.app.state.limitador.permitir(f"demo:{_ip(request)}")
    if not permitido:
        raise HTTPException(status_code=429, detail=LIMITE_MENSAJES)
    limite = demo.MAX_MEDIA_BYTES.get(tipo, 0)
    contenido = bytearray()
    async for parte in request.stream():
        contenido += parte
        if len(contenido) > limite:
            return {"respuesta": "El archivo es muy grande (máximo 30 s de audio o 4 MB de foto)."}
    convertir = getattr(request.app.state, "convertir_demo", _convertir_demo)
    try:
        respuesta = await run_in_threadpool(
            request.app.state.demo.responder_media, sesion, tipo, bytes(contenido),
            request.headers.get("content-type", ""), request.app.state.llm, convertir)
        return {"respuesta": respuesta}
    except KeyError:
        raise HTTPException(status_code=404, detail="La sesión caducó. Pulsa «Reiniciar».") from None
    except demo.ErrorDemo as exc:
        return {"respuesta": str(exc)}
    except Exception:
        log.exception("Error en la demo (media)")
        return {"respuesta": "Tuve un problema con eso 😓 Inténtalo de nuevo."}


@app.get("/demo/recibo-ejemplo.jpg", include_in_schema=False)
def recibo_ejemplo():
    return FileResponse(Path(__file__).parent / "static" / "recibo-ejemplo.jpg")


@app.get("/demo/compartir.jpg", include_in_schema=False)
def imagen_compartir():
    """Vista previa del enlace en LinkedIn, WhatsApp y otras redes (og:image)."""
    return FileResponse(Path(__file__).parent / "static" / "compartir.jpg")


@app.delete("/api/demo/sesion/{sesion}", status_code=204)
def demo_cerrar(request: Request, sesion: str):
    request.app.state.demo.cerrar(sesion)


@app.get("/api/demo/panel")
def demo_panel(request: Request, sesion: str = Query(...)):
    try:
        return request.app.state.demo.datos_panel(sesion)
    except KeyError:
        raise HTTPException(status_code=401, detail="La sesión de la demo caducó.") from None


def _ip(request: Request) -> str:
    # Render pone la IP real del cliente al inicio de X-Forwarded-For.
    reenviada = request.headers.get("x-forwarded-for", "")
    return reenviada.split(",")[0].strip() or (request.client.host if request.client else "?")
