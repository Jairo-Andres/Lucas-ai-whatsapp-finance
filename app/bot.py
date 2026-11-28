"""Textos de respuesta del bot."""

AYUDA = (
    "Hola 👋 Escríbeme tus movimientos como se los dirías a un amigo:\n"
    "• _almuerzo 18 mil_\n"
    "• _pagué 45 lucas de taxi_\n"
    "• _me pagaron la quincena 1,2 millones_\n\n"
    "También puedes preguntar: _¿cuánto gasté en comida esta semana?_\n"
    "Para encontrar un gasto: _busca la salida a cine_\n"
    "Y dudas generales: _¿qué es un fondo de emergencia?_\n"
    "Comandos: *resumen*, *panel*, *deshacer* y *ayuda*."
)


def pesos(valor: int) -> str:
    return "$" + f"{valor:,}".replace(",", ".")


def texto_resumen(r: dict) -> str:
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
