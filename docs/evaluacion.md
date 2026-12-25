# Evaluación

[← Volver al README](../README.md)

Salida de `python -m evals.run` con los datasets de `tests/data/`. Los casos los escribí yo, así que sirven para detectar regresiones, no como medida definitiva de calidad.

**Extracción en mensajes no vistos.** Son 115 mensajes de holdout (`mensajes_holdout.jsonl`) que no se usaron para escribir las reglas. LLM: `openai/gpt-oss-120b` vía Groq.

| Holdout (115 mensajes) | Reglas | Híbrido (reglas + LLM) | Solo LLM |
|---|---|---|---|
| Monto | 98 % | 98 % | 99 % |
| Tipo (gasto/ingreso) | 96 % | 100 % | 99 % |
| Categoría | 55 % | 90 % | 90 % |

En los 40 mensajes con los que se escribieron, las reglas aciertan el 100 % de las categorías; en el holdout, solo el 55 %. Las reglas no generalizan, y el LLM cubre esa brecha.

| Recuperación del RAG (28 preguntas del dominio, 20 ajenas) | hash (línea base) | fastembed (local) | Gemini (producción) |
|---|---|---|---|
| hit@1 | 57 % | 75 % | 93 % |
| hit@3 | 86 % | 86 % | 96 % |
| MRR | 0,71 | 0,81 | 0,95 |
| Preguntas del dominio aceptadas | 28/28 | 28/28 | 28/28 |
| Preguntas ajenas rechazadas | 1/20 | 13/20 | 16/20 |

**En producción (Render) los embeddings son de Gemini** (`EMBEDDINGS=gemini`), así el servidor no tiene que cargar un modelo de embeddings en memoria. fastembed es la opción local sin API y `hash` es la línea base de los tests.

Gemini rechaza las 12 preguntas ajenas de temas lejanos (fútbol, clima, recetas, programación…), pero de las 8 cercanas a finanzas que la base de conocimiento no cubre deja pasar 4: declaración de renta (0,64), acciones (0,63), dólar (0,62) y bitcoin (0,62). La pregunta del dominio con menor puntaje está en 0,63, así que ningún umbral separa los dos grupos del todo. Subirlo a 0,64 rechazaría las 20 ajenas pero también una pregunta válida. Se mantiene en 0,61 porque esas 4 no producen respuestas inventadas: el LLM solo redacta a partir de los fragmentos recuperados y su respuesta se descarta si no los cita. La siguiente mejora sería ampliar la base de conocimiento o añadir un clasificador de dominio antes de la búsqueda.

## ¿Hace falta un LLM para categorizar?

`python -m evals.ml` entrena un clasificador clásico (TF-IDF de caracteres y palabras + regresión logística, scikit-learn) y lo compara en el mismo holdout:

| Categoría en el holdout (115 mensajes) | Exactitud | F1 macro | ms/mensaje |
|---|---|---|---|
| Reglas | 55 % | 0,59 | 0,1 |
| TF-IDF + LR entrenado con 40 ejemplos | 38 % | 0,35 | 0,1 |
| TF-IDF + LR destilado (540 ejemplos generados por el LLM + 40) | 70 % | 0,69 | 0,1 |
| Híbrido reglas + LLM | 90 % | — | cientos de ms |

Con 40 ejemplos el modelo clásico queda por debajo de las reglas (46 % ± 4 % en validación cruzada). Al entrenarlo con datos sintéticos generados por el LLM (destilación) sube a 70 %: no alcanza al LLM, pero corre sin red, sin costo y unas mil veces más rápido. Sirve como respaldo si el LLM no está disponible.
