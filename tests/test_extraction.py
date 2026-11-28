import json
from pathlib import Path

import pytest

from app.extraction import Categoria, Tipo, clasificar, extraer, extraer_con_reglas

DATASET = [json.loads(l) for l in (Path(__file__).parent / "data" / "mensajes.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

# Umbrales mínimos de calidad: si un cambio los baja, CI falla.
UMBRAL_MONTO = 1.0
UMBRAL_TIPO = 0.95
UMBRAL_CATEGORIA = 0.85


def test_dataset_calidad_reglas():
    aciertos = {"monto": 0, "tipo": 0, "categoria": 0}
    fallos = []
    for caso in DATASET:
        t = extraer_con_reglas(caso["mensaje"])
        assert t is not None, caso["mensaje"]
        for campo in aciertos:
            valor = getattr(t, campo)
            valor = valor.value if hasattr(valor, "value") else valor
            if valor == caso[campo]:
                aciertos[campo] += 1
            else:
                fallos.append(f"{campo}: {caso['mensaje']!r} → {valor} (esperado {caso[campo]})")
    n = len(DATASET)
    precision = {k: v / n for k, v in aciertos.items()}
    print("\nPrecisión con reglas:", {k: f"{v:.0%}" for k, v in precision.items()}, *fallos, sep="\n")
    assert precision["monto"] >= UMBRAL_MONTO
    assert precision["tipo"] >= UMBRAL_TIPO
    assert precision["categoria"] >= UMBRAL_CATEGORIA


def test_sin_monto_devuelve_none():
    assert extraer("hola, ¿cómo estás?") is None


def test_recibo_de_luz_no_es_ingreso():
    assert extraer_con_reglas("pagué el recibo de la luz 95 mil").tipo is Tipo.gasto


def test_clasificar_desconocido_es_otros():
    assert clasificar("cosa rara") is Categoria.otros


class LLMFalso:
    def __init__(self, respuesta: str | Exception):
        self.respuesta = respuesta

    def completar_json(self, sistema, usuario):
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


def test_usa_llm_cuando_coincide_el_monto():
    llm = LLMFalso('{"tipo": "gasto", "monto": 25000, "descripcion": "corte de pelo", "categoria": "otros"}')
    t = extraer("peluquería 25 mil", llm)
    assert t.fuente == "llm" and t.descripcion == "corte de pelo"


@pytest.mark.parametrize("respuesta", [
    '{"tipo": "gasto", "monto": 250000, "descripcion": "x", "categoria": "otros"}',  # monto inventado
    "esto no es json",
    '{"tipo": "regalo", "monto": 25000, "descripcion": "x"}',  # tipo inválido
    TimeoutError("sin red"),
])
def test_cae_a_reglas_si_el_llm_falla_o_alucina(respuesta):
    t = extraer("peluquería 25 mil", LLMFalso(respuesta))
    assert t.fuente == "reglas" and t.monto == 25_000


def test_no_acepta_monto_del_llm_si_el_texto_no_tiene_numeros():
    llm = LLMFalso('{"tipo": "gasto", "monto": 10000, "descripcion": "almuerzo", "categoria": "comida"}')
    assert extraer("almorcé con Juan", llm) is None
