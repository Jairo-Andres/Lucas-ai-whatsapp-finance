"""Presupuestos mensuales por categoría.

Comandos por WhatsApp:
- «presupuesto comida 400 mil» / «ponme un tope de 400 mil en comida» → crea o actualiza
- «presupuestos» → lista con lo gastado en el mes
- «quitar presupuesto comida» → elimina

Al registrar un gasto de una categoría con presupuesto, el bot añade cuánto lleva del mes.
"""

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import BigInteger, ForeignKey, String, UniqueConstraint, delete, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.amounts import extraer_monto
from app.bot import pesos
from app.db import Base, Movimiento
from app.extraction import Categoria, _sin_tildes, clasificar

COLOMBIA = timezone(timedelta(hours=-5))
AVISO = 0.8  # a partir del 80 % se avisa

_COMANDO = re.compile(r"^(presupuesto|presupuestos|tope|limite|ponme un (tope|limite|presupuesto)|"
                      r"quitar? (el )?(presupuesto|tope)|borrar? (el )?(presupuesto|tope)|elimina(r)? (el )?(presupuesto|tope))\b")
_QUITAR = re.compile(r"^(quitar?|borrar?|elimina(r)?)\b")
# Nombres de categoría y sinónimos frecuentes para reconocerla en el comando.
_SINONIMOS = {"educacion": "educacion", "estudio": "educacion", "ropa": "compras", "mercado": "comida",
              "salidas": "entretenimiento", "diversion": "entretenimiento", "transporte": "transporte",
              "servicios": "hogar", "casa": "hogar", "medico": "salud"}


class Presupuesto(Base):
    __tablename__ = "presupuestos"
    __table_args__ = (UniqueConstraint("usuario_id", "categoria"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    categoria: Mapped[str] = mapped_column(String(30))
    monto: Mapped[int] = mapped_column(BigInteger)


def es_comando(texto_normalizado: str) -> bool:
    return bool(_COMANDO.search(texto_normalizado))


def _categoria(texto: str) -> Categoria | None:
    t = _sin_tildes(texto.lower())
    for c in Categoria:
        if c is not Categoria.salario and re.search(rf"\b{c.value}\b", t):
            return c
    for palabra, valor in _SINONIMOS.items():
        if re.search(rf"\b{palabra}\b", t):
            return Categoria(valor)
    c = clasificar(t)
    return None if c in (Categoria.otros, Categoria.salario) else c


def inicio_mes(ahora: datetime) -> datetime:
    local = ahora.astimezone(COLOMBIA).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return local.astimezone(timezone.utc)


def gastado_mes(s: Session, usuario_id: int, categoria: str, ahora: datetime) -> int:
    return int(s.scalar(
        select(func.coalesce(func.sum(Movimiento.monto), 0)).where(
            Movimiento.usuario_id == usuario_id, Movimiento.tipo == "gasto",
            Movimiento.categoria == categoria, Movimiento.fecha >= inicio_mes(ahora))
    ))


def listar(s: Session, usuario_id: int) -> list[Presupuesto]:
    return list(s.scalars(select(Presupuesto).where(Presupuesto.usuario_id == usuario_id)
                          .order_by(Presupuesto.categoria)))


def _barra(fraccion: float) -> str:
    llenos = min(10, round(fraccion * 10))
    return "▓" * llenos + "░" * (10 - llenos)


def estado(s: Session, usuario_id: int, categoria: str, ahora: datetime | None = None) -> str | None:
    """Línea de seguimiento tras registrar un gasto; None si la categoría no tiene presupuesto."""
    p = s.scalar(select(Presupuesto).where(Presupuesto.usuario_id == usuario_id, Presupuesto.categoria == categoria))
    if p is None:
        return None
    gastado = gastado_mes(s, usuario_id, categoria, ahora or datetime.now(timezone.utc))
    fraccion = gastado / p.monto
    if fraccion > 1:
        icono = "🚨 Te pasaste"
    elif fraccion >= AVISO:
        icono = "⚠️ Cerca del tope"
    else:
        icono = "📊"
    return f"{icono} · {categoria}: {pesos(gastado)} de {pesos(p.monto)} ({fraccion:.0%})"


def responder(s: Session, usuario_id: int, texto: str, ahora: datetime | None = None) -> str:
    ahora = ahora or datetime.now(timezone.utc)
    t = _sin_tildes(texto.lower()).strip()
    categoria = _categoria(re.sub(r"^\w+", "", t))  # sin el verbo del comando
    if _QUITAR.search(t):
        if categoria is None:
            return "¿De qué categoría quito el presupuesto? Ej.: _quitar presupuesto comida_"
        borrados = s.execute(delete(Presupuesto).where(Presupuesto.usuario_id == usuario_id,
                                                       Presupuesto.categoria == categoria.value)).rowcount
        s.commit()
        return f"🗑️ Quité el presupuesto de {categoria.value}." if borrados else f"No tenías presupuesto de {categoria.value}."

    monto = extraer_monto(t)
    if monto is None:  # «presupuestos»: listar
        lista = listar(s, usuario_id)
        if not lista:
            return ("Aún no tienes presupuestos. Crea uno así: _presupuesto comida 400 mil_")
        lineas = ["🎯 *Tus presupuestos del mes*"]
        for p in lista:
            gastado = gastado_mes(s, usuario_id, p.categoria, ahora)
            lineas.append(f"{_barra(gastado / p.monto)} {p.categoria}: {pesos(gastado)} de {pesos(p.monto)}")
        return "\n".join(lineas)

    if categoria is None:
        return "¿Para qué categoría? Ej.: _presupuesto comida 400 mil_"
    p = s.scalar(select(Presupuesto).where(Presupuesto.usuario_id == usuario_id,
                                           Presupuesto.categoria == categoria.value))
    if p is None:
        s.add(Presupuesto(usuario_id=usuario_id, categoria=categoria.value, monto=monto))
    else:
        p.monto = monto
    s.commit()
    gastado = gastado_mes(s, usuario_id, categoria.value, ahora)
    return (f"🎯 Presupuesto de {categoria.value}: {pesos(monto)} al mes.\n"
            f"Este mes llevas {pesos(gastado)} ({gastado / monto:.0%}). Te aviso cuando te acerques al tope.")


def alertas(s: Session, usuario_id: int, ahora: datetime) -> list[str]:
    """Presupuestos al 80 % o más, para la tarea diaria de alertas."""
    salida = []
    for p in listar(s, usuario_id):
        gastado = gastado_mes(s, usuario_id, p.categoria, ahora)
        if gastado >= AVISO * p.monto:
            salida.append(f"• {p.categoria.capitalize()}: {pesos(gastado)} de {pesos(p.monto)} "
                          f"({gastado / p.monto:.0%} del presupuesto)")
    return salida
