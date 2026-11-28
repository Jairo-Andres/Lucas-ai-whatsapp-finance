"""Fase 6: el clasificador clásico entrena y evalúa sin LLM."""

import pytest

pytest.importorskip("sklearn")

from evals import ml  # noqa: E402


def test_modelo_clasifica_y_holdout_sin_llm():
    h = ml.evaluar_holdout(llm=None)
    assert len(h["reales"]) == 115
    assert set(h["resultados"]) == {"reglas", "TF-IDF + LR (40 ejemplos)"}


def test_validacion_cruzada():
    cv = ml.validacion_cruzada(pliegues=3)
    assert 0 <= cv["exactitud"][0] <= 1
