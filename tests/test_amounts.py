import pytest

from app.amounts import extraer_monto


@pytest.mark.parametrize("texto, esperado", [
    ("45000", 45_000),
    ("$45.000", 45_000),
    ("almuerzo 18.500", 18_500),
    ("1.200.000", 1_200_000),
    ("45k", 45_000),
    ("45 K de taxi", 45_000),
    ("45 mil", 45_000),
    ("45 lucas", 45_000),
    ("una luca", None),
    ("1 luca", 1_000),
    ("1,5 millones", 1_500_000),
    ("1.5M", 1_500_000),
    ("2 palos", 2_000_000),
    ("un millón", 1_000_000),
    ("1 millón 200 mil", 1_200_000),
    ("2 millones y 300 mil", 2_300_000),
    ("$12.990,50", 12_990),
    ("café sin número", None),
    ("0 pesos", None),
])
def test_extraer_monto(texto, esperado):
    assert extraer_monto(texto) == esperado


def test_toma_el_primer_monto_si_no_se_combinan():
    assert extraer_monto("taxi 15 mil y almuerzo 20 mil") == 15_000


def test_no_confunde_palabras_que_empiezan_por_m():
    assert extraer_monto("45 mas el domicilio") == 45
