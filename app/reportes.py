"""Reportes proactivos: resumen semanal y alertas de gasto inusual.

n8n solo orquesta (cron → HTTP); el cálculo y el envío viven aquí para poder testearlos.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.bot import pesos
from app.db import Movimiento, Usuario

COLOMBIA = timezone(timedelta(hours=-5))
# WhatsApp solo permite texto libre dentro de las 24 h siguientes al último mensaje del usuario;
# fuera de esa ventana exige una plantilla aprobada por Meta.
VENTANA = timedelta(hours=24)
# Alerta: la categoría supera 1,5 veces su promedio semanal de las 4 semanas previas.
FACTOR_ALERTA = 1.5
MINIMO_ALERTA = 50_000  # evita alertas por montos pequeños


def inicio_semana(ahora: datetime) -> datetime:
    """Lunes 00:00 (hora de Colombia) de la semana de `ahora`, en UTC."""
    local = ahora.astimezone(COLOMBIA)
    lunes = (local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return lunes.astimezone(timezone.utc)


def _gastos_por_categoria(s: Session, usuario_id: int, desde: datetime, hasta: datetime) -> dict[str, int]:
    filas = s.execute(
        select(Movimiento.categoria, func.sum(Movimiento.monto))
        .where(Movimiento.usuario_id == usuario_id, Movimiento.tipo == "gasto",
               Movimiento.fecha >= desde, Movimiento.fecha < hasta)
        .group_by(Movimiento.categoria)
    ).all()
    return {c: int(t) for c, t in filas}


def _ingresos(s: Session, usuario_id: int, desde: datetime, hasta: datetime) -> int:
    return int(s.scalar(
        select(func.coalesce(func.sum(Movimiento.monto), 0))
        .where(Movimiento.usuario_id == usuario_id, Movimiento.tipo == "ingreso",
               Movimiento.fecha >= desde, Movimiento.fecha < hasta)
    ))


def resumen_semanal(s: Session, usuario_id: int, ahora: datetime) -> dict:
    """Resumen de la semana anterior completa (lunes a domingo) frente a la previa."""
    fin = inicio_semana(ahora)
    inicio, inicio_previa = fin - timedelta(days=7), fin - timedelta(days=14)
    actual = _gastos_por_categoria(s, usuario_id, inicio, fin)
    previa = sum(_gastos_por_categoria(s, usuario_id, inicio_previa, inicio).values())
    gastos = sum(actual.values())
    return {
        "desde": inicio, "gastos": gastos, "gastos_semana_previa": previa,
        "ingresos": _ingresos(s, usuario_id, inicio, fin),
        "top": sorted(actual.items(), key=lambda x: -x[1])[:3],
        "variacion": None if not previa else (gastos - previa) / previa,
    }


def texto_resumen_semanal(r: dict) -> str:
    desde = r["desde"].astimezone(COLOMBIA)
    lineas = [f"🗓️ *Tu semana del {desde:%d/%m}*", f"Gastos: {pesos(r['gastos'])}"]
    if r["variacion"] is not None:
        flecha = "🔺" if r["variacion"] > 0 else "🔻"
        lineas.append(f"{flecha} {abs(r['variacion']):.0%} frente a la semana anterior")
    if r["ingresos"]:
        lineas.append(f"Ingresos: {pesos(r['ingresos'])}")
    if r["top"]:
        lineas += ["", "Donde más gastaste:"] + [f"• {c.capitalize()}: {pesos(t)}" for c, t in r["top"]]
    lineas += ["", "Escribe *panel* para ver tus gráficas."]
    return "\n".join(lineas)


@dataclass(frozen=True)
class Alerta:
    categoria: str
    gasto_semana: int
    promedio: int


def alertas(s: Session, usuario_id: int, ahora: datetime) -> list[Alerta]:
    """Categorías cuya semana en curso supera FACTOR_ALERTA × su promedio de las 4 semanas previas."""
    inicio = inicio_semana(ahora)
    actual = _gastos_por_categoria(s, usuario_id, inicio, ahora + timedelta(seconds=1))
    historico = _gastos_por_categoria(s, usuario_id, inicio - timedelta(weeks=4), inicio)
    salida = []
    for categoria, gasto in actual.items():
        promedio = historico.get(categoria, 0) // 4
        if gasto >= MINIMO_ALERTA and promedio and gasto > FACTOR_ALERTA * promedio:
            salida.append(Alerta(categoria, gasto, promedio))
    return sorted(salida, key=lambda a: -a.gasto_semana)


def texto_alertas(lista: list[Alerta]) -> str:
    lineas = ["⚠️ *Ojo con estos gastos esta semana*"]
    for a in lista:
        lineas.append(f"• {a.categoria.capitalize()}: {pesos(a.gasto_semana)} "
                      f"(sueles gastar {pesos(a.promedio)} por semana)")
    return "\n".join(lineas)


def contactables(s: Session, ahora: datetime) -> tuple[list[Usuario], list[Usuario]]:
    """(dentro, fuera) de la ventana de 24 h, entre los usuarios con destino conocido."""
    con_destino = s.scalars(select(Usuario).where(Usuario.destino.is_not(None))).all()
    dentro = [u for u in con_destino if u.ultimo_mensaje and _utc(u.ultimo_mensaje) > ahora - VENTANA]
    return dentro, [u for u in con_destino if u not in dentro]


def parametros_plantilla(r: dict) -> list[str]:
    """Variables {{1}}, {{2}} y {{3}} de la plantilla del resumen semanal."""
    if r["variacion"] is None:
        comparacion = "Es tu primera semana con datos."
    else:
        comparacion = f"{abs(r['variacion']):.0%} {'más' if r['variacion'] > 0 else 'menos'} que la semana anterior."
    return [f"{r['desde'].astimezone(COLOMBIA):%d/%m}", pesos(r["gastos"]), comparacion]


def _utc(fecha: datetime) -> datetime:
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)
