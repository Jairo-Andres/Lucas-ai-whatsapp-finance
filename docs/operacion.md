# Operación

[← Volver al README](../README.md)

## Despliegue

| Parte | Servicio | Nota |
|---|---|---|
| API | Render (Docker) | El plan gratis se duerme: el primer mensaje puede tardar ~1 min |
| Base de datos | Supabase Postgres + pgvector | `DATABASE_URL=postgresql+psycopg://...`; ejecutar antes los scripts de `sql/` en orden (001 a 003) |
| LLM | Groq (capa gratuita) | `LLM_MODEL=openai/gpt-oss-120b`; o cualquier API compatible con OpenAI |
| Voz y visión | Groq Whisper + Gemini | `WHISPER_MODEL`, `VISION_MODEL`, `GEMINI_API_KEY` |
| Automatizaciones | n8n | `TAREAS_API_KEY`, `PANEL_SECRET`, `PUBLIC_URL` |

Si algo falla: `/health` debe responder `ok`; revisa los logs de Render (los errores de envío a Meta aparecen como `Error enviando a WhatsApp`).


## Conectar WhatsApp (número de prueba gratis de Meta)
1. En [Meta for Developers](https://developers.facebook.com/), crea una app de tipo *Business* y agrega el producto **WhatsApp**.
2. Copia el token temporal y el *Phone number ID* en `WHATSAPP_TOKEN` y `WHATSAPP_PHONE_NUMBER_ID`, y el *App secret* (Configuración > Básica) en `WHATSAPP_APP_SECRET`.
3. Expón la API (Render o, en local, un túnel como `cloudflared`) y registra `https://<tu-dominio>/webhook` con tu `WHATSAPP_VERIFY_TOKEN`. Suscríbete al campo `messages`.
4. Agrega tu número como destinatario de prueba y escríbele al número de Meta.


## Automatizaciones

n8n solo orquesta: dos disparadores programados llaman a endpoints de la API protegidos con la cabecera `X-API-Key`. El cálculo y el envío viven en la API (`app/reportes.py`), así que están cubiertos por tests.

| Flujo | Cuándo | Qué hace |
|---|---|---|
| `POST /tareas/resumen-semanal` | Lunes 8:00 (Bogotá) | Gastos de la semana anterior, variación frente a la previa y top 3 de categorías |
| `POST /tareas/alertas` | Todos los días 19:00 | Avisa si una categoría supera 1,5 veces su promedio semanal de las 4 semanas previas (mínimo $50.000) y si un presupuesto va en 80 % o más |
| `GET /health` | Cada 10 min, 7:00–22:00 | Mantiene despierto el plan gratis de Render en horas de uso |

Restricción de WhatsApp: el texto libre solo se puede enviar dentro de las 24 h siguientes al último mensaje del usuario. Por eso las tareas solo escriben a quien está dentro de esa ventana y reportan cuántos quedaron fuera (`fuera_de_ventana`). Si se define `WHATSAPP_PLANTILLA_RESUMEN`, el resumen semanal llega a todos con una plantilla aprobada por Meta (ver [la plantilla](plantilla-resumen-semanal.md)).

**En producción las tareas las dispara GitHub Actions** (`.github/workflows/tareas.yml`), gratis y sin servidor extra: llama a los mismos endpoints con los mismos horarios y solo necesita el secreto `TAREAS_API_KEY` en el repositorio. El flujo de n8n queda como alternativa visual.

Para usar el flujo de n8n:
1. Levanta n8n con `docker compose -f n8n/docker-compose.yml up -d` (o usa n8n Cloud).
2. Importa `n8n/finanzas-tareas.json`.
3. Crea una credencial *Header Auth* llamada `Finanzas API key`, con nombre `X-API-Key` y como valor tu `TAREAS_API_KEY`.

**Panel web:** al escribir `panel`, el bot responde con un enlace firmado con HMAC que caduca en 24 h. No hay cuentas ni contraseñas, el token solo identifica al usuario interno (nunca el teléfono) y la página lo borra de la barra de direcciones al abrirse. Tiene selector de periodo, indicadores con variación frente al periodo anterior, ritmo de gasto acumulado, categorías, buscador con filtros y exportación a CSV (Chart.js).

## Detalles de funcionamiento

- **Montos colombianos:** entiende `45.000`, `45k`, `45 lucas`, `1,5 millones`, `2 palos` y `1 millón 200 mil`.
- **Notas de voz y recibos:** Whisper (Groq) transcribe las notas de voz y Gemini lee las fotos. El texto pasa por el mismo agente, así que el monto se valida con las mismas reglas que un mensaje escrito.
- **LLM con salvaguardas:** la salida es JSON validado con Pydantic. Si el modelo inventa un monto, falla o no responde, se usan las reglas.
- **Privacidad:** el teléfono se identifica con un hash con sal. Para los mensajes programados se guarda cifrado con Fernet, nunca en claro.
- **Idempotencia:** el identificador del mensaje es único en la base de datos, así que un reintento de Meta no duplica el registro.
- **RAG con pgvector:** la base de conocimiento (`conocimiento/*.md`) se divide por secciones, se vectoriza con Gemini (`gemini-embedding-001`, 384 dimensiones, capa gratuita) y se guarda en Postgres con índice HNSW.
- **Búsqueda semántica de movimientos:** cada gasto se indexa al registrarlo, en una colección separada por usuario. «busca lo del cine» encuentra «salida con amigos al cinema».
- **Presupuestos por categoría:** al registrar un gasto, el bot muestra cuánto llevas del tope del mes y avisa desde el 80 %.
- **Límites:** 20 mensajes cada 10 minutos por usuario y reintentos ante el error 429 del LLM. Fuera de la ventana de 24 h de WhatsApp se usa una plantilla aprobada.
- **Servicio despierto:** un ping de n8n evita que Render se duerma durante el día.
- **Demo web:** cada visita recibe una base SQLite en memoria, copiada de una plantilla con dos meses de gastos de ejemplo. Nada se escribe en Postgres. Las notas de voz y las fotos se limitan a 3 por sesión y 50 al día, porque usan la misma cuota gratuita que el bot.
