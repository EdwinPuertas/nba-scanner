"""Interfaz común de conectores (fuentes de datos). Solo librería estándar.

Para agregar una fuente nueva, crea connectors/mi_fuente.py:

    from connectors.base import Connector
    from core.registry import CONNECTORS

    @CONNECTORS.register("mi_fuente", kind="injuries")
    class MiFuente(Connector):
        requires_env = ["MI_FUENTE_KEY"]

        def fetch(self, **kw):
            ...  # devuelve una lista de dicts o un DataFrame

Tipos (kind): "stats" (game logs), "odds" (líneas de props),
"injuries" (reporte de lesiones).
"""
from __future__ import annotations

import os
import time


class Connector:
    kind = "generic"
    requires_env: list[str] = []

    def __init__(self, **options):
        self.options = options

    def missing_env(self) -> list[str]:
        return [k for k in self.requires_env if not os.environ.get(k)]

    def available(self) -> bool:
        return not self.missing_env()

    def fetch(self, **kw):
        raise NotImplementedError

    def health(self) -> dict:
        """Estado para el panel de monitoreo."""
        missing = self.missing_env()
        if missing:
            return {"ok": False, "detail": f"faltan variables: {', '.join(missing)}"}
        return {"ok": True, "detail": "configurado"}

    def timed_fetch(self, **kw):
        t0 = time.time()
        data = self.fetch(**kw)
        return data, round(time.time() - t0, 2)
