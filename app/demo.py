"""Chat de demostración en la web: el mismo agente, sin WhatsApp y sin tocar datos reales.

Cada visitante recibe una base SQLite en memoria, copiada de una plantilla con movimientos de
ejemplo y la base de conocimiento ya vectorizada. Nada se escribe en Postgres y la sesión se
descarta al caducar o al pulsar «Reiniciar».
"""

import random
import re
import sqlite3
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import agent, db, rag
from app.embeddings import Embedder, HashEmbedder
from app.vectores import AlmacenVectorial

TELEFONO_DEMO = "demo"
MAX_SESIONES = 100
CADUCIDAD_S = 30 * 60
MAX_MENSAJES = 30          # por sesión
MAX_CARACTERES = 300
VIGENCIA_PLANTILLA_S = 6 * 3600  # los datos de ejemplo se regeneran para que «este mes» tenga sentido
_ID = re.compile(r"^[0-9a-f]{32}$")

_CATEGORIAS = {
    "comida": (8_000, 60_000, ["almuerzo", "mercado", "domicilio", "café"]),
    "transporte": (3_000, 40_000, ["uber", "transmilenio", "gasolina"]),
    "hogar": (40_000, 120_000, ["recibo de luz", "internet"]),
    "entretenimiento": (15_000, 90_000, ["cine", "netflix", "concierto"]),
    "salud": (8_000, 80_000, ["droguería", "consulta médica"]),
    "compras": (40_000, 250_000, ["tenis", "ropa"]),
}


class ErrorDemo(Exception):
    """Mensaje para mostrar tal cual en el chat."""


def _motor():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    db.iniciar_bd(eng)
    return eng


def _sembrar(s: Session, almacen: AlmacenVectorial, ahora: datetime) -> None:
    aleatorio = random.Random(7)
    usuario = db.obtener_o_crear_usuario(s, TELEFONO_DEMO)
    movimientos = []
    for dias in range(60):
        fecha = ahora - timedelta(days=dias, hours=aleatorio.randint(0, 8))
        for _ in range(aleatorio.choice([0, 1, 1, 2])):
            categoria = aleatorio.choices(list(_CATEGORIAS), [6, 4, 1, 2, 1, 1])[0]
            minimo, maximo, descripciones = _CATEGORIAS[categoria]
            movimientos.append(db.Movimiento(
                usuario_id=usuario.id, mensaje_id=f"semilla-{len(movimientos)}", tipo="gasto",
                monto=aleatorio.randint(minimo, maximo) // 100 * 100, descripcion=aleatorio.choice(descripciones),
                categoria=categoria, fuente="reglas", fecha=fecha))
        if fecha.astimezone(agent.COLOMBIA).day in (15, 30):
            movimientos.append(db.Movimiento(
                usuario_id=usuario.id, mensaje_id=f"semilla-{len(movimientos)}", tipo="ingreso", monto=1_400_000,
                descripcion="quincena", categoria="salario", fuente="reglas", fecha=fecha))
    s.add_all(movimientos)
    s.commit()
    # Para que «busca lo del cine» funcione también sobre los datos de ejemplo.
    almacen.agregar(f"mov:{usuario.id}", [
        (str(m.id), m.descripcion, {"monto": m.monto, "tipo": m.tipo, "fecha": m.fecha.isoformat()})
        for m in movimientos if m.tipo == "gasto"])
    rag.ingestar(almacen)


@dataclass
class _Sesion:
    engine: object
    fabrica: sessionmaker
    creada: float
    usada: float
    mensajes: int = 0
    candado: threading.Lock = field(default_factory=threading.Lock)


class Demo:
    def __init__(self, embedder: Embedder | None = None, reloj=time.monotonic, ahora=None):
        self.embedder = embedder or HashEmbedder()
        self._reloj = reloj
        self._ahora = ahora or (lambda: datetime.now(timezone.utc))
        self._sesiones: OrderedDict[str, _Sesion] = OrderedDict()
        self._candado = threading.Lock()
        self._plantilla: sqlite3.Connection | None = None
        self._plantilla_creada = 0.0

    # ── plantilla ───────────────────────────────────────────────────────────
    def _copia_de_plantilla(self):
        with self._candado:
            if self._plantilla is None or self._reloj() - self._plantilla_creada > VIGENCIA_PLANTILLA_S:
                eng = _motor()
                with Session(eng) as s:
                    _sembrar(s, AlmacenVectorial(s, self.embedder), self._ahora())
                self._plantilla_engine = eng  # mantiene viva la conexión en memoria
                self._plantilla = eng.raw_connection().driver_connection
                self._plantilla_creada = self._reloj()
            eng = _motor()
            self._plantilla.backup(eng.raw_connection().driver_connection)
            return eng

    # ── sesiones ────────────────────────────────────────────────────────────
    def _limpiar(self) -> None:
        ahora = self._reloj()
        for sid in [k for k, v in self._sesiones.items() if ahora - v.usada > CADUCIDAD_S]:
            self._sesiones.pop(sid).engine.dispose()
        while len(self._sesiones) >= MAX_SESIONES:
            self._sesiones.popitem(last=False)[1].engine.dispose()

    def nueva_sesion(self) -> str:
        eng = self._copia_de_plantilla()
        sid = uuid.uuid4().hex
        with self._candado:
            self._limpiar()
            ahora = self._reloj()
            self._sesiones[sid] = _Sesion(eng, sessionmaker(eng, expire_on_commit=False), ahora, ahora)
        return sid

    def cerrar(self, sid: str) -> None:
        with self._candado:
            if (sesion := self._sesiones.pop(sid, None)) is not None:
                sesion.engine.dispose()

    def _sesion(self, sid: str) -> _Sesion:
        with self._candado:
            sesion = self._sesiones.get(sid) if _ID.match(sid or "") else None
            if sesion is None or self._reloj() - sesion.usada > CADUCIDAD_S:
                raise KeyError(sid)
            sesion.usada = self._reloj()
            self._sesiones.move_to_end(sid)
            return sesion

    # ── uso ─────────────────────────────────────────────────────────────────
    def responder(self, sid: str, texto: str, llm) -> str:
        texto = (texto or "").strip()
        if not texto:
            raise ErrorDemo("Escribe un mensaje 🙂")
        if len(texto) > MAX_CARACTERES:
            raise ErrorDemo(f"Máximo {MAX_CARACTERES} caracteres por mensaje.")
        sesion = self._sesion(sid)
        with sesion.candado:
            if sesion.mensajes >= MAX_MENSAJES:
                raise ErrorDemo("Llegaste al límite de la demo 🙌 Pulsa «Reiniciar» para empezar otra.")
            sesion.mensajes += 1
            with sesion.fabrica() as s:
                respuesta = agent.responder(s, TELEFONO_DEMO, f"demo-{uuid.uuid4().hex}", texto, llm, self.embedder)
        respuesta = respuesta or "…"
        if respuesta.startswith("📈"):  # el panel real vive en Postgres: en la demo se abre el de la sesión
            respuesta = f"📈 Tu panel de la demo:\n/panel?demo={sid}"
        return respuesta

    def datos_panel(self, sid: str) -> dict:
        from app import panel

        sesion = self._sesion(sid)
        with sesion.candado, sesion.fabrica() as s:
            usuario = db.obtener_o_crear_usuario(s, TELEFONO_DEMO)
            return panel.datos(s, usuario.id)
