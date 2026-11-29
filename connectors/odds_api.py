"""Conectores de líneas de props.

- odds_api: The Odds API (https://the-odds-api.com), requiere ODDS_API_KEY.
  Cada evento consultado gasta créditos del plan.
- lines_csv: archivo CSV propio (formato en examples/lines_template.csv).

Ambos devuelven una lista de dicts:
  {date, player_name, stat, line, over_odds, under_odds, bookmaker}
"""
from __future__ import annotations

import csv
import json
import os
import urllib.parse
import urllib.request

from connectors.base import Connector
from core.registry import CONNECTORS

MARKETS = {"PTS": "player_points", "REB": "player_rebounds", "AST": "player_assists",
           "FG3M": "player_threes", "PRA": "player_points_rebounds_assists"}
BASE = "https://api.the-odds-api.com/v4/sports/basketball_nba"


def _get(url: str, params: dict) -> object:
    with urllib.request.urlopen(f"{url}?{urllib.parse.urlencode(params)}", timeout=30) as r:
        return json.loads(r.read().decode())


@CONNECTORS.register("odds_api", kind="odds", description="Líneas de props en vivo (The Odds API)")
class OddsApi(Connector):
    kind = "odds"
    requires_env = ["ODDS_API_KEY"]

    def fetch(self, stat="PTS", regions="us", max_events=None, **kw):
        key = os.environ["ODDS_API_KEY"]
        market = MARKETS[stat]
        events = _get(f"{BASE}/events", {"apiKey": key})
        out = []
        for ev in events[: max_events or len(events)]:
            data = _get(f"{BASE}/events/{ev['id']}/odds",
                        {"apiKey": key, "regions": regions, "markets": market, "oddsFormat": "american"})
            for bk in data.get("bookmakers", []):
                for mk in bk.get("markets", []):
                    pairs: dict = {}
                    for o in mk.get("outcomes", []):
                        k = (o.get("description"), o.get("point"))
                        pairs.setdefault(k, {})[o["name"].lower()] = o["price"]
                    for (player, point), prices in pairs.items():
                        if "over" in prices and "under" in prices and point is not None:
                            out.append({"date": ev["commence_time"][:10], "player_name": player,
                                        "stat": stat, "line": float(point),
                                        "over_odds": prices["over"], "under_odds": prices["under"],
                                        "bookmaker": bk["key"], "home_team": ev.get("home_team"),
                                        "away_team": ev.get("away_team")})
        return out


@CONNECTORS.register("lines_csv", kind="odds", description="Líneas desde un CSV propio")
class LinesCsv(Connector):
    kind = "odds"

    def fetch(self, path=None, stat=None, **kw):
        path = path or self.options.get("path") or os.environ.get("LINES_CSV")
        if not path or not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        return [r for r in rows if not stat or r["stat"].upper() == stat]

    def health(self) -> dict:
        path = self.options.get("path") or os.environ.get("LINES_CSV")
        ok = bool(path and os.path.exists(path))
        return {"ok": ok, "detail": path if ok else "define LINES_CSV con la ruta del archivo"}
