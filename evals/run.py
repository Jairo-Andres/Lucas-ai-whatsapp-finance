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
HOLDOUT = "mensajes_holdout.jsonl"
UMBRALES = {"monto": 1.0, "tipo": 0.95, "categoria": 0.85, "intencion": 0.90}
# Recuperación del RAG: el gate de CI usa fastembed (no necesita API key); producción usa Gemini.
# Rechazo medido con fastembed: 13/20 (65 %). Las ajenas que pasan son de finanzas sin respuesta en la base.
UMBRALES_RAG = {"hit@3": 0.80, "rechazo_fuera_de_dominio": 0.60}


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


def evaluar(llm, puro: bool = False, dataset: str = "mensajes.jsonl") -> dict:
    if puro:
        modelo = _LLMPuro(llm)
        extraer_fn, intencion_fn = modelo.extraer, modelo.intencion
    else:
        extraer_fn = lambda m: extraer(m, llm)  # noqa: E731
        intencion_fn = lambda m: clasificar_intencion(m, llm)[0]  # noqa: E731

    transacciones = _cargar(dataset)
    # El holdout mide solo extracción; las intenciones se evalúan una vez, en el set de desarrollo.
    intenciones = _cargar("intenciones.jsonl") if dataset == "mensajes.jsonl" else []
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

    n = {"monto": len(transacciones), "tipo": len(transacciones), "categoria": len(transacciones), "intencion": len(intenciones) or 1}
    return {
        "precision": {k: aciertos[k] / n[k] for k in aciertos if k != "intencion" or intenciones},
        "fallos": fallos,
        "usos_llm": usos_llm,
        "segundos": time.perf_counter() - inicio,
        "casos": len(transacciones) + len(intenciones),
    }


def evaluar_rag(embedder) -> dict:
    """hit@1, hit@3 y MRR sobre preguntas con fragmento esperado, y tasa de rechazo
    (puntaje bajo el umbral) en preguntas ajenas al dominio."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app import db, rag
    from app.vectores import AlmacenVectorial

    engine = create_engine("sqlite://")
    db.iniciar_bd(engine)
    preguntas = _cargar("preguntas_rag.jsonl")
    umbral = rag.UMBRAL.get(embedder.nombre, 0.3)
    hit1 = hit3 = rr = rechazos = 0
    fallos = []
    with sessionmaker(engine)() as s:
        almacen = AlmacenVectorial(s, embedder)
        rag.ingestar(almacen)
        for p in preguntas:
            resultados = almacen.buscar(rag.COLECCION_DOCS, p["pregunta"], k=3)
            if p["esperado"] is None:
                rechazado = not resultados or resultados[0].puntaje < umbral
                rechazos += rechazado
                if not rechazado:
                    fallos.append(f"fuera de dominio aceptada · `{p['pregunta']}` ({resultados[0].puntaje:.2f})")
                continue
            refs = [r.ref for r in resultados]
            hit1 += refs[:1] == [p["esperado"]]
            hit3 += p["esperado"] in refs
            rr += 1 / (refs.index(p["esperado"]) + 1) if p["esperado"] in refs else 0
            if p["esperado"] not in refs:
                fallos.append(f"no recuperado · `{p['pregunta']}` → {refs[0]}")
    n = sum(1 for p in preguntas if p["esperado"])
    m = len(preguntas) - n
    return {"metricas": {"hit@1": hit1 / n, "hit@3": hit3 / n, "MRR": rr / n,
                         "rechazo_fuera_de_dominio": rechazos / m}, "fallos": fallos}


def informe_rag(resultados: dict[str, dict]) -> str:
    lineas = ["", "# Recuperación del RAG", "", "| Métrica | Umbral | " + " | ".join(resultados) + " |",
              "|---|---|" + "---|" * len(resultados)]
    for m in ("hit@1", "hit@3", "MRR", "rechazo_fuera_de_dominio"):
        u = f"{UMBRALES_RAG[m]:.0%}" if m in UMBRALES_RAG else "—"
        lineas.append(f"| {m} | {u} | " + " | ".join(f"{r['metricas'][m]:.0%}" if m != "MRR" else f"{r['metricas'][m]:.2f}" for r in resultados.values()) + " |")
    for nombre, r in resultados.items():
        lineas += ["", f"## {nombre}", ""] + ([f"- {f}" for f in r["fallos"]] or ["Sin fallos."])
    return "\n".join(lineas) + "\n"


def informe(resultados: dict[str, dict], titulo: str = "# Resultados de evaluación") -> str:
    lineas = [titulo, "", "| Métrica | Umbral | " + " | ".join(resultados) + " |",
              "|---|---|" + "---|" * len(resultados)]
    for m, u in UMBRALES.items():
        if not all(m in r["precision"] for r in resultados.values()):
            continue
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
    from app.embeddings import FastEmbedder, HashEmbedder

    rag_resultados = {"hash (línea base)": evaluar_rag(HashEmbedder())}
    try:
        rag_resultados["fastembed"] = evaluar_rag(FastEmbedder())
    except ImportError:
        print("fastembed no está instalado; se omite su evaluación")
    from app.config import settings
    if settings.gemini_api_key:
        from app.embeddings import GeminiEmbedder
        rag_resultados["gemini"] = evaluar_rag(GeminiEmbedder(settings.gemini_api_key))
    # Holdout: mensajes que no se usaron para escribir las reglas (mide generalización).
    holdout = {"reglas": evaluar(None, dataset=HOLDOUT)}
    if llm is not None:
        holdout["híbrido (reglas + LLM)"] = evaluar(llm, dataset=HOLDOUT)
        holdout["solo LLM"] = evaluar(llm, puro=True, dataset=HOLDOUT)
    texto = (informe(resultados) + "\n" + informe(holdout, "# Holdout (mensajes no vistos al escribir las reglas)")
             + informe_rag(rag_resultados))
    (Path(__file__).parent / "resultados.md").write_text(texto, encoding="utf-8")
    print(texto)
    # El gate aplica a lo que va a producción (reglas e híbrido); "solo LLM" es informativo.
    bajos = [f"{nombre}.{m}" for nombre, r in resultados.items() if nombre != "solo LLM"
             for m, u in UMBRALES.items() if r["precision"][m] < u]
    if "fastembed" in rag_resultados:
        bajos += [f"rag.{m}" for m, u in UMBRALES_RAG.items() if rag_resultados["fastembed"]["metricas"][m] < u]
    if bajos:
        print("Por debajo del umbral:", ", ".join(bajos))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
