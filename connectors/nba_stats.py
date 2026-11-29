"""Conectores de estadísticas: NBA (nba_api) y sintético."""
from __future__ import annotations

from connectors.base import Connector
from core.registry import CONNECTORS


@CONNECTORS.register("nba_api", kind="stats", description="Game logs oficiales (stats.nba.com vía nba_api)")
class NbaApi(Connector):
    kind = "stats"

    def fetch(self, seasons=None, refresh=False, **kw):
        from data import nba_reader
        seasons = seasons or self.options.get("seasons") or ["2025-26"]
        return nba_reader.load_seasons(list(seasons), refresh=refresh)

    def health(self) -> dict:
        try:
            import nba_api  # noqa: F401
        except ImportError:
            return {"ok": False, "detail": "pip install nba_api"}
        return {"ok": True, "detail": "nba_api instalado"}


@CONNECTORS.register("synthetic", kind="stats", description="Datos sintéticos para pruebas sin red")
class Synthetic(Connector):
    kind = "stats"

    def fetch(self, seasons=2, seed=7, **kw):
        from data import nba_reader, synthetic
        n = seasons if isinstance(seasons, int) else 2
        return nba_reader.normalize(synthetic.generate(seasons=n, seed=seed))


@CONNECTORS.register("csv_cache", kind="stats",
                     description="Game logs desde un CSV versionado (descargado localmente con nba_api)")
class CsvCache(Connector):
    """stats.nba.com suele bloquear IPs de nubes (incluido GitHub Actions).
    Solución: descarga en tu máquina con `python pipeline.py export-cache`
    y versiona data/gamelog.csv; este conector lo lee."""
    kind = "stats"

    def _path(self):
        import os
        return self.options.get("path") or os.environ.get("GAMELOG_CSV", "data/gamelog.csv")

    def fetch(self, **kw):
        import os

        import pandas as pd

        from data import nba_reader
        path = self._path()
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        return nba_reader.normalize(pd.read_csv(path))

    def health(self) -> dict:
        import os
        p = self._path()
        return {"ok": os.path.exists(p), "detail": p if os.path.exists(p) else f"sin archivo ({p})"}
