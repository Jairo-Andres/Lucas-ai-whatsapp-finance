"""Fase 6: clasificador clásico (TF-IDF + regresión logística) frente a reglas y LLM.

Pregunta: ¿cuánto de la mejora del LLM en categorías se consigue con un modelo
clásico, gratis, local y de milisegundos?

Dos mediciones honestas:
1. Mismo escenario que las reglas: entrenar con los 40 mensajes de desarrollo y
   evaluar en el holdout (115 mensajes que nadie vio al escribir reglas ni modelo).
2. Validación cruzada estratificada (5 pliegues) sobre los 155 mensajes, para ver
   cuánto mejora el modelo con más datos etiquetados.

Uso: python -m evals.ml   (LLM_API_KEY opcional: añade la columna del híbrido)
"""

import json
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline, make_union

from app.extraction import Categoria, _sin_tildes, extraer, extraer_con_reglas

DATOS = Path(__file__).resolve().parent.parent / "tests" / "data"
CATEGORIAS = [c.value for c in Categoria]


def _cargar(nombre: str) -> list[dict]:
    return [json.loads(l) for l in (DATOS / nombre).read_text(encoding="utf-8").splitlines() if l.strip()]


def _normalizar(texto: str) -> str:
    """Minúsculas, sin tildes y sin cifras: el monto no ayuda a decidir la categoría."""
    return "".join("0" if c.isdigit() else c for c in _sin_tildes(texto.lower()))


def crear_modelo():
    """N-gramas de caracteres (toleran faltas de ortografía y variantes: 'almorcé', 'almuerzo')
    unidos a n-gramas de palabras. class_weight='balanced' porque hay pocas muestras por clase."""
    rasgos = make_union(
        TfidfVectorizer(preprocessor=_normalizar, analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
        TfidfVectorizer(preprocessor=_normalizar, analyzer="word", ngram_range=(1, 2), sublinear_tf=True),
    )
    return make_pipeline(rasgos, LogisticRegression(C=10, max_iter=2000, class_weight="balanced"))


def _metricas(reales: list[str], predichas: list[str], segundos: float) -> dict:
    return {
        "exactitud": accuracy_score(reales, predichas),
        "f1_macro": f1_score(reales, predichas, average="macro", labels=sorted(set(reales)), zero_division=0),
        "ms_por_mensaje": 1000 * segundos / len(reales),
    }


def evaluar_holdout(llm=None) -> dict:
    dev, holdout = _cargar("mensajes.jsonl"), _cargar("mensajes_holdout.jsonl")
    textos, reales = [c["mensaje"] for c in holdout], [c["categoria"] for c in holdout]
    resultados: dict[str, dict] = {}

    inicio = time.perf_counter()
    pred = [(t.categoria.value if (t := extraer_con_reglas(x)) else "otros") for x in textos]
    resultados["reglas"] = _metricas(reales, pred, time.perf_counter() - inicio) | {"pred": pred}

    modelo = crear_modelo().fit([c["mensaje"] for c in dev], [c["categoria"] for c in dev])
    inicio = time.perf_counter()
    pred = list(modelo.predict(textos))
    resultados["TF-IDF + LR (40 ejemplos)"] = _metricas(reales, pred, time.perf_counter() - inicio) | {"pred": pred}

    if llm is not None:
        inicio = time.perf_counter()
        pred = [(t.categoria.value if (t := extraer(x, llm)) else "otros") for x in textos]
        resultados["híbrido (reglas + LLM)"] = _metricas(reales, pred, time.perf_counter() - inicio) | {"pred": pred}
    return {"reales": reales, "textos": textos, "resultados": resultados}


SINTETICOS = "sinteticos_llm.jsonl"
PROMPT_GENERAR = """Genera mensajes realistas que un colombiano escribiría por WhatsApp a un bot de
finanzas para registrar un movimiento de la categoría "{categoria}" ({tipo}).
Varía mucho: jerga (lucas, palos, k), marcas y lugares colombianos, con y sin tildes, mayúsculas,
errores de tipeo, orden distinto, con verbo ("pagué", "me pagaron") o sin él. Incluye siempre un monto.
No repitas estructuras. Devuelve SOLO JSON: {{"mensajes": ["...", "..."]}} con {n} mensajes."""
DESCRIPCION = {
    "comida": "restaurantes, mercado, domicilios, snacks", "transporte": "taxi, apps, bus, gasolina, carro, moto",
    "hogar": "arriendo, servicios públicos, internet, aseo, reparaciones", "salud": "droguería, médicos, gimnasio, gafas",
    "entretenimiento": "streaming, salidas, conciertos, juegos, viajes", "educacion": "matrícula, cursos, libros, útiles",
    "compras": "ropa, tecnología, regalos, tiendas en línea", "salario": "sueldo, quincena, nómina, prima",
    "otros": "mascotas, impuestos, préstamos, peluquería, donaciones, ingresos varios",
}


def generar_sinteticos(llm, por_categoria: int = 60) -> list[dict]:
    """Destilación: el LLM escribe ejemplos etiquetados para entrenar el modelo clásico.
    Se guardan en tests/data para que el experimento sea reproducible sin volver a llamar al LLM."""
    casos = []
    for categoria in CATEGORIAS:
        tipo = "ingreso" if categoria == "salario" else "gasto"
        vistos: dict[str, None] = {}
        # Lotes pequeños: las respuestas largas suelen romper el modo JSON del proveedor.
        for lote in range(por_categoria // 20):
            prompt = PROMPT_GENERAR.format(categoria=f"{categoria}: {DESCRIPCION[categoria]}", tipo=tipo, n=20)
            for _ in range(3):
                try:
                    respuesta = llm.completar_json(prompt, f"Lote {lote + 1}: genera 20 mensajes nuevos.", temperatura=0.9)
                    vistos.update(dict.fromkeys(m for m in json.loads(respuesta)["mensajes"] if isinstance(m, str)))
                    break
                except Exception as exc:  # noqa: BLE001
                    print(f"  {categoria} lote {lote + 1}: reintento ({type(exc).__name__})")
        casos += [{"mensaje": m, "categoria": categoria} for m in vistos]
        print(f"  {categoria}: {len(vistos)} mensajes")
    (DATOS / SINTETICOS).write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in casos) + "\n", encoding="utf-8")
    return casos


def evaluar_destilado(holdout: dict) -> dict | None:
    if not (DATOS / SINTETICOS).exists():
        return None
    sinteticos = _cargar(SINTETICOS)
    dev = _cargar("mensajes.jsonl")
    entreno = sinteticos + [{"mensaje": c["mensaje"], "categoria": c["categoria"]} for c in dev]
    modelo = crear_modelo().fit([c["mensaje"] for c in entreno], [c["categoria"] for c in entreno])
    inicio = time.perf_counter()
    pred = list(modelo.predict(holdout["textos"]))
    return _metricas(holdout["reales"], pred, time.perf_counter() - inicio) | {"pred": pred, "n": len(entreno)}


def validacion_cruzada(pliegues: int = 5, semilla: int = 7) -> dict:
    casos = _cargar("mensajes.jsonl") + _cargar("mensajes_holdout.jsonl")
    x = np.array([c["mensaje"] for c in casos], dtype=object)
    y = np.array([c["categoria"] for c in casos])
    exactitudes, f1s = [], []
    for train, test in StratifiedKFold(pliegues, shuffle=True, random_state=semilla).split(x, y):
        pred = crear_modelo().fit(x[train], y[train]).predict(x[test])
        exactitudes.append(accuracy_score(y[test], pred))
        f1s.append(f1_score(y[test], pred, average="macro", zero_division=0))
    return {"n": len(casos), "exactitud": (np.mean(exactitudes), np.std(exactitudes)),
            "f1_macro": (np.mean(f1s), np.std(f1s))}


def matriz(reales: list[str], pred: list[str]) -> str:
    etiquetas = [c for c in CATEGORIAS if c in set(reales) | set(pred)]
    m = confusion_matrix(reales, pred, labels=etiquetas)
    cab = [e[:6] for e in etiquetas]
    lineas = ["| real ↓ / predicha → | " + " | ".join(cab) + " |", "|---|" + "---|" * len(cab)]
    for e, fila in zip(etiquetas, m):
        lineas.append(f"| {e} | " + " | ".join(str(v) if v else "·" for v in fila) + " |")
    return "\n".join(lineas)


def informe(h: dict, cv: dict) -> str:
    lineas = ["# Fase 6: clasificador clásico frente a reglas y LLM", "",
              "## Categoría en el holdout (115 mensajes no vistos)", "",
              "| Enfoque | Exactitud | F1 macro | ms/mensaje |", "|---|---|---|---|"]
    for nombre, r in h["resultados"].items():
        lineas.append(f"| {nombre} | {r['exactitud']:.0%} | {r['f1_macro']:.2f} | {r['ms_por_mensaje']:.1f} |")
    e, f = cv["exactitud"], cv["f1_macro"]
    lineas += ["", f"## Validación cruzada del modelo clásico (5 pliegues, {cv['n']} mensajes)", "",
               f"Exactitud {e[0]:.0%} ± {e[1]:.0%} · F1 macro {f[0]:.2f} ± {f[1]:.2f}", "",
               "## Matriz de confusión del modelo clásico (holdout)", "",
               matriz(h["reales"], h["resultados"]["TF-IDF + LR (40 ejemplos)"]["pred"]), "",
               "## Errores del modelo clásico", ""]
    pred = h["resultados"]["TF-IDF + LR (40 ejemplos)"]["pred"]
    errores = [(t, r, p) for t, r, p in zip(h["textos"], h["reales"], pred) if r != p]
    lineas += [f"- `{t}` → {p} (esperado {r})" for t, r, p in errores]
    confusiones = Counter((r, p) for _, r, p in errores).most_common(3)
    lineas += ["", "Confusiones más frecuentes: " + ", ".join(f"{r}→{p} ({n})" for (r, p), n in confusiones)]
    return "\n".join(lineas) + "\n"


def main() -> int:
    from app.llm import crear_llm

    llm = crear_llm()
    if "--generar" in sys.argv:
        if llm is None:
            print("--generar necesita LLM_API_KEY")
            return 1
        print(f"Generados {len(generar_sinteticos(llm))} mensajes sintéticos")
    h = evaluar_holdout(llm)
    destilado = evaluar_destilado(h)
    if destilado:
        h["resultados"][f"TF-IDF + LR destilado ({destilado['n']} ejemplos)"] = destilado
    texto = informe(h, validacion_cruzada())
    (Path(__file__).parent / "resultados_ml.md").write_text(texto, encoding="utf-8")
    print(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
