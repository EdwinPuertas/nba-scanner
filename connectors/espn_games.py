"""Conector espn_games: resultados de partidos por equipo, varias temporadas.

Usa el scoreboard público de ESPN (responde desde GitHub Actions). Descarga
en paralelo un día por petición y guarda un caché incremental:

    data/espn_games.csv         un partido por fila (local, visitante, marcador, estado)
    data/espn_games_dates.json  días ya descargados y cerrados (no se vuelven a pedir)

Temporadas: NBA_HISTORY_SEASONS (por defecto 3: la actual y las 2 anteriores).
Incluye temporada regular y playoffs; excluye pretemporada y All-Star.
"""
from __future__ import annotations

import csv
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from connectors.base import Connector
from connectors.espn import ET, SCOREBOARD, get_json, season_start, tri
from core.registry import CONNECTORS

FIELDS = ["game_id", "date", "season", "season_type", "home", "away", "home_pts", "away_pts", "status", "time_utc"]
NBA_TEAMS = {"ATL", "BOS", "BKN", "CHA", "CHI", "CLE", "DAL", "DEN", "DET", "GSW", "HOU", "IND", "LAC", "LAL",
             "MEM", "MIA", "MIL", "MIN", "NOP", "NYK", "OKC", "ORL", "PHI", "PHX", "POR", "SAC", "SAS", "TOR",
             "UTA", "WAS"}


def parse_games(sb: dict) -> list[dict]:
    out = []
    for ev in sb.get("events", []):
        season = ev.get("season") or {}
        if season.get("type") not in (2, 3):
            continue
        comp = (ev.get("competitions") or [{}])[0]
        side = {}
        for c in comp.get("competitors", []):
            side[c.get("homeAway")] = (tri((c.get("team") or {}).get("abbreviation")), c.get("score"))
        if "home" not in side or "away" not in side:
            continue
        (h, hs), (a, as_) = side["home"], side["away"]
        if h not in NBA_TEAMS or a not in NBA_TEAMS:
            continue
        st = ((ev.get("status") or {}).get("type") or {})
        status = 3 if st.get("completed") else (2 if st.get("state") == "in" else 1)
        dt = datetime.fromisoformat(ev["date"].replace("Z", "+00:00")).astimezone(ET)
        out.append({
            "game_id": str(ev["id"]), "date": dt.date().isoformat(), "season": season.get("year"),
            "season_type": season.get("type"), "home": h, "away": a,
            "home_pts": int(float(hs)) if status == 3 and hs not in (None, "") else "",
            "away_pts": int(float(as_)) if status == 3 and as_ not in (None, "") else "",
            "status": status, "time_utc": ev["date"],
        })
    return out


@CONNECTORS.register("espn_games", kind="games",
                     description="Resultados por equipo de varias temporadas (scoreboard ESPN, en paralelo)")
class EspnGames(Connector):
    kind = "games"

    def _paths(self):
        base = self.options.get("dir") or os.environ.get("ESPN_GAMES_DIR", "data")
        return os.path.join(base, "espn_games.csv"), os.path.join(base, "espn_games_dates.json")

    def _load(self):
        csv_p, dates_p = self._paths()
        games, done = {}, set()
        if os.path.exists(csv_p):
            with open(csv_p, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    games[r["game_id"]] = r
        if os.path.exists(dates_p):
            with open(dates_p, encoding="utf-8") as f:
                done = set(json.load(f))
        return games, done

    def _save(self, games: dict, done: set):
        csv_p, dates_p = self._paths()
        os.makedirs(os.path.dirname(csv_p) or ".", exist_ok=True)
        rows = sorted(games.values(), key=lambda r: (r["date"], r["game_id"]))
        with open(csv_p, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows({k: r.get(k) for k in FIELDS} for r in rows)
        with open(dates_p, "w", encoding="utf-8") as f:
            json.dump(sorted(done), f)

    def days_to_fetch(self, today: date, done: set, seasons: int, days_ahead: int = 14) -> list[date]:
        start = season_start(today)
        days = []
        for k in range(seasons):
            s = date(start.year - k, 10, 1)
            e = date(start.year - k + 1, 6, 30)
            d = s
            while d <= min(e, today + timedelta(days=days_ahead)):
                if d.isoformat() not in done:
                    days.append(d)
                d += timedelta(days=1)
        return days

    def fetch(self, seasons: int | None = None, workers: int = 16, **kw):
        import pandas as pd

        seasons = int(seasons or os.environ.get("NBA_HISTORY_SEASONS", 3))
        today = datetime.now(ET).date()
        games, done = self._load()
        days = self.days_to_fetch(today, done, seasons)

        def one(d):
            try:
                return d, parse_games(get_json(SCOREBOARD.format(d.strftime("%Y%m%d")))), None
            except Exception as exc:
                return d, [], f"{d}: {type(exc).__name__}"

        errors = []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for d, gs, err in ex.map(one, days):
                if err:
                    errors.append(err)
                    continue
                for g in gs:
                    games[g["game_id"]] = g
                # Un día se marca como cerrado solo si ya pasó (sus partidos no cambian)
                if d < today - timedelta(days=1):
                    done.add(d.isoformat())
        self._save(games, done)
        self.last_fetch_stats = {"days_requested": len(days), "errors": errors[:10], "games": len(games)}
        df = pd.DataFrame(list(games.values()))
        if df.empty:
            raise RuntimeError("ESPN no devolvió partidos")
        df["date"] = pd.to_datetime(df["date"])
        for c in ("home_pts", "away_pts", "status", "season", "season_type"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        return df.sort_values(["date", "game_id"]).reset_index(drop=True)

    def health(self) -> dict:
        p, _ = self._paths()
        return {"ok": True, "detail": f"caché {p}" if os.path.exists(p) else "sin caché aún"}
