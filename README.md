# Lucas AI · WhatsApp Finance

[![CI](https://github.com/Jairo-Andres/Lucas-ai-whatsapp-finance/actions/workflows/ci.yml/badge.svg)](https://github.com/Jairo-Andres/Lucas-ai-whatsapp-finance/actions/workflows/ci.yml)

**ES** · [EN](#english) · **[Pruébalo en la web →](https://finanzas-whatsapp-ia.onrender.com/demo)**

Registra gastos e ingresos escribiéndole a un número de WhatsApp como le escribirías a un amigo: *"pagué 45 lucas de taxi"* o *"me pagaron la quincena 1,2 millones"*. El bot entiende el formato colombiano, clasifica el movimiento y responde con un resumen del mes.

<p align="center"><img src="docs/img/chat.png" alt="Conversación de ejemplo con el bot: presupuesto, gasto escrito, nota de voz, foto de recibo y consultas" width="360"></p>

## Cómo funciona

```mermaid
flowchart LR
    U[Usuario de WhatsApp] -->|texto, nota de voz o foto| M[Meta Cloud API]
    M -->|POST /webhook firmado| W[FastAPI]
    W -->|audio| V[Whisper en Groq]
    W -->|foto de recibo| G[Visión de Gemini]
    V --> A
    G --> A
    W -->|texto| A{Agente LangGraph}
    A -->|registrar| X[Reglas + LLM validado con Pydantic]
    A -->|preguntar| R[RAG con pgvector]
    A -->|presupuesto, resumen, panel...| H[Herramientas]
    X --> DB[(Supabase Postgres + pgvector)]
    R --> DB
    H --> DB
    N[n8n programado] -->|X-API-Key| T["Endpoints /tareas"] --> DB
    C[Claude Desktop] -->|MCP| S[Servidor MCP] --> DB
    DB --> P[Panel web con enlace firmado]
    W -->|respuesta| M
```

- **RAG con pgvector:** la base de conocimiento (`conocimiento/*.md`) se divide por secciones, se vectoriza con Gemini (`gemini-embedding-001`, 384 dimensiones, capa gratuita) y se guarda en Postgres con índice HNSW. Las respuestas citan la fuente. Si ningún fragmento supera el umbral de similitud, el bot dice que no sabe en vez de inventar. El LLM solo redacta a partir de los fragmentos y su respuesta se descarta si no cita fragmentos válidos.
- **Búsqueda semántica de movimientos:** cada gasto se indexa al registrarlo, en una colección separada por usuario. "busca lo del cine" encuentra "salida con amigos al cinema".

- **Agente con LangGraph:** un grafo de estados decide qué hacer con cada mensaje. Las reglas resuelven los casos claros y el LLM solo se consulta cuando no deciden, lo que ahorra llamadas y latencia.

- **Notas de voz y recibos:** las notas de voz se transcriben con Whisper (Groq) y las fotos de recibos se leen con Gemini. Ambas se convierten en texto y pasan por el mismo agente, así que el monto se valida con las mismas reglas que un mensaje escrito.
- **Presupuestos por categoría:** al registrar un gasto, el bot muestra cuánto llevas del tope del mes y avisa desde el 80 %.
- **Robustez:** límite de 20 mensajes cada 10 minutos por usuario, reintentos ante el 429 del LLM, plantilla aprobada de WhatsApp para escribir fuera de la ventana de 24 h y un ping de n8n que evita que Render se duerma de día.
- **Montos colombianos:** `45.000`, `45k`, `45 lucas`, `1,5 millones`, `2 palos`, `1 millón 200 mil`.
- **LLM con salvaguardas:** salida JSON validada con Pydantic. Si el modelo inventa un monto, falla o no responde, se usan las reglas.
- **Proveedor configurable:** cualquier API compatible con OpenAI (Groq por defecto). Sin clave, funciona solo con reglas.
- **Idempotencia:** el id del mensaje es único en la base de datos, así que un reintento de Meta no duplica el registro.
- **Privacidad:** el teléfono se identifica con un hash con sal y, para los mensajes programados, se guarda cifrado (Fernet), nunca en claro.
- **Calidad medida:** datasets de mensajes en español colombiano (transacciones e intenciones) con umbrales mínimos de precisión. `python -m evals.run` compara reglas, el modo híbrido y el LLM solo. El workflow `evals.yml` lo corre en CI y publica la tabla en el resumen de cada ejecución.

## Demo en la web

En **[/demo](https://finanzas-whatsapp-ia.onrender.com/demo)** cualquiera puede hablar con el mismo agente sin WhatsApp. Cada visita recibe una base SQLite en memoria, copiada de una plantilla con dos meses de gastos de ejemplo y la base de conocimiento ya vectorizada. Nada se escribe en Postgres, y la sesión se borra al pulsar «Reiniciar» o tras 30 minutos sin uso. También acepta notas de voz (grabadas en el navegador) y fotos de recibos, con un recibo ficticio de ejemplo a un clic. Como usan la misma cuota gratuita que el bot de WhatsApp, se limitan a 3 por sesión y 50 al día. Tiene límites por IP y por sesión, y su panel usa los datos de la propia sesión. Como corre en el plan gratis de Render, la primera respuesta puede tardar si el servidor estaba dormido.

## Uso

| Mensaje | Respuesta |
|---|---|
| `almuerzo 18 mil` | 💸 Gasto registrado: $18.000 · comida · almuerzo 18 mil |
| `me pagaron la quincena 1,2 millones` | 💰 Ingreso registrado: $1.200.000 · salario · … |
| `¿cuánto gasté en comida esta semana?` | 🔎 Gastaste $50.000 en comida esta semana (2 movimientos). |
| `busca lo de la droguería` | 🔍 Movimientos parecidos, con fecha y monto |
| `¿qué es un fondo de emergencia?` | Respuesta corta con la fuente citada 📚 |
| `deshacer` | 🗑️ Borra el último movimiento |
| `resumen` | Ingresos, gastos, balance y gasto por categoría del mes |
| `panel` | 📈 Enlace personal (válido 24 h) a un panel web con gráficas |
| `presupuesto comida 400 mil` | 🎯 Crea el tope; cada gasto de comida muestra el avance (⚠️ desde el 80 %, 🚨 al pasarse) |
| `presupuestos` / `quitar presupuesto comida` | Lista con barras de avance / elimina el tope |
| 🎙️ nota de voz | «Escuché: …» y se registra como si lo hubieras escrito |
| 🧾 foto de un recibo | «Leí: Recibo Éxito comida 154.900» y se registra el total |
| `ayuda` | Ejemplos de uso |

## Ejecutar en local

```bash
python -m venv .venv && .venv/Scripts/activate   # Linux/Mac: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
pytest -q
python -m evals.run          # métricas de extracción, intención y RAG
uvicorn app.main:app --reload --env-file .env
```

O con Docker: `docker build -t lucas-ai-whatsapp-finance . && docker run -p 8000:8000 --env-file .env lucas-ai-whatsapp-finance`.

### Conectar WhatsApp (número de prueba gratis de Meta)
1. En [Meta for Developers](https://developers.facebook.com/), crea una app de tipo *Business* y agrega el producto **WhatsApp**.
2. Copia el token temporal y el *Phone number ID* en `WHATSAPP_TOKEN` y `WHATSAPP_PHONE_NUMBER_ID`, y el *App secret* (Configuración > Básica) en `WHATSAPP_APP_SECRET`.
3. Expón la API (Render o, en local, un túnel como `cloudflared`) y registra `https://<tu-dominio>/webhook` con tu `WHATSAPP_VERIFY_TOKEN`. Suscríbete al campo `messages`.
4. Agrega tu número como destinatario de prueba y escríbele al número de Meta.

## Servidor MCP (Claude Desktop y otros clientes)

`app/mcp_server.py` expone tus finanzas como herramientas MCP para que un asistente las use directamente:

| Herramienta | Qué hace | Tipo |
|---|---|---|
| `registrar_movimiento` | Registra "almuerzo 18 mil" con la misma extracción del bot | escritura |
| `gastos_por_categoria` | Total por categoría en hoy, ayer, semana, mes o año | solo lectura |
| `resumen_mes` | Ingresos, gastos y balance del mes | solo lectura |
| `buscar_movimientos` | Búsqueda semántica en tus gastos | solo lectura |
| `buscar_conocimiento` | Fragmentos de la base de conocimiento con su fuente | solo lectura |
| `deshacer_ultimo` | Borra el último movimiento | destructiva (anotada) |

Además expone el recurso `conocimiento://indice` y el prompt `analizar_mes`. Corre en local por stdio y actúa sobre un solo usuario (`MCP_TELEFONO`). No se publica por HTTP porque no tiene autenticación propia.

Configuración en Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "finanzas": {
      "command": "C:/ruta/Lucas-ai-whatsapp-finance/.venv/Scripts/python.exe",
      "args": ["-m", "app.mcp_server"],
      "cwd": "C:/ruta/Lucas-ai-whatsapp-finance",
      "env": { "MCP_TELEFONO": "57XXXXXXXXXX", "DATABASE_URL": "postgresql+psycopg://...", "EMBEDDINGS": "fastembed" }
    }
  }
}
```

Con la misma `DATABASE_URL` del bot, lo que registras por WhatsApp aparece en Claude y viceversa.

## Automatizaciones (n8n) y panel web

n8n solo orquesta: dos disparadores programados llaman a endpoints de la API protegidos con la cabecera `X-API-Key`. El cálculo y el envío viven en la API (`app/reportes.py`), así que están cubiertos por tests.

| Flujo | Cuándo | Qué hace |
|---|---|---|
| `POST /tareas/resumen-semanal` | Lunes 8:00 (Bogotá) | Gastos de la semana anterior, variación frente a la previa y top 3 de categorías |
| `POST /tareas/alertas` | Todos los días 19:00 | Avisa si una categoría supera 1,5 veces su promedio semanal de las 4 semanas previas (mínimo $50.000) y si un presupuesto va en 80 % o más |
| `GET /health` | Cada 10 min, 7:00–22:00 | Mantiene despierto el plan gratis de Render en horas de uso |

Restricción de WhatsApp: el texto libre solo se puede enviar dentro de las 24 h siguientes al último mensaje del usuario. Por eso las tareas solo escriben a quien está dentro de esa ventana y reportan cuántos quedaron fuera (`fuera_de_ventana`). Si se define `WHATSAPP_PLANTILLA_RESUMEN`, el resumen semanal llega a todos con una plantilla aprobada por Meta (ver `docs/plantilla-resumen-semanal.md`).

**En producción las tareas las dispara GitHub Actions** (`.github/workflows/tareas.yml`), gratis y sin servidor extra: llama a los mismos endpoints con los mismos horarios y solo necesita el secreto `TAREAS_API_KEY` en el repositorio. El flujo de n8n queda como alternativa visual.

Para usar el flujo de n8n:
1. Levanta n8n con `docker compose -f n8n/docker-compose.yml up -d` (o usa n8n Cloud).
2. Importa `n8n/finanzas-tareas.json`.
3. Crea una credencial *Header Auth* llamada `Finanzas API key`, con nombre `X-API-Key` y como valor tu `TAREAS_API_KEY`.

**Panel web:** al escribir `panel`, el bot responde con un enlace firmado con HMAC que caduca en 24 h. No hay cuentas ni contraseñas, el token solo identifica al usuario interno (nunca el teléfono) y la página lo borra de la barra de direcciones al abrirse. Tiene selector de periodo, indicadores con variación frente al periodo anterior, ritmo de gasto acumulado, categorías, buscador con filtros y exportación a CSV (Chart.js).

![Panel web con datos de demostración](docs/img/panel.png)

## Despliegue

| Parte | Servicio | Nota |
|---|---|---|
| API | Render (Docker) | El plan gratis se duerme: el primer mensaje puede tardar ~1 min |
| Base de datos | Supabase Postgres + pgvector | `DATABASE_URL=postgresql+psycopg://...`; ejecutar antes los scripts de `sql/` en orden (001 a 003) |
| LLM | Groq (capa gratuita) | `LLM_MODEL=openai/gpt-oss-120b`; o cualquier API compatible con OpenAI |
| Voz y visión | Groq Whisper + Gemini | `WHISPER_MODEL`, `VISION_MODEL`, `GEMINI_API_KEY` |
| Automatizaciones | n8n | `TAREAS_API_KEY`, `PANEL_SECRET`, `PUBLIC_URL` |

Si algo falla: `/health` debe responder `ok`; revisa los logs de Render (los errores de envío a Meta aparecen como `Error enviando a WhatsApp`).

## Resultados de la evaluación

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

### Fase 6: ¿hace falta un LLM para categorizar?

`python -m evals.ml` entrena un clasificador clásico (TF-IDF de caracteres y palabras + regresión logística, scikit-learn) y lo compara en el mismo holdout:

| Categoría en el holdout (115 mensajes) | Exactitud | F1 macro | ms/mensaje |
|---|---|---|---|
| Reglas | 55 % | 0,59 | 0,1 |
| TF-IDF + LR entrenado con 40 ejemplos | 38 % | 0,35 | 0,1 |
| TF-IDF + LR destilado (540 ejemplos generados por el LLM + 40) | 70 % | 0,69 | 0,1 |
| Híbrido reglas + LLM | 90 % | — | cientos de ms |

Con 40 ejemplos el modelo clásico queda por debajo de las reglas (46 % ± 4 % en validación cruzada). Al entrenarlo con datos sintéticos generados por el LLM (destilación) sube a 70 %: no alcanza al LLM, pero corre sin red, sin costo y unas mil veces más rápido. Sirve como respaldo si el LLM no está disponible.

## Hoja de ruta
- [x] **Fase 1:** webhook, extracción híbrida, base de datos, tests y CI
- [x] **Fase 2:** agente con LangGraph y evaluación de LLM en CI
- [x] **Fase 3:** RAG con pgvector (base de conocimiento con fuentes y búsqueda semántica de movimientos)
- [x] **Fase 4:** servidor MCP propio (6 herramientas, recurso y prompt)
- [x] **Fase 5:** flujos de n8n (resumen semanal, alertas) y panel web con enlace firmado
- [x] **Fase 6:** clasificador clásico (scikit-learn) frente al LLM, con destilación
- [x] **Extras:** notas de voz, fotos de recibos, presupuestos por categoría y límite de mensajes

Inspirado en la idea de los bots de gastos por chat, como [WhatsApp-Expense-Income-Tracker](https://github.com/00CARLOSECG00/WhatsApp-Expense-Income-Tracker). Implementación y arquitectura propias.

---

## English

Log expenses and income by texting a WhatsApp number in plain Colombian Spanish (*"pagué 45 lucas de taxi"*). The bot parses local money formats, categorizes the entry, and replies with a monthly summary.

- **FastAPI** webhook for the official **WhatsApp Cloud API**, with HMAC signature verification and background processing.
- **LangGraph agent** that routes each message (log, query, summary, undo, help). Rules handle clear cases; the LLM is called only when they can't decide.
- **Hybrid extraction:** rule-based parser for Colombian amounts plus a free LLM (any OpenAI-compatible API) whose JSON is validated with Pydantic. LLM amounts that don't match the text are rejected.
- **Idempotent** storage in Postgres (Supabase). Phone numbers are stored as salted hashes.
- **Measured quality:** Colombian Spanish datasets for transactions and intents. `python -m evals.run` compares rules, hybrid, and LLM-only accuracy, and a CI workflow enforces minimum thresholds.
- **RAG with pgvector:** a knowledge base chunked by section, embedded with Gemini (`gemini-embedding-001`) in production, with fastembed as a local, API-free option, and stored in Postgres with an HNSW index. Answers cite their source, and the bot declines when nothing passes the similarity threshold. Users can also search their own expenses semantically.
- **Custom MCP server** (official Python SDK) with six annotated tools (read-only vs. destructive), a resource, and a prompt, so Claude Desktop can log, query, and search your finances.
- **Scheduled automations** (n8n or GitHub Actions) call API-key-protected endpoints for a weekly summary and unusual-spending alerts, respecting WhatsApp's 24-hour messaging window.
- **Web dashboard:** the bot sends a signed, expiring link (HMAC, 24 h) to a personal Chart.js dashboard, with no accounts or passwords.
- **Generalization measured:** on 115 held-out messages, category accuracy is 55% with rules and 90% with the hybrid rules + LLM pipeline.
- **Voice notes and receipts:** voice notes are transcribed with Whisper (Groq) and receipt photos are read with Gemini vision; both become text and go through the same agent and validation.
- **Per-category budgets** with progress shown on every expense and alerts from 80%.
- **Classic ML vs. LLM:** a TF-IDF + logistic regression baseline scores 38% on the holdout with 40 examples and 70% when distilled from 540 LLM-generated examples, versus 90% for the hybrid pipeline, at a fraction of the latency.
- **Robustness:** per-user rate limiting, LLM retries on 429, an approved WhatsApp template outside the 24-hour window, and a keep-alive ping.

Try it in the browser at **[/demo](https://finanzas-whatsapp-ia.onrender.com/demo)**: the same agent on an isolated in-memory SQLite session seeded with sample data, so no real data is touched. It also accepts voice notes and receipt photos, with a quota of 3 per session.

Run locally with `pip install -r requirements-dev.txt && pytest -q && uvicorn app.main:app --reload`.

Contact: [LinkedIn](https://www.linkedin.com/in/jairo-andres31-analyst) · License: MIT
