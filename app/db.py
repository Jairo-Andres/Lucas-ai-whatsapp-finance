"""Modelo de datos. SQLite en local y en tests; Postgres (Supabase) en producción."""

import base64
import hashlib
import re
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger, DateTime, ForeignKey, String, create_engine, event, func, select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings
from app.extraction import Transaccion


class Base(DeclarativeBase):
    pass


class Usuario(Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    # El teléfono no se guarda en claro: solo un hash con sal (seudonimización).
    telefono_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Para mensajes proactivos (resumen semanal, alertas). Solo se guarda el ID de usuario
    # por empresa que envía Meta (BSUID), que no es el número; si llega un número, no se guarda.
    destino: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # WhatsApp solo deja escribir texto libre dentro de las 24 h siguientes a este momento.
    ultimo_mensaje: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Movimiento(Base):
    __tablename__ = "movimientos"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    # Id del mensaje de WhatsApp: único para que un reintento de Meta no duplique.
    mensaje_id: Mapped[str] = mapped_column(String(128), unique=True)
    tipo: Mapped[str] = mapped_column(String(10))
    monto: Mapped[int] = mapped_column(BigInteger)
    descripcion: Mapped[str] = mapped_column(String(200))
    categoria: Mapped[str] = mapped_column(String(30))
    fuente: Mapped[str] = mapped_column(String(10))
    fecha: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )


class MensajeProcesado(Base):
    """Todo mensaje entrante se anota aquí: Meta reintenta y no queremos repetir acciones."""
    __tablename__ = "mensajes_procesados"
    mensaje_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    recibido: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def _crear_engine(url: str):
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", settings.db_schema):
        raise ValueError(f"DB_SCHEMA inválido: {settings.db_schema!r}")
    eng = create_engine(url, pool_pre_ping=True, pool_size=3, max_overflow=2)

    @event.listens_for(eng, "connect")
    def _search_path(dbapi_conn, _):
        # Las tablas viven en el schema de la app y pgvector en "extensions" (Supabase).
        with dbapi_conn.cursor() as cur:
            cur.execute(f"set search_path to {settings.db_schema}, extensions, public")
        dbapi_conn.commit()

    return eng


engine = _crear_engine(settings.database_url)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def iniciar_bd(eng=None) -> None:
    import app.presupuestos  # noqa: F401 - registra sus tablas en Base.metadata
    import app.vectores  # noqa: F401

    Base.metadata.create_all(eng or engine)


def hash_telefono(telefono: str) -> str:
    return hashlib.sha256(f"{settings.phone_hash_salt}:{telefono}".encode()).hexdigest()


def obtener_o_crear_usuario(s: Session, telefono: str) -> Usuario:
    h = hash_telefono(telefono)
    usuario = s.scalar(select(Usuario).where(Usuario.telefono_hash == h))
    if usuario is None:
        usuario = Usuario(telefono_hash=h)
        s.add(usuario)
        s.flush()
    return usuario


_CIFRADO = "enc:"


def _fernet() -> Fernet:
    clave = hashlib.sha256(f"destino:{settings.phone_hash_salt}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(clave))


def cifrar_destino(remitente: str) -> str:
    """El BSUID se guarda tal cual; un número de teléfono, solo cifrado."""
    return _CIFRADO + _fernet().encrypt(remitente.encode()).decode() if remitente.isdigit() else remitente


def leer_destino(destino: str) -> str | None:
    if not destino.startswith(_CIFRADO):
        return destino
    try:
        return _fernet().decrypt(destino[len(_CIFRADO):].encode()).decode()
    except InvalidToken:  # cambió la sal: el usuario vuelve a quedar contactable al escribir
        return None


def registrar_contacto(s: Session, remitente: str, ahora: datetime | None = None) -> Usuario:
    usuario = obtener_o_crear_usuario(s, remitente)
    usuario.ultimo_mensaje = ahora or datetime.now(timezone.utc)
    usuario.destino = cifrar_destino(remitente)
    s.commit()
    return usuario


def marcar_procesado(s: Session, mensaje_id: str) -> bool:
    """True si es la primera vez que se ve el mensaje; False si es un reintento."""
    s.add(MensajeProcesado(mensaje_id=mensaje_id))
    try:
        s.commit()
        return True
    except IntegrityError:
        s.rollback()
        return False


def ya_procesado(s: Session, mensaje_id: str) -> bool:
    return s.scalar(select(Movimiento.id).where(Movimiento.mensaje_id == mensaje_id)) is not None


def guardar_movimiento(s: Session, usuario: Usuario, mensaje_id: str, t: Transaccion) -> Movimiento | None:
    """Guarda y devuelve el movimiento; None si el mensaje ya estaba (idempotencia)."""
    mov = Movimiento(
        usuario_id=usuario.id, mensaje_id=mensaje_id, tipo=t.tipo.value, monto=t.monto,
        descripcion=t.descripcion, categoria=t.categoria.value, fuente=t.fuente,
    )
    s.add(mov)
    try:
        s.commit()
        return mov
    except IntegrityError:
        s.rollback()
        return None


def resumen_mes(s: Session, usuario: Usuario, ahora: datetime | None = None) -> dict:
    ahora = ahora or datetime.now(timezone.utc)
    inicio = ahora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    filas = s.execute(
        select(Movimiento.tipo, Movimiento.categoria, func.sum(Movimiento.monto))
        .where(Movimiento.usuario_id == usuario.id, Movimiento.fecha >= inicio)
        .group_by(Movimiento.tipo, Movimiento.categoria)
    ).all()
    gastos = {cat: int(total) for tipo, cat, total in filas if tipo == "gasto"}
    ingresos = sum(int(total) for tipo, _, total in filas if tipo == "ingreso")
    return {"ingresos": ingresos, "gastos": sum(gastos.values()), "por_categoria": gastos}


SEMILLA = "semilla-"


def borrar_ultimo(s: Session, usuario: Usuario) -> Movimiento | None:
    ultimo = s.scalar(
        select(Movimiento).where(Movimiento.usuario_id == usuario.id,
                                 # Los datos de ejemplo de la demo web no se pueden deshacer.
                                 Movimiento.mensaje_id.not_like(f"{SEMILLA}%"))
        .order_by(Movimiento.fecha.desc(), Movimiento.id.desc()).limit(1)
    )
    if ultimo is not None:
        s.delete(ultimo)
        s.commit()
    return ultimo


def total_en_periodo(
    s: Session, usuario: Usuario, desde: datetime, tipo: str = "gasto", categoria: str | None = None
) -> tuple[int, int]:
    """Devuelve (total, número de movimientos) desde una fecha, opcionalmente por categoría."""
    consulta = select(func.coalesce(func.sum(Movimiento.monto), 0), func.count(Movimiento.id)).where(
        Movimiento.usuario_id == usuario.id, Movimiento.tipo == tipo, Movimiento.fecha >= desde
    )
    if categoria:
        consulta = consulta.where(Movimiento.categoria == categoria)
    total, n = s.execute(consulta).one()
    return int(total), int(n)


def gastos_por_categoria(s: Session, usuario: Usuario, desde: datetime) -> dict[str, int]:
    filas = s.execute(
        select(Movimiento.categoria, func.sum(Movimiento.monto))
        .where(Movimiento.usuario_id == usuario.id, Movimiento.tipo == "gasto", Movimiento.fecha >= desde)
        .group_by(Movimiento.categoria)
    ).all()
    return dict(sorted(((c, int(t)) for c, t in filas), key=lambda x: -x[1]))
