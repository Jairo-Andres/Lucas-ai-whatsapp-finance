"""Lectura de montos en pesos colombianos escritos como se escriben en un chat.

Ejemplos: "45000", "$45.000", "45k", "45 mil", "45 lucas", "1,5 millones",
"1.2M", "2 palos", "1 millón 200 mil".
"""

import re
from decimal import Decimal, InvalidOperation

_MULTIPLICADORES = {
    "k": 1_000,
    "mil": 1_000,
    "lucas": 1_000,
    "luca": 1_000,
    "m": 1_000_000,
    "millon": 1_000_000,
    "millones": 1_000_000,
    "palo": 1_000_000,
    "palos": 1_000_000,
}

# número (con separadores) + multiplicador opcional
_PATRON = re.compile(
    r"(?<![\w.,])\$?\s*(?P<num>\d+(?:[.,]\d+)*)\s*(?P<mult>k|mil|lucas?|millon(?:es)?|palos?|m)?\b",
    re.IGNORECASE,
)


def _normalizar(texto: str) -> str:
    return (
        texto.lower()
        .replace("ó", "o")
        .replace("un millon", "1 millon")
        .replace("un palo", "1 palo")
    )


def _a_decimal(num: str, tiene_multiplicador: bool) -> Decimal | None:
    """Interpreta separadores: con multiplicador, ',' o '.' finales son decimales
    ("1,5 millones"); sin él, son separadores de miles ("45.000")."""
    if tiene_multiplicador:
        partes = re.split(r"[.,]", num)
        if len(partes) == 2 and len(partes[1]) != 3:
            num = f"{partes[0]}.{partes[1]}"
        else:
            num = "".join(partes)
    else:
        partes = re.split(r"[.,]", num)
        # "12.990,50": los centavos finales se descartan.
        if len(partes) > 1 and len(partes[-1]) != 3:
            partes = partes[:-1]
        # "45.000" o "1.200.000": grupos de 3 → miles.
        if len(partes) > 1 and all(len(p) == 3 for p in partes[1:]):
            num = "".join(partes)
        else:
            num = partes[0]
    try:
        return Decimal(num)
    except InvalidOperation:
        return None


def extraer_monto(texto: str) -> int | None:
    """Devuelve el monto en pesos (entero) o None si no hay ninguno.

    Suma combinaciones como "1 millón 200 mil" y, si hay varios montos
    sueltos, toma el primero.
    """
    texto = _normalizar(texto)
    encontrados: list[tuple[int, bool, int, int]] = []  # (valor, con_mult, inicio, fin)
    for m in _PATRON.finditer(texto):
        mult = (m.group("mult") or "").lower()
        valor = _a_decimal(m.group("num"), bool(mult))
        if valor is None:
            continue
        valor *= _MULTIPLICADORES.get(mult, 1)
        encontrados.append((int(valor), bool(mult), m.start(), m.end()))

    if not encontrados:
        return None

    # "1 millón 200 mil": un monto con millones seguido de uno con miles se suman.
    total, _, _, fin = encontrados[0]
    for valor, con_mult, inicio, fin_siguiente in encontrados[1:]:
        hueco = texto[fin:inicio].strip()
        if con_mult and hueco in ("", "y", "con") and total >= 1_000_000 and valor < 1_000_000:
            total += valor
            fin = fin_siguiente
        else:
            break
    return total if total > 0 else None
