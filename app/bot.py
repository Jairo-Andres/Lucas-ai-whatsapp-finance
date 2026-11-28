"""Lógica de conversación, independiente de WhatsApp para poder probarla."""

from sqlalchemy.orm import Session

from app import db
from app.extraction import LLM, Tipo, extraer

AYUDA = (
    "Hola 👋 Escríbeme tus movimientos como se los dirías a un amigo:\n"
    "• _almuerzo 18 mil_\n"
    "• _pagué 45 lucas de taxi_\n"
    "• _me pagaron la quincena 1,2 millones_\n\n"
    "Comandos: *resumen* (este mes) y *ayuda*."
)


def pesos(valor: int) -> str:
    return "$" + f"{valor:,}".replace(",", ".")


def _texto_resumen(r: dict) -> str:
    lineas = [
        "📊 *Resumen del mes*",
        f"Ingresos: {pesos(r['ingresos'])}",
        f"Gastos: {pesos(r['gastos'])}",
        f"Balance: {pesos(r['ingresos'] - r['gastos'])}",
    ]
    if r["por_categoria"]:
        lineas.append("")
        for cat, total in sorted(r["por_categoria"].items(), key=lambda x: -x[1]):
            lineas.append(f"• {cat.capitalize()}: {pesos(total)}")
    return "\n".join(lineas)


def responder(s: Session, telefono: str, mensaje_id: str, texto: str, llm: LLM | None) -> str | None:
    """Devuelve la respuesta para el usuario, o None si el mensaje ya se procesó."""
    usuario = db.obtener_o_crear_usuario(s, telefono)
    comando = texto.strip().lower()

    if comando in ("ayuda", "hola", "help", "/start", "menu"):
        s.commit()
        return AYUDA
    if comando in ("resumen", "saldo", "balance"):
        s.commit()
        return _texto_resumen(db.resumen_mes(s, usuario))

    if db.ya_procesado(s, mensaje_id):
        return None

    t = extraer(texto, llm)
    if t is None:
        s.commit()
        return "No encontré un monto en tu mensaje 🤔 Prueba con algo como _taxi 15 mil_ o escribe *ayuda*."

    if not db.guardar_movimiento(s, usuario, mensaje_id, t):
        return None

    icono = "💸" if t.tipo is Tipo.gasto else "💰"
    return f"{icono} {t.tipo.value.capitalize()} registrado: {pesos(t.monto)} · {t.categoria.value} · {t.descripcion}"
