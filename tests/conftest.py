import os

# Antes de importar la app: config de prueba, sin servicios externos.
os.environ.update({
    "DATABASE_URL": "sqlite://",
    "WHATSAPP_APP_SECRET": "secreto-de-prueba",
    "WHATSAPP_VERIFY_TOKEN": "token-de-prueba",
    "LLM_API_KEY": "",
    "WHATSAPP_TOKEN": "",
})

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import db


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    db.iniciar_bd(engine)
    return sessionmaker(engine, expire_on_commit=False)
