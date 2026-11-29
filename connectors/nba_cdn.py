"""Conector nba_cdn: datos públicos del CDN de nba.com (sin API key).

- Calendario: https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json
- Box score:  https://cdn.nba.com/static/json/liveData/boxscore/boxscore_<gameId>.json

Es la fuente que usa nba.com para sus marcadores en vivo. A diferencia de
stats.nba.com, normalmente responde desde servidores en la nube (GitHub Actions).

Guarda un caché incremental en data/nba_cdn_gamelog.csv: en cada corrida
solo descarga los partidos finalizados que aún no tiene. Solo cubre la
temporada en curso (la que publica el calendario).

También expone next_games(): el próximo partido de cada equipo (rival,
localía, fecha y días de descanso), que el agente de reglas usa como contexto.
"""
from __future__ import annotations

import csv
import json
import os
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from connectors.base import Connector
from core.registry import CONNECTORS

SCHEDULE_URL = "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json"
BOX_URL = "https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{}.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Referer": "https://www.nba.com/",
    "Origin": "https://www.nba.com",
    "Accept": "application/json",
}
FIELDS = ["SEASON_ID", "PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "GAME_ID", "GAME_DATE",
          "MATCHUP", "MIN", "FGA", "FTA", "FG3M", "REB", "AST", "PTS"]
_MIN_RE = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?")


def get_json(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def parse_minutes(v) -> float:
    """'PT34M12.00S' -> 34.2 ; '34:12' -> 34.2 ; 34 -> 34.0"""
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v)
    m = _MIN_RE.fullmatch(s)
    if m and s.startswith("PT"):
        h, mi, se = (float(x) if x else 0.0 for x in m.groups())
        return round(h * 60 + mi + se / 60, 2)
    if ":" in s:
        a, b = s.split(":", 1)
        return round(float(a) + float(b) / 60, 2)
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_schedule(sched: dict) -> tuple[str, list[dict]]:
    """Devuelve (season_id, juegos) con id, fecha, estado y equipos."""
    ls = sched["leagueSchedule"]
    season_year = str(ls.get("seasonYear", ""))          # "2025-26"
    season_id = "2" + season_year[:4] if season_year else ""
    games = []
    for gd in ls.get("gameDates", []):
        for g in gd.get("games", []):
            gid = str(g.get("gameId", ""))
            # Solo temporada regular y playoffs: 002xxxxxxx y 004xxxxxxx
            if not gid.startswith(("002", "004")):
                continue
            raw = g.get("gameDateEst") or g.get("gameDateTimeEst") or gd.get("gameDate", "")
            games.append({
                "game_id": gid,
                "date": _date_only(raw),
                "status": int(g.get("gameStatus", 0) or 0),     # 1 programado, 2 en juego, 3 final
                "home": g.get("homeTeam", {}).get("teamTricode"),
                "away": g.get("awayTeam", {}).get("teamTricode"),
                "time_utc": g.get("gameDateTimeUTC"),
            })
    return season_id, games


def _date_only(raw: str) -> str:
    raw = str(raw)
    if re.match(r"^\d{4}-\d{2}-\d{2}", raw):
        return raw[:10]
    for fmt in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y"):
        try:
            return datetime.strptime(raw.strip(), fmt).date().isoformat()
        except ValueError:
            pass
    return raw[:10]


def parse_boxscore(box: dict, season_id: str, game_date: str) -> list[dict]:
    g = box["game"]
    gid = str(g["gameId"])
    home, away = g["homeTeam"], g["awayTeam"]
    rows = []
    for team, opp, is_home in ((home, away, True), (away, home, False)):
        tri, otri = team.get("teamTricode"), opp.get("teamTricode")
        for p in team.get("players", []):
            st = p.get("statistics", {}) or {}
            minutes = parse_minutes(st.get("minutes") or st.get("minutesCalculated"))
            if str(p.get("played", "1")) != "1" or minutes <= 0:
                continue
            name = p.get("name") or f"{p.get('firstName', '')} {p.get('familyName', '')}".strip()
            rows.append({
                "SEASON_ID": season_id, "PLAYER_ID": p.get("personId"), "PLAYER_NAME": name,
                "TEAM_ABBREVIATION": tri, "GAME_ID": gid, "GAME_DATE": game_date,
                "MATCHUP": f"{tri} vs. {otri}" if is_home else f"{tri} @ {otri}",
                "MIN": minutes, "FGA": st.get("fieldGoalsAttempted", 0),
                "FTA": st.get("freeThrowsAttempted", 0), "FG3M": st.get("threePointersMade", 0),
                "REB": st.get("reboundsTotal", 0), "AST": st.get("assists", 0),
                "PTS": st.get("points", 0),
            })
    return rows


def next_games_from(games: list[dict], today: str | None = None) -> dict:
    """Próximo partido no finalizado de cada equipo + días de descanso."""
    today = today or date.today().isoformat()
    last_played: dict[str, str] = {}
    for g in sorted(games, key=lambda x: x["date"]):
        if g["status"] == 3:
            for t in (g["home"], g["away"]):
                last_played[t] = g["date"]
    nxt: dict[str, dict] = {}
    for g in sorted(games, key=lambda x: (x["date"], x["time_utc"] or "")):
        if g["status"] == 3 or g["date"] < today:
            continue
        for t, opp, home in ((g["home"], g["away"], True), (g["away"], g["home"], False)):
            if t and t not in nxt:
                rest = None
                if t in last_played:
                    rest = (date.fromisoformat(g["date"]) - date.fromisoformat(last_played[t])).days
                nxt[t] = {"opp": opp, "home": home, "date": g["date"], "game_id": g["game_id"],
                          "rest_days": rest}
    return nxt


@CONNECTORS.register("nba_cdn", kind="stats",
                     description="Calendario y box scores públicos de cdn.nba.com (sin key, caché incremental)")
class NbaCdn(Connector):
    kind = "stats"

    def __init__(self, **options):
        super().__init__(**options)
        self._games: list[dict] = []
        self.last_fetch_stats: dict = {}

    def _cache_path(self):
        return self.options.get("cache") or os.environ.get("NBA_CDN_CACHE", "data/nba_cdn_gamelog.csv")

    def _read_cache(self) -> list[dict]:
        p = self._cache_path()
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def _write_cache(self, rows: list[dict]) -> None:
        p = self._cache_path()
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        rows = sorted(rows, key=lambda r: (r["GAME_DATE"], r["GAME_ID"], str(r["PLAYER_ID"])))
        with open(p, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows({k: r.get(k) for k in FIELDS} for r in rows)

    def fetch(self, max_new_games: int | None = None, workers: int = 8, **kw):
        import pandas as pd

        from data import nba_reader

        season_id, games = parse_schedule(get_json(SCHEDULE_URL))
        self._games = games
        cached = self._read_cache()
        have = {r["GAME_ID"] for r in cached}
        finals = [g for g in games if g["status"] == 3 and g["game_id"] not in have]
        if max_new_games:
            finals = finals[:max_new_games]

        def one(g):
            try:
                return parse_boxscore(get_json(BOX_URL.format(g["game_id"])), season_id, g["date"]), None
            except Exception as exc:  # un partido que falla no detiene la corrida
                return [], f"{g['game_id']}: {type(exc).__name__}"

        new_rows, errors = [], []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for rows, err in ex.map(one, finals):
                new_rows += rows
                if err:
                    errors.append(err)
        all_rows = cached + new_rows
        if new_rows:
            self._write_cache(all_rows)
        self.last_fetch_stats = {"season": season_id, "games_cached": len(have),
                                 "games_new": len(finals) - len(errors), "errors": errors[:10],
                                 "games_total_final": sum(g["status"] == 3 for g in games)}
        if not all_rows:
            raise RuntimeError("cdn.nba.com no devolvió partidos finalizados")
        df = pd.DataFrame(all_rows)
        for c in ("PLAYER_ID", "MIN", "FGA", "FTA", "FG3M", "REB", "AST", "PTS"):
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
        df["PLAYER_ID"] = df["PLAYER_ID"].astype(int)
        df["GAME_ID"] = df["GAME_ID"].astype(str)
        return nba_reader.normalize(df)

    def next_games(self, today: str | None = None) -> dict:
        if not self._games:
            _, self._games = parse_schedule(get_json(SCHEDULE_URL))
        # Las fechas del calendario están en hora del Este de EE. UU.
        today = today or datetime.now(timezone(timedelta(hours=-5))).date().isoformat()
        return next_games_from(self._games, today)

    def health(self) -> dict:
        p = self._cache_path()
        detail = f"caché {p}" if os.path.exists(p) else "sin caché aún (se crea en la primera corrida)"
        return {"ok": True, "detail": detail}
