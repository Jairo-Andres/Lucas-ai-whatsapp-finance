# Finanzas por WhatsApp con IA

[![CI](https://github.com/Jairo-Andres/finanzas-whatsapp-ia/actions/workflows/ci.yml/badge.svg)](https://github.com/Jairo-Andres/finanzas-whatsapp-ia/actions/workflows/ci.yml)

**ES** · [EN](#english)

Registra gastos e ingresos escribiéndole a un número de WhatsApp como le escribirías a un amigo: *"pagué 45 lucas de taxi"* o *"me pagaron la quincena 1,2 millones"*. El bot entiende el formato colombiano, clasifica el movimiento y responde con un resumen del mes.

## Cómo funciona

```
WhatsApp ──► Meta Cloud API ──► POST /webhook (FastAPI)
                                   │ 1. verifica la firma HMAC de Meta
                                   │ 2. responde 200 y procesa en segundo plano
                                   ▼
                     agente LangGraph: clasificar intención
              ┌──────────┬──────────┬─────────┬──────────┬───────┐
   registrar  consultar  buscar  preguntar  resumen  deshacer  ayuda  no_entendí
       │                    │        │
       │ extracción híbrida │        └─► RAG: fragmentos de conocimiento/ ─► respuesta con fuente citada
       │ (reglas + LLM)     └─► búsqueda semántica en tus movimientos
       ▼
 Postgres + pgvector (Supabase) ──► respuesta por WhatsApp
```

- **RAG con pgvector:** la base de conocimiento (`conocimiento/*.md`) se divide por secciones, se vectoriza con un modelo multilingüe local (fastembed, sin costo de API) y se guarda en Postgres con índice HNSW. Las respuestas citan la fuente. Si ningún fragmento supera el umbral de similitud, el bot dice que no sabe en vez de inventar. El LLM solo redacta a partir de los fragmentos y su respuesta se descarta si no cita fragmentos válidos.
- **Búsqueda semántica de movimientos:** cada gasto se indexa al registrarlo, en una colección separada por usuario. "busca lo del cine" encuentra "salida con amigos al cinema".

- **Agente con LangGraph:** un grafo de estados decide qué hacer con cada mensaje. Las reglas resuelven los casos claros y el LLM solo se consulta cuando no deciden, lo que ahorra llamadas y latencia.

- **Montos colombianos:** `45.000`, `45k`, `45 lucas`, `1,5 millones`, `2 palos`, `1 millón 200 mil`.
- **LLM con salvaguardas:** salida JSON validada con Pydantic. Si el modelo inventa un monto, falla o no responde, se usan las reglas.
- **Proveedor configurable:** cualquier API compatible con OpenAI (Groq por defecto). Sin clave, funciona solo con reglas.
- **Idempotencia:** el id del mensaje es único en la base de datos, así que un reintento de Meta no duplica el registro.
- **Privacidad:** el teléfono se guarda como hash con sal, nunca en claro.
- **Calidad medida:** datasets de mensajes en español colombiano (transacciones e intenciones) con umbrales mínimos de precisión. `python -m evals.run` compara reglas, el modo híbrido y el LLM solo. El workflow `evals.yml` lo corre en CI y publica la tabla en el resumen de cada ejecución.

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

O con Docker: `docker build -t finanzas-whatsapp-ia . && docker run -p 8000:8000 --env-file .env finanzas-whatsapp-ia`.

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
      "command": "C:/ruta/finanzas-whatsapp-ia/.venv/Scripts/python.exe",
      "args": ["-m", "app.mcp_server"],
      "cwd": "C:/ruta/finanzas-whatsapp-ia",
      "env": { "MCP_TELEFONO": "57XXXXXXXXXX", "DATABASE_URL": "postgresql+psycopg://...", "EMBEDDINGS": "fastembed" }
    }
  }
}
```

Con la misma `DATABASE_URL` del bot, lo que registras por WhatsApp aparece en Claude y viceversa.

## Despliegue

| Parte | Servicio | Nota |
|---|---|---|
| API | Render (Docker) | El plan gratis se duerme: el primer mensaje puede tardar ~1 min |
| Base de datos | Supabase Postgres + pgvector | `DATABASE_URL=postgresql+psycopg://...`; ejecutar antes `sql/001_pgvector.sql` |
| LLM | Groq (capa gratuita) | O cualquier API compatible con OpenAI |

Si algo falla: `/health` debe responder `ok`; revisa los logs de Render (los errores de envío a Meta aparecen como `Error enviando a WhatsApp`).

## Resultados de la evaluación

Salida de `python -m evals.run` con los datasets de `tests/data/`. Son pocos casos y los escribí yo, así que sirven para detectar regresiones, no como medida definitiva de calidad.

| Recuperación del RAG | hash (línea base) | fastembed (producción) |
|---|---|---|
| hit@1 | 57 % | 75 % |
| hit@3 | 86 % | 86 % |
| MRR | 0,70 | 0,80 |
| Preguntas ajenas rechazadas | 0 % | 100 % |

Con fastembed, todas las preguntas del dominio puntúan al menos 0,35 de similitud y las ajenas como máximo 0,23. Por eso el umbral de rechazo es 0,30.

## Hoja de ruta
- [x] **Fase 1:** webhook, extracción híbrida, base de datos, tests y CI
- [x] **Fase 2:** agente con LangGraph y evaluación de LLM en CI
- [x] **Fase 3:** RAG con pgvector (base de conocimiento con fuentes y búsqueda semántica de movimientos)
- [x] **Fase 4:** servidor MCP propio (6 herramientas, recurso y prompt)
- [ ] **Fase 5:** flujos de n8n (resumen semanal, alertas) y dashboard web
- [ ] **Fase 6:** clasificador clásico (scikit-learn) frente al LLM

Inspirado en la idea de los bots de gastos por chat, como [WhatsApp-Expense-Income-Tracker](https://github.com/00CARLOSECG00/WhatsApp-Expense-Income-Tracker). Implementación y arquitectura propias.

---

## English

Log expenses and income by texting a WhatsApp number in plain Colombian Spanish (*"pagué 45 lucas de taxi"*). The bot parses local money formats, categorizes the entry, and replies with a monthly summary.

- **FastAPI** webhook for the official **WhatsApp Cloud API**, with HMAC signature verification and background processing.
- **LangGraph agent** that routes each message (log, query, summary, undo, help). Rules handle clear cases; the LLM is called only when they can't decide.
- **Hybrid extraction:** rule-based parser for Colombian amounts plus a free LLM (any OpenAI-compatible API) whose JSON is validated with Pydantic. LLM amounts that don't match the text are rejected.
- **Idempotent** storage in Postgres (Supabase). Phone numbers are stored as salted hashes.
- **Measured quality:** Colombian Spanish datasets for transactions and intents. `python -m evals.run` compares rules, hybrid, and LLM-only accuracy, and a CI workflow enforces minimum thresholds.
- **RAG with pgvector:** a knowledge base chunked by section, embedded with a local multilingual model (fastembed) and stored in Postgres with an HNSW index. Answers cite their source, and the bot declines when nothing passes the similarity threshold. Users can also search their own expenses semantically.
- **Custom MCP server** (official Python SDK) with six annotated tools (read-only vs. destructive), a resource, and a prompt, so Claude Desktop can log, query, and search your finances.
- **Roadmap:**, n8n workflows, and a classic-ML baseline.

Run locally with `pip install -r requirements-dev.txt && pytest -q && uvicorn app.main:app --reload`.

Contact: [LinkedIn](https://www.linkedin.com/in/jairo-andres31-analyst) · License: MIT
