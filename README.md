# Lucas AI · WhatsApp Finance

[![CI](https://github.com/Jairo-Andres/Lucas-ai-whatsapp-finance/actions/workflows/ci.yml/badge.svg)](https://github.com/Jairo-Andres/Lucas-ai-whatsapp-finance/actions/workflows/ci.yml)
[![Evaluación del LLM](https://github.com/Jairo-Andres/Lucas-ai-whatsapp-finance/actions/workflows/evals.yml/badge.svg)](https://github.com/Jairo-Andres/Lucas-ai-whatsapp-finance/actions/workflows/evals.yml)
[![Licencia MIT](https://img.shields.io/badge/licencia-MIT-1A7F37)](LICENSE)

**Registra tus gastos escribiéndole a un número de WhatsApp como a un amigo:** *«pagué 45 lucas de taxi»*. El bot entiende los montos colombianos, las notas de voz y las fotos de recibos, clasifica el movimiento y responde con tu resumen del mes.

[**Probar la demo**](https://finanzas-whatsapp-ia.onrender.com/demo) · [Evaluación](docs/evaluacion.md) · [English](#english)

| Conversación | Panel web |
|---|---|
| <img src="docs/img/chat.png" alt="Conversación de ejemplo con el bot: presupuesto, gasto escrito, nota de voz, foto de recibo y consultas" width="300"> | <img src="docs/img/panel.png" alt="Panel web con datos de demostración: indicadores, ritmo de gasto y categorías" width="520"> |

> La demo no pide cuenta ni WhatsApp, usa datos inventados y borra la sesión tras 30 minutos sin uso. Corre en un plan gratuito: la primera respuesta puede tardar cerca de un minuto.

## Qué hace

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

## Resultados medidos

| Medida | Solo reglas | Reglas + LLM |
|---|---|---|
| Categoría acertada en 115 mensajes no vistos | 55 % | **90 %** |
| Tipo acertado (gasto o ingreso) | 96 % | **100 %** |
| Monto acertado | 98 % | 98 % |

La búsqueda en la base de conocimiento encuentra el fragmento correcto en primer lugar en el **93 %** de 28 preguntas. Los casos los escribí yo, así que sirven para detectar regresiones y no como medida definitiva. El detalle, con los fallos que quedan, está en la [evaluación](docs/evaluacion.md).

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

- **El LLM solo entra cuando hace falta.** Las reglas resuelven los casos claros; así se ahorran llamadas y tiempo de respuesta.
- **No inventa montos.** La salida del modelo se valida con Pydantic y, si no coincide con el mensaje, se usan las reglas.
- **No inventa respuestas.** Cada respuesta cita su fuente. Si ningún fragmento se parece lo suficiente, el bot dice que no sabe.
- **No duplica registros.** El identificador del mensaje es único en la base, aunque Meta lo reenvíe.
- **No guarda el teléfono en claro.** Se identifica con un hash con sal y se cifra para los mensajes programados.

## Tecnologías

| Parte | Con qué |
|---|---|
| API y agente | Python · FastAPI · LangGraph · Pydantic · SQLAlchemy |
| IA | Groq (LLM y Whisper) · Gemini (visión y *embeddings*) · scikit-learn · fastembed |
| Datos | PostgreSQL con pgvector en Supabase · SQLite en local y en la demo |
| Integraciones | WhatsApp Cloud API · servidor MCP · n8n |
| Panel | HTML, CSS y JavaScript · Chart.js |
| Calidad | pytest: 155 pruebas · evaluación con umbrales mínimos en la CI |
| Infraestructura | Docker · GitHub Actions · Render |

Funciona con cualquier LLM compatible con la API de OpenAI y, sin clave, solo con reglas.

## Correrlo en local

```bash
python -m venv .venv
source .venv/bin/activate         # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
pytest -q
uvicorn app.main:app --reload --env-file .env
```

La demo queda en http://localhost:8000/demo. Para repetir las mediciones, usa `python -m evals.run`. También hay imagen de Docker:

```bash
docker build -t lucas-ai-whatsapp-finance .
docker run -p 8000:8000 --env-file .env lucas-ai-whatsapp-finance
```

Para conectarlo a un número de WhatsApp de prueba, sigue la [guía de operación](docs/operacion.md#conectar-whatsapp-número-de-prueba-gratis-de-meta).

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

## Estructura

```
app/            API, agente, extracción, RAG, panel, demo y servidor MCP
conocimiento/   base de conocimiento que cita el bot
evals/          comparación de reglas, LLM y clasificador
tests/          pruebas y datasets en español colombiano
sql/            scripts de PostgreSQL
n8n/            flujo de tareas programadas
docs/           evaluación, operación y plantilla de WhatsApp
```

## Documentación

| Documento | Contenido |
|---|---|
| [Evaluación](docs/evaluacion.md) | Extracción, búsqueda, clasificador clásico frente al LLM y fallos conocidos |
| [Operación](docs/operacion.md) | Despliegue, conexión con WhatsApp y tareas programadas |
| [Plantilla del resumen semanal](docs/plantilla-resumen-semanal.md) | Texto para aprobar en Meta |
| [Base de conocimiento](conocimiento/README.md) | Cómo se escribe y se indexa |

## Licencia

[MIT](LICENSE). Inspirado en la idea de los bots de gastos por chat, como [WhatsApp-Expense-Income-Tracker](https://github.com/00CARLOSECG00/WhatsApp-Expense-Income-Tracker). La implementación y la arquitectura son propias.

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

---

Hecho por / Built by [Jairo Sierra](https://www.linkedin.com/in/jairo-andres31-analyst) · [portafolio](https://portafolio-jairo-sierra.vercel.app)
