import os
from dataclasses import dataclass, field


def _env(nombre: str, defecto: str = "") -> str:
    return os.environ.get(nombre, defecto)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///./finanzas.db"))
    db_schema: str = field(default_factory=lambda: _env("DB_SCHEMA", "finanzas_lucasia"))
    whatsapp_token: str = field(default_factory=lambda: _env("WHATSAPP_TOKEN"))
    whatsapp_phone_number_id: str = field(default_factory=lambda: _env("WHATSAPP_PHONE_NUMBER_ID"))
    # Solo en modo de prueba de Meta: la lista de destinatarios autorizados exige el número,
    # y Meta puede enviar únicamente el ID de usuario (BSUID). Se responde a este número.
    whatsapp_destino_prueba: str = field(default_factory=lambda: _env("WHATSAPP_DESTINO_PRUEBA"))
    whatsapp_app_secret: str = field(default_factory=lambda: _env("WHATSAPP_APP_SECRET"))
    whatsapp_verify_token: str = field(default_factory=lambda: _env("WHATSAPP_VERIFY_TOKEN"))
    graph_api_version: str = field(default_factory=lambda: _env("GRAPH_API_VERSION", "v23.0"))
    llm_api_key: str = field(default_factory=lambda: _env("LLM_API_KEY"))
    llm_base_url: str = field(default_factory=lambda: _env("LLM_BASE_URL", "https://api.groq.com/openai/v1"))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "openai/gpt-oss-120b"))
    whisper_model: str = field(default_factory=lambda: _env("WHISPER_MODEL", "whisper-large-v3-turbo"))
    vision_model: str = field(default_factory=lambda: _env("VISION_MODEL", "gemini-3.1-flash-lite"))
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    embeddings: str = field(default_factory=lambda: _env("EMBEDDINGS", "hash"))
    # Fase 5: tareas programadas (n8n) y panel web.
    tareas_api_key: str = field(default_factory=lambda: _env("TAREAS_API_KEY"))
    # Plantilla aprobada en WhatsApp Manager para el resumen semanal fuera de la ventana de 24 h
    # (ver docs/plantilla-resumen-semanal.md). Vacío = solo se escribe dentro de la ventana.
    plantilla_resumen: str = field(default_factory=lambda: _env("WHATSAPP_PLANTILLA_RESUMEN"))
    panel_secret: str = field(default_factory=lambda: _env("PANEL_SECRET"))
    public_url: str = field(default_factory=lambda: _env("PUBLIC_URL", "http://localhost:8000"))
    phone_hash_salt: str = field(default_factory=lambda: _env("PHONE_HASH_SALT", "solo-para-desarrollo"))


settings = Settings()
