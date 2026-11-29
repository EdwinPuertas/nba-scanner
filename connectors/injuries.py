"""Conector de lesiones.

injuries_file: lee un JSON o CSV con el reporte de lesiones:
    player_name, team, status (out|doubtful|questionable|probable|available), note

Es el punto de entrada para un agente que lea el reporte oficial de la NBA
(PDF) o noticias y escriba este archivo. El chequeo "lesiones" y la bandera
JUGADOR_DUDOSO lo usan cuando está disponible.
"""
from __future__ import annotations

import csv
import json
import os

from connectors.base import Connector
from core.registry import CONNECTORS


@CONNECTORS.register("injuries_file", kind="injuries", description="Reporte de lesiones desde JSON/CSV")
class InjuriesFile(Connector):
    kind = "injuries"

    def _path(self):
        return self.options.get("path") or os.environ.get("INJURIES_FILE", "data/injuries.json")

    def fetch(self, **kw):
        path = self._path()
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            if path.endswith(".csv"):
                return list(csv.DictReader(f))
            return json.load(f)

    def health(self) -> dict:
        p = self._path()
        return {"ok": os.path.exists(p), "detail": p if os.path.exists(p) else f"sin archivo ({p})"}
