import json
from pathlib import Path

import pytest

from app import agent, rag
from app.embeddings import HashEmbedder, coseno
from app.vectores import AlmacenVectorial

PREGUNTAS = [json.loads(l) for l in (Path(__file__).parent / "data" / "preguntas_rag.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


@pytest.fixture
def almacen(session_factory):
    with session_factory() as s:
        a = AlmacenVectorial(s, HashEmbedder())
        rag.ingestar(a)
        yield a


def test_cada_documento_tiene_fuente_y_fragmentos():
    fragmentos = rag.leer_carpeta()
    assert len(fragmentos) >= 10
    assert all(f.fuente and f.url.startswith("https://") and len(f.texto) > 80 for f in fragmentos)
    assert len({f.id for f in fragmentos}) == len(fragmentos)


def test_embeddings_normalizados_y_parecidos_por_significado():
    e = HashEmbedder()
    a, b, c = e.vectorizar(["gastos hormiga", "gasto hormiga diario", "capital de Australia"])
    assert abs(coseno(a, a) - 1) < 1e-9
    assert coseno(a, b) > coseno(a, c)


def test_ingesta_es_idempotente(almacen):
    n1 = rag.ingestar(almacen)
    n2 = rag.ingestar(almacen)
    assert n1 == n2 and len(almacen.buscar(rag.COLECCION_DOCS, "x", k=100)) == n1


def test_recuperacion_hash_supera_linea_base(almacen):
    """Línea base con embeddings simples; fastembed se mide en evals (descarga el modelo)."""
    con_respuesta = [p for p in PREGUNTAS if p["esperado"]]
    hits = sum(any(r.ref == p["esperado"] for r in almacen.buscar(rag.COLECCION_DOCS, p["pregunta"], k=3)) for p in con_respuesta)
    assert hits / len(con_respuesta) >= 0.6


def test_respuesta_extractiva_cita_la_fuente(almacen):
    r = rag.responder_pregunta("¿qué son los gastos hormiga?", almacen, llm=None)
    assert "gastos pequeños y frecuentes" in r and "📚 Conceptos básicos" in r


def test_pregunta_fuera_de_tema_no_inventa(almacen, monkeypatch):
    # Con embeddings hash el umbral real no discrimina; se sube para probar la lógica de rechazo.
    monkeypatch.setitem(rag.UMBRAL, "hash", 0.5)
    assert "No tengo información" in rag.responder_pregunta("¿quién ganó el partido de anoche?", almacen, None)


class LLMFalso:
    def __init__(self, respuesta):
        self.respuesta, self.prompt = respuesta, None

    def completar_json(self, sistema, usuario):
        self.prompt = usuario
        return self.respuesta


def test_respuesta_con_llm_incluye_solo_fuentes_citadas(almacen):
    llm = LLMFalso('{"respuesta": "Son gastos pequeños que se acumulan.", "citas": [1]}')
    r = rag.responder_pregunta("¿qué son los gastos hormiga?", almacen, llm)
    assert r.startswith("Son gastos pequeños") and "📚" in r
    assert "[1]" in llm.prompt  # el contexto se envía numerado


@pytest.mark.parametrize("respuesta", [
    '{"respuesta": "Algo", "citas": [99]}',  # cita inexistente
    '{"respuesta": "Algo", "citas": []}',  # sin citas
    "no es json",
])
def test_respuesta_del_llm_sin_citas_validas_cae_a_extractiva(almacen, respuesta):
    r = rag.responder_pregunta("¿qué son los gastos hormiga?", almacen, LLMFalso(respuesta))
    assert "gastos pequeños y frecuentes" in r


def test_preguntar_por_el_agente(session_factory):
    with session_factory() as s:
        rag.ingestar(AlmacenVectorial(s, HashEmbedder()))
        r = agent.responder(s, "57", "p1", "¿cómo borro un registro equivocado?", None, HashEmbedder())
    assert "deshacer" in r.lower()


def test_buscar_movimientos_solo_del_usuario(session_factory):
    e = HashEmbedder()
    with session_factory() as s:
        for i, m in enumerate(["cine con amigos 40 mil", "droguería acetaminofén 8 mil", "taxi 12 mil"]):
            agent.responder(s, "571", f"a{i}", m, None, e)
        agent.responder(s, "572", "b1", "cine solo 30 mil", None, e)
        r = agent.responder(s, "571", "q1", "busca lo del cine", None, e)
        assert "cine con amigos" in r.splitlines()[1] and "$40.000" in r
        assert "cine solo" not in r


def test_deshacer_quita_el_movimiento_del_indice(session_factory):
    e = HashEmbedder()
    with session_factory() as s:
        agent.responder(s, "57", "x1", "cine 40 mil", None, e)
        agent.responder(s, "57", "x2", "deshacer", None, e)
        assert "No encontré" in agent.responder(s, "57", "x3", "busca cine", None, e)


def test_gemini_embedder_normaliza_y_recorta_dimensiones():
    import httpx

    from app.embeddings import DIMENSIONES, GeminiEmbedder

    def responder(request):
        cuerpo = json.loads(request.content)
        assert request.headers["x-goog-api-key"] == "clave-falsa"
        assert all(r["outputDimensionality"] == DIMENSIONES for r in cuerpo["requests"])
        return httpx.Response(200, json={"embeddings": [{"values": [3.0, 4.0] + [0.0] * (DIMENSIONES - 2)}
                                                        for _ in cuerpo["requests"]]})

    e = GeminiEmbedder("clave-falsa")
    e._http = httpx.Client(transport=httpx.MockTransport(responder), headers={"x-goog-api-key": "clave-falsa"})
    v = e.vectorizar(["a", "b"])
    assert len(v) == 2 and abs(v[0][0] - 0.6) < 1e-9 and abs(coseno(v[0], v[0]) - 1) < 1e-9


def test_consulta_pgvector_compila_con_operador_coseno():
    """La rama de Postgres no corre en los tests (SQLite); se verifica el SQL que genera."""
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    from app.vectores import Vector_, distancia_coseno

    d = distancia_coseno([0.1] * 384)
    sql = str(select(Vector_.ref, d).order_by(d).compile(dialect=postgresql.psycopg.dialect()))
    assert "vectores.embedding <=> %(param_1)s" in sql and "ORDER BY" in sql
