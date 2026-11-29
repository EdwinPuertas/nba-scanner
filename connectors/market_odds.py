"""Cuotas de mercado por partido (moneyline) para usar como feature y como votante.

Fuentes (probadas desde GitHub Actions el 2026-11-29):

- espn_odds  (sin clave): API "core" de ESPN. Para cada partido guarda las cuotas
  de apertura y cierre del proveedor principal (DraftKings; en temporadas
  anteriores, ESPN BET). Sirve para el HISTORIAL y para los próximos partidos.
      sports.core.api.espn.com/v2/sports/basketball/leagues/nba/events/{id}/competitions/{id}/odds
- kalshi     (sin clave): mercado de predicción regulado (CFTC). Precio del
  contrato "gana X" = probabilidad implícita. Solo próximos partidos.
- the_odds_api (ODDS_API_KEY): moneyline de varias casas para próximos partidos.
  El historial es de pago.

Todas devuelven por partido: p_home sin margen (normalizada), cuotas y fuente.
"""
from __future__ import annotations

import csv
import json
import os
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from connectors.base import Connector
from connectors.espn import HEADERS
from core.registry import CONNECTORS

CORE_ODDS = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/events/{0}/competitions/{0}/odds"
SKIP_PROVIDERS = {"59"}          # "ESPN Bet - Live Odds": cuotas en vivo, no previas al partido
FIELDS = ["game_id", "provider", "ml_home_open", "ml_away_open", "ml_home_close", "ml_away_close",
          "spread_home", "total", "p_home_open", "p_home_close", "final", "fetched_at"]


def _get(url, timeout=30, headers=None):
    req = urllib.request.Request(url, headers=headers or HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def american(v):
    """'+453' | '-486' | 453 | 'EVEN' -> float americana o None."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v) if v != 0 else None
    s = str(v).strip().upper()
    if s in ("EVEN", "EV", "PK"):
        return 100.0
    try:
        f = float(s.replace("+", ""))
        return f if f != 0 else None
    except ValueError:
        return None


def implied(ml):
    if ml is None:
        return None
    return 100.0 / (ml + 100.0) if ml > 0 else -ml / (-ml + 100.0)


def no_vig(ml_home, ml_away):
    ph, pa = implied(ml_home), implied(ml_away)
    if ph is None or pa is None or ph + pa <= 0:
        return None
    return ph / (ph + pa)


def _ml(side: dict, when: str):
    node = (side.get(when) or {}).get("moneyLine") or {}
    return american(node.get("american") or node.get("alternateDisplayValue"))


def parse_core_odds(d: dict) -> dict | None:
    """Elige el proveedor previo al partido de mayor prioridad y extrae apertura/cierre."""
    items = [it for it in d.get("items", [])
             if str((it.get("provider") or {}).get("id")) not in SKIP_PROVIDERS
             and "live" not in str((it.get("provider") or {}).get("name", "")).lower()]
    if not items:
        return None
    items.sort(key=lambda it: -int((it.get("provider") or {}).get("priority", 0) or 0))
    for it in items:
        h, a = it.get("homeTeamOdds") or {}, it.get("awayTeamOdds") or {}
        hc, ac = _ml(h, "close"), _ml(a, "close")
        if hc is None or ac is None:                     # partido sin cerrar: usa la actual
            hc, ac = _ml(h, "current") or american(h.get("moneyLine")), _ml(a, "current") or american(a.get("moneyLine"))
        ho, ao = _ml(h, "open"), _ml(a, "open")
        if hc is None and ho is None:
            continue
        spread = it.get("spread")
        return {"provider": (it.get("provider") or {}).get("name"),
                "ml_home_open": ho, "ml_away_open": ao, "ml_home_close": hc, "ml_away_close": ac,
                "spread_home": float(spread) if isinstance(spread, (int, float)) else None,
                "total": it.get("overUnder"),
                "p_home_open": no_vig(ho, ao), "p_home_close": no_vig(hc, ac)}
    return None


@CONNECTORS.register("espn_odds", kind="market",
                     description="Cuotas de apertura y cierre (DraftKings / ESPN BET) vía ESPN, sin clave")
class EspnOdds(Connector):
    kind = "market"

    def _path(self):
        return self.options.get("path") or os.environ.get("ESPN_ODDS_CSV", "data/espn_odds.csv")

    def _load(self):
        p = self._path()
        if not os.path.exists(p):
            return {}
        with open(p, encoding="utf-8") as f:
            return {r["game_id"]: r for r in csv.DictReader(f)}

    def _save(self, rows):
        p = self._path()
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            for r in sorted(rows.values(), key=lambda x: x["game_id"]):
                w.writerow({k: r.get(k) for k in FIELDS})

    def fetch(self, games=None, workers: int = 16, max_new: int | None = None, **kw):
        """games: DataFrame con game_id y status. Pide los terminados que faltan
        (una vez: ya no cambian) y siempre refresca los próximos."""
        cache = self._load()
        if games is None:
            return cache
        todo = []
        for gid, st in zip(games["game_id"].astype(str), games["status"]):
            c = cache.get(gid)
            if st != 3 or c is None or c.get("final") not in ("1", 1, True, "True"):
                todo.append((gid, st == 3))
        # sin caché previo, primero los más recientes
        todo = todo[::-1][: max_new] if max_new else todo[::-1]
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")

        def one(item):
            gid, final = item
            try:
                parsed = parse_core_odds(_get(CORE_ODDS.format(gid)))
                return gid, final, parsed, None
            except Exception as exc:
                return gid, final, None, f"{gid}: {type(exc).__name__}"

        errors, got = [], 0
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for gid, final, parsed, err in ex.map(one, todo):
                if err:
                    errors.append(err)
                    continue
                row = {"game_id": gid, "final": int(final), "fetched_at": now, **(parsed or {})}
                cache[gid] = row
                got += parsed is not None
        self._save(cache)
        self.last_fetch_stats = {"requested": len(todo), "with_odds": got, "errors": errors[:10],
                                 "cached": len(cache)}
        return cache

    def health(self):
        p = self._path()
        return {"ok": True, "detail": f"caché {p}" if os.path.exists(p) else "sin caché aún"}


@CONNECTORS.register("kalshi", kind="market",
                     description="Mercado de predicción Kalshi (CFTC): precio del contrato = probabilidad, sin clave")
class Kalshi(Connector):
    kind = "market"
    BASE = "https://api.elections.kalshi.com/trade-api/v2"
    SERIES = os.environ.get("KALSHI_NBA_SERIES", "KXNBAGAME")

    def fetch(self, **kw):
        """Lista de {event, team, prob}. El equipo sale del ticker
        (KXNBAGAME-26DEC02MINLAC-LAC → LAC): el subtítulo es ambiguo ("Los Angeles C")."""
        from connectors.espn import tri
        out, cursor = [], ""
        for _ in range(10):
            q = {"series_ticker": self.SERIES, "status": "open", "limit": 1000}
            if cursor:
                q["cursor"] = cursor
            d = _get(f"{self.BASE}/markets?{urllib.parse.urlencode(q)}", headers={"Accept": "application/json"})
            out += d.get("markets", [])
            cursor = d.get("cursor")
            if not cursor:
                break
        res = []
        for m in out:
            ticker = str(m.get("ticker", ""))
            team = tri(ticker.rsplit("-", 1)[-1]) if "-" in ticker else None
            price = kalshi_price(m)
            if team and price is not None:
                res.append({"team": team, "event": m.get("event_ticker"), "ticker": ticker, "prob": price,
                            "close_time": m.get("close_time"), "volume": m.get("volume")})
        self.last_fetch_stats = {"markets": len(out), "with_price": len(res)}
        return res


def _price(m, base):
    """Kalshi publica precios en centavos (yes_bid) o en dólares (yes_bid_dollars)."""
    for k, scale in ((f"{base}_dollars", 1.0), (base, 100.0)):
        v = m.get(k)
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if v > 0:
            return v / scale
    return None


def kalshi_price(m):
    bid, ask = _price(m, "yes_bid"), _price(m, "yes_ask")
    if bid is not None and ask is not None and ask >= bid:
        p = (bid + ask) / 2
    else:
        p = _price(m, "last_price")
    return p if p is not None and 0 < p < 1 else None


@CONNECTORS.register("the_odds_api_h2h", kind="market",
                     description="Moneyline de varias casas (The Odds API). Requiere ODDS_API_KEY; historial de pago")
class TheOddsApiH2H(Connector):
    kind = "market"
    requires_env = ["ODDS_API_KEY"]

    def fetch(self, regions="us", **kw):
        from agents.teams import TEAMS
        q = {"apiKey": os.environ["ODDS_API_KEY"], "regions": regions, "markets": "h2h", "oddsFormat": "american"}
        evs = _get("https://api.the-odds-api.com/v4/sports/basketball_nba/odds?" + urllib.parse.urlencode(q),
                   headers={"Accept": "application/json"})
        res = []
        for ev in evs:
            h, a = TEAMS.get(ev.get("home_team")), TEAMS.get(ev.get("away_team"))
            probs = []
            for bk in ev.get("bookmakers", []):
                for mk in bk.get("markets", []):
                    prices = {o["name"]: o["price"] for o in mk.get("outcomes", [])}
                    p = no_vig(american(prices.get(ev.get("home_team"))), american(prices.get(ev.get("away_team"))))
                    if p is not None:
                        probs.append(p)
            if h and a and probs:
                res.append({"home": h, "away": a, "commence": ev.get("commence_time"),
                            "p_home": sum(probs) / len(probs), "books": len(probs)})
        return res
