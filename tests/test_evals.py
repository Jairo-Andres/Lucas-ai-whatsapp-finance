from evals import run


class LLMEco:
    """LLM falso que acierta en extracción y responde 'ayuda' en intención."""

    def completar_json(self, sistema, usuario):
        if "Clasifica" in sistema:
            return '{"intencion": "ayuda"}'
        return '{"tipo": "gasto", "monto": 1, "descripcion": "x", "categoria": "otros"}'


def test_evaluacion_de_reglas_supera_umbrales():
    r = run.evaluar(None)
    assert all(r["precision"][m] >= u for m, u in run.UMBRALES.items())


def test_solo_llm_mide_al_modelo_sin_salvaguardas():
    r = run.evaluar(LLMEco(), puro=True)
    assert r["precision"]["monto"] == 0  # siempre devuelve 1 peso
    assert 0 < r["precision"]["intencion"] < 1


def test_informe_incluye_cada_variante():
    texto = run.informe({"reglas": run.evaluar(None)})
    assert "| monto | 100% |" in texto
