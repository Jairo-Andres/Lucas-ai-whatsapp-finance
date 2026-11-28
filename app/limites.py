"""Límite de mensajes por usuario (ventana deslizante en memoria).

Protege las cuotas gratuitas (Groq, Gemini, WhatsApp) de un usuario que envía
mensajes en ráfaga. En memoria basta: la app corre en una sola instancia.
"""

import threading
import time
from collections import defaultdict, deque


class Limitador:
    def __init__(self, maximo: int = 20, ventana_s: float = 600, reloj=time.monotonic):
        self.maximo, self.ventana_s, self._reloj = maximo, ventana_s, reloj
        self._eventos: dict[str, deque[float]] = defaultdict(deque)
        self._avisados: set[str] = set()
        self._candado = threading.Lock()

    def permitir(self, clave: str) -> tuple[bool, bool]:
        """(permitido, avisar). `avisar` es True solo la primera vez que se bloquea en la ráfaga,
        para responder una sola vez en lugar de ignorar en silencio o responder a cada mensaje."""
        ahora = self._reloj()
        with self._candado:
            eventos = self._eventos[clave]
            while eventos and ahora - eventos[0] > self.ventana_s:
                eventos.popleft()
            if len(eventos) < self.maximo:
                eventos.append(ahora)
                self._avisados.discard(clave)
                return True, False
            avisar = clave not in self._avisados
            self._avisados.add(clave)
            return False, avisar
