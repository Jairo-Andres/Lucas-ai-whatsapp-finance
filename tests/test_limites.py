from app.limites import Limitador


class Reloj:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_bloquea_tras_el_maximo_y_avisa_una_vez():
    reloj = Reloj()
    lim = Limitador(maximo=3, ventana_s=60, reloj=reloj)
    assert [lim.permitir("a") for _ in range(3)] == [(True, False)] * 3
    assert lim.permitir("a") == (False, True)
    assert lim.permitir("a") == (False, False)
    assert lim.permitir("b") == (True, False)  # cada usuario tiene su propio cupo


def test_la_ventana_se_libera_con_el_tiempo():
    reloj = Reloj()
    lim = Limitador(maximo=2, ventana_s=60, reloj=reloj)
    lim.permitir("a"), lim.permitir("a")
    assert lim.permitir("a")[0] is False
    reloj.t = 61
    assert lim.permitir("a") == (True, False)
