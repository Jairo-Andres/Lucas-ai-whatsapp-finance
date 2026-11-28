"""Convierte un mensaje libre en una transacción estructurada.

Estrategia híbrida:
1. Si hay LLM configurado, se le pide JSON y se valida con Pydantic.
2. El monto que devuelve el LLM se contrasta con el que leen las reglas; si no
   coincide, se descarta la respuesta del LLM (evita montos inventados).
3. Si no hay LLM o falla, se usan solo reglas.
"""

import json
import logging
import re
import unicodedata
from enum import Enum
from typing import Protocol

from pydantic import BaseModel, Field

from app.amounts import extraer_monto

log = logging.getLogger(__name__)


class Tipo(str, Enum):
    gasto = "gasto"
    ingreso = "ingreso"


class Categoria(str, Enum):
    comida = "comida"
    transporte = "transporte"
    hogar = "hogar"
    salud = "salud"
    entretenimiento = "entretenimiento"
    educacion = "educacion"
    compras = "compras"
    salario = "salario"
    otros = "otros"


class Transaccion(BaseModel):
    tipo: Tipo
    monto: int = Field(gt=0, le=10_000_000_000)
    descripcion: str = Field(min_length=1, max_length=200)
    categoria: Categoria = Categoria.otros
    fuente: str = "reglas"  # "reglas" o "llm"


def _sin_tildes(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn"
    )


_INGRESO = re.compile(
    r"(#ingreso|\b(me pagaron|recibi|ingreso|salario|sueldo|quincena|nomina|me consignaron|"
    r"me transfirieron|me giraron|gane|vendi|prima|freelance)\b)"
)

_PALABRAS_CATEGORIA: dict[Categoria, tuple[str, ...]] = {
    Categoria.salario: ("salario", "sueldo", "quincena", "nomina", "prima"),
    Categoria.comida: ("almuerzo", "desayuno", "cena", "comida", "mercado", "restaurante",
                        "cafe", "tinto", "empanada", "domicilio", "rappi", "panaderia", "onces"),
    Categoria.transporte: ("bus", "transmilenio", "taxi", "uber", "didi", "gasolina",
                            "pasaje", "sitp", "parqueadero", "peaje", "metro"),
    Categoria.hogar: ("arriendo", "luz", "agua", "gas", "internet", "administracion",
                       "servicios", "celular", "plan de datos"),
    Categoria.salud: ("droguer", "medicina", "medicamento", "cita", "eps", "odontolog",
                       "farmacia", "examen"),
    Categoria.entretenimiento: ("cine", "netflix", "spotify", "concierto", "fiesta",
                                 "cerveza", "rumba", "juego", "partido"),
    Categoria.educacion: ("matricula", "libro", "curso", "universidad", "semestre",
                           "fotocopias", "udemy"),
    Categoria.compras: ("ropa", "zapatos", "tenis", "regalo", "amazon", "mercadolibre"),
}


def _patron_palabra(palabra: str) -> str:
    fin = r"\b" if len(palabra) <= 4 else ""
    return rf"\b{re.escape(palabra)}{fin}"


def clasificar(descripcion: str) -> Categoria:
    texto = _sin_tildes(descripcion)
    for categoria, palabras in _PALABRAS_CATEGORIA.items():
        # Las palabras clave deben iniciar una palabra ("droguer" -> "droguería") y
        # las cortas deben ser la palabra completa ("gas" no coincide con "gasté").
        if any(re.search(_patron_palabra(p), texto) for p in palabras):
            return categoria
    return Categoria.otros


def _limpiar_descripcion(texto: str) -> str:
    descripcion = texto.strip()
    for prefijo in ("#gasto", "#ingreso"):
        if descripcion.lower().startswith(prefijo):
            descripcion = descripcion[len(prefijo):].strip()
    return descripcion[:200] or "sin descripción"


def extraer_con_reglas(mensaje: str) -> Transaccion | None:
    monto = extraer_monto(mensaje)
    if monto is None:
        return None
    texto = _sin_tildes(mensaje)
    tipo = Tipo.ingreso if _INGRESO.search(texto) else Tipo.gasto
    descripcion = _limpiar_descripcion(mensaje)
    categoria = clasificar(descripcion)
    if tipo is Tipo.ingreso and categoria is not Categoria.salario:
        categoria = Categoria.otros  # las demás categorías son de gasto
    return Transaccion(tipo=tipo, monto=monto, descripcion=descripcion, categoria=categoria)


class LLM(Protocol):
    def completar_json(self, sistema: str, usuario: str) -> str: ...


PROMPT_SISTEMA = f"""Eres un extractor de transacciones de finanzas personales en Colombia.
Del mensaje del usuario, devuelve SOLO un objeto JSON con estas claves:
- "tipo": "gasto" o "ingreso"
- "monto": entero en pesos colombianos ("45 lucas" = 45000, "2 palos" = 2000000)
- "descripcion": texto breve de en qué se gastó o de dónde vino el dinero
- "categoria": una de {[c.value for c in Categoria]}
Si el mensaje no describe una transacción, devuelve {{"monto": null}}."""


def extraer(mensaje: str, llm: LLM | None = None) -> Transaccion | None:
    por_reglas = extraer_con_reglas(mensaje)
    if llm is None:
        return por_reglas

    try:
        crudo = json.loads(llm.completar_json(PROMPT_SISTEMA, mensaje))
        if crudo.get("monto") is None:
            return por_reglas
        candidata = Transaccion.model_validate({**crudo, "fuente": "llm"})
    except Exception as exc:  # noqa: BLE001 - cualquier fallo del LLM cae a reglas
        log.warning("LLM descartado (%s); se usan reglas", type(exc).__name__)
        return por_reglas

    # Salvaguarda: el monto debe estar respaldado por el texto.
    if por_reglas is not None and candidata.monto != por_reglas.monto:
        log.warning("Monto del LLM (%s) no coincide con el texto (%s)", candidata.monto, por_reglas.monto)
        return por_reglas
    if por_reglas is None:
        # Las reglas no vieron ningún número: no se confía en un monto que no aparece.
        return None
    return candidata
