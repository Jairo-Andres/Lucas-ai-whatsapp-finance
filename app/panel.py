"""Panel web personal: enlace firmado y temporal + datos para las gráficas.

No hay cuentas ni contraseñas: el bot entrega un enlace con un token HMAC que caduca.
El token solo identifica al usuario interno (id), nunca su teléfono.
"""

import base64
import hashlib
import hmac
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import Movimiento

VIGENCIA_HORAS = 24
COLOMBIA = timezone(timedelta(hours=-5))


def _firma(datos: str, secreto: str) -> str:
    return hmac.new(secreto.encode(), datos.encode(), hashlib.sha256).hexdigest()[:32]


def crear_token(usuario_id: int, secreto: str | None = None, ahora: float | None = None) -> str:
    expira = int((ahora or time.time()) + VIGENCIA_HORAS * 3600)
    datos = f"{usuario_id}.{expira}"
    crudo = f"{datos}.{_firma(datos, secreto or settings.panel_secret)}"
    return base64.urlsafe_b64encode(crudo.encode()).decode().rstrip("=")


def leer_token(token: str, secreto: str | None = None, ahora: float | None = None) -> int | None:
    """Id del usuario si el token es auténtico y no ha caducado; None en otro caso."""
    secreto = secreto or settings.panel_secret
    if not secreto:
        return None
    try:
        crudo = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        usuario, expira, firma = crudo.split(".")
    except (ValueError, UnicodeDecodeError):
        return None
    if not hmac.compare_digest(firma, _firma(f"{usuario}.{expira}", secreto)):
        return None
    if int(expira) < (ahora or time.time()):
        return None
    return int(usuario)


def enlace(usuario_id: int) -> str:
    return f"{settings.public_url.rstrip('/')}/panel?t={crear_token(usuario_id)}"


def _mes(fecha: datetime) -> str:
    if fecha.tzinfo is None:
        fecha = fecha.replace(tzinfo=timezone.utc)
    return fecha.astimezone(COLOMBIA).strftime("%Y-%m")


MAX_MOVIMIENTOS = 1000


def _fecha_iso(fecha: datetime) -> str:
    """ISO con zona horaria (SQLite devuelve fechas sin zona; se guardan en UTC)."""
    return (fecha if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)).isoformat()


def datos(s: Session, usuario_id: int, ahora: datetime | None = None, meses: int = 12) -> dict:
    ahora = ahora or datetime.now(timezone.utc)
    desde = (ahora.astimezone(COLOMBIA).replace(day=1) - timedelta(days=31 * (meses - 1))).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0)
    movs = s.scalars(
        select(Movimiento).where(Movimiento.usuario_id == usuario_id, Movimiento.fecha >= desde)
        .order_by(Movimiento.fecha.desc(), Movimiento.id.desc())
    ).all()
    mes_actual = _mes(ahora)
    por_mes: dict[str, dict[str, int]] = {}
    categorias: dict[str, int] = {}
    for m in movs:
        mes = _mes(m.fecha)
        por_mes.setdefault(mes, {"gasto": 0, "ingreso": 0})[m.tipo] += m.monto
        if m.tipo == "gasto" and mes == mes_actual:
            categorias[m.categoria] = categorias.get(m.categoria, 0) + m.monto
    total = s.scalar(select(func.count(Movimiento.id)).where(Movimiento.usuario_id == usuario_id))
    return {
        "mes_actual": mes_actual,
        "por_mes": [{"mes": k, **v} for k, v in sorted(por_mes.items())],
        "categorias_mes": dict(sorted(categorias.items(), key=lambda x: -x[1])),
        # El navegador filtra y agrega por periodo; se limita para no enviar historiales enormes.
        "movimientos": [
            {"fecha": _fecha_iso(m.fecha), "tipo": m.tipo, "monto": m.monto,
             "categoria": m.categoria, "descripcion": m.descripcion}
            for m in movs[:MAX_MOVIMIENTOS]
        ],
        "total_movimientos": int(total or 0),
    }
