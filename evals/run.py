"""Evaluación de calidad: reglas frente a LLM sobre los datasets de tests/data.

Uso:
    python -m evals.run                 # solo reglas
    LLM_API_KEY=... python -m evals.run # reglas + LLM configurado

Escribe evals/resultados.md y sale con código 1 si alguna métrica queda
por debajo de su umbral (así sirve de gate en CI).
"""

import json
import sys
import time
from pathlib import Path

from app.agent import PROMPT_INTENCION, Intencion, clasificar_intencion
from app.extraction import PROMPT_SISTEMA, Transaccion, extraer
from app.llm import crear_llm

DATOS = Path(__file__).resolve().parent.parent / "tests" / "data"
UMBRALES = {"monto": 1.0, "tipo": 0.95, "categoria": 0.85, "intencion": 0.90}


def _cargar(nombre: str) -> list[dict]:
    return [json.loads(l) for l in (DATOS / nombre).read_text(encoding="utf-8").splitlines() if l.strip()]


class _LLMPuro:
    """Usa solo el LLM, sin reglas ni salvaguardas, para medir el modelo en sí."""

    def __init__(self, llm):
        self.llm = llm

    def extraer(self, mensaje: str):
        try:
            datos = json.loads(self.llm.completar_json(PROMPT_SISTEMA, mensaje))
            return Transaccion.model_validate({**datos, "fuente": "llm"})
        except Exception:  # noqa: BLE001
            return None

    def intencion(self, mensaje: str) -> Intencion:
        try:
            return Intencion(json.loads(self.llm.completar_json(PROMPT_INTENCION, mensaje))["intencion"])
        except Exception:  # noqa: BLE001
            return Intencion.no_entendi


def evaluar(llm, puro: bool = False) -> dict:
    if puro:
        modelo = _LLMPuro(llm)
        extraer_fn, intencion_fn = modelo.extraer, modelo.intencion
    else:
        extraer_fn = lambda m: extraer(m, llm)  # noqa: E731
        intencion_fn = lambda m: clasificar_intencion(m, llm)[0]  # noqa: E731

    transacciones, intenciones = _cargar("mensajes.jsonl"), _cargar("intenciones.jsonl")
    aciertos = {"monto": 0, "tipo": 0, "categoria": 0, "intencion": 0}
    fallos: list[str] = []
    usos_llm = 0
    inicio = time.perf_counter()

    for caso in transacciones:
        t = extraer_fn(caso["mensaje"])
        usos_llm += bool(t and t.fuente == "llm")
        for campo in ("monto", "tipo", "categoria"):
            valor = None if t is None else getattr(t, campo)
            valor = getattr(valor, "value", valor)
            if valor == caso[campo]:
                aciertos[campo] += 1
            else:
                fallos.append(f"{campo} · `{caso['mensaje']}` → {valor} (esperado {caso[campo]})")

    for caso in intenciones:
        intencion = intencion_fn(caso["mensaje"])
        if intencion.value == caso["intencion"]:
            aciertos["intencion"] += 1
        else:
            fallos.append(f"intencion · `{caso['mensaje']}` → {intencion.value} (esperado {caso['intencion']})")

    n = {"monto": len(transacciones), "tipo": len(transacciones), "categoria": len(transacciones), "intencion": len(intenciones)}
    return {
        "precision": {k: aciertos[k] / n[k] for k in aciertos},
        "fallos": fallos,
        "usos_llm": usos_llm,
        "segundos": time.perf_counter() - inicio,
        "casos": len(transacciones) + len(intenciones),
    }


def informe(resultados: dict[str, dict]) -> str:
    lineas = ["# Resultados de evaluación", "", "| Métrica | Umbral | " + " | ".join(resultados) + " |",
              "|---|---|" + "---|" * len(resultados)]
    for m, u in UMBRALES.items():
        celdas = " | ".join(f"{r['precision'][m]:.0%}" for r in resultados.values())
        lineas.append(f"| {m} | {u:.0%} | {celdas} |")
    for nombre, r in resultados.items():
        lineas += ["", f"## {nombre}", f"{r['casos']} casos en {r['segundos']:.1f} s; el LLM decidió {r['usos_llm']} extracciones.", ""]
        lineas += [f"- {f}" for f in r["fallos"]] or ["Sin fallos."]
    return "\n".join(lineas) + "\n"


def main() -> int:
    resultados = {"reglas": evaluar(None)}
    llm = crear_llm()
    if llm is not None:
        resultados["híbrido (reglas + LLM)"] = evaluar(llm)
        resultados["solo LLM"] = evaluar(llm, puro=True)
    texto = informe(resultados)
    (Path(__file__).parent / "resultados.md").write_text(texto, encoding="utf-8")
    print(texto)
    # El gate aplica a lo que va a producción (reglas e híbrido); "solo LLM" es informativo.
    bajos = [f"{nombre}.{m}" for nombre, r in resultados.items() if nombre != "solo LLM"
             for m, u in UMBRALES.items() if r["precision"][m] < u]
    if bajos:
        print("Por debajo del umbral:", ", ".join(bajos))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
