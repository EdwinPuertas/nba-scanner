"""Conector espn: calendario y box scores de la API pública de ESPN (sin key).

Probado desde GitHub Actions (responde 200; cdn.nba.com y stats.nba.com no).

- Calendario: https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates=YYYYMMDD
- Box score:  https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event=<id>

Caché incremental en data/espn_gamelog.csv (solo descarga partidos nuevos).
Cubre la temporada en curso, desde NBA_SEASON_START (por defecto, 15 de
octubre del año de inicio de la temporada). Expone next_games() igual que nba_cdn.
"""
from __future__ import annotations

import csv
import json
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from connectors.base import Connector
from core.registry import CONNECTORS

SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={}&limit=100"
SUMMARY = "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={}"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/131.0 Safari/537.36", "Accept": "application/json"}
# ESPN -> abreviatura NBA
ABBR = {"GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "PHO": "PHX",
        "BRK": "BKN", "CHO": "CHA", "NOR": "NOP"}
FIELDS = ["SEASON_ID", "PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "GAME_ID", "GAME_DATE",
          "MATCHUP", "MIN", "FGA", "FTA", "FG3M", "REB", "AST", "PTS"]
ET = timezone(timedelta(hours=-5))


def tri(a: str | None) -> str | None:
    return ABBR.get(a, a) if a else a


def get_json(url: str, timeout: int = 30):
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def season_start(today: date) -> date:
    env = os.environ.get("NBA_SEASON_START")
    if env:
        return date.fromisoformat(env)
    year = today.year if today.month >= 10 else today.year - 1
    return date(year, 10, 15)


def et_date(iso_utc: str) -> str:
    dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
    return dt.astimezone(ET).date().isoformat()


def parse_scoreboard(sb: dict) -> list[dict]:
    games = []
    for ev in sb.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        season_type = (ev.get("season") or {}).get("type")
        if season_type not in (2, 3, None):      # 1 pretemporada, 2 regular, 3 playoffs
            continue
        teams = {c.get("homeAway"): tri((c.get("team") or {}).get("abbreviation"))
                 for c in comp.get("competitors", [])}
        st = ((ev.get("status") or {}).get("type") or {})
        games.append({
            "game_id": str(ev["id"]), "date": et_date(ev["date"]), "time_utc": ev["date"],
            "status": 3 if st.get("completed") else (2 if st.get("state") == "in" else 1),
            "home": teams.get("home"), "away": teams.get("away"),
            "season_year": (ev.get("season") or {}).get("year"),
        })
    return games


def _split(v, idx):
    try:
        return int(str(v).split("-")[idx])
    except (ValueError, IndexError):
        return 0


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def parse_summary(summ: dict, game: dict, season_id: str) -> list[dict]:
    rows = []
    groups = (summ.get("boxscore") or {}).get("players", [])
    teams = [tri((g.get("team") or {}).get("abbreviation")) for g in groups]
    for g in groups:
        team = tri((g.get("team") or {}).get("abbreviation"))
        opp = next((t for t in teams if t != team), None)
        is_home = team == game.get("home")
        for block in g.get("statistics", []):
            labels = [str(x).upper() for x in (block.get("labels") or block.get("names") or [])]
            idx = {lab: i for i, lab in enumerate(labels)}
            for a in block.get("athletes", []):
                stats = a.get("stats") or []
                if a.get("didNotPlay") or not stats:
                    continue
                val = lambda k: stats[idx[k]] if k in idx and idx[k] < len(stats) else None  # noqa: E731
                minutes = _num(val("MIN"))
                if minutes <= 0:
                    continue
                ath = a.get("athlete") or {}
                rows.append({
                    "SEASON_ID": season_id, "PLAYER_ID": ath.get("id"), "PLAYER_NAME": ath.get("displayName"),
                    "TEAM_ABBREVIATION": team, "GAME_ID": game["game_id"], "GAME_DATE": game["date"],
                    "MATCHUP": f"{team} vs. {opp}" if is_home else f"{team} @ {opp}",
                    "MIN": minutes, "FGA": _split(val("FG"), 1), "FTA": _split(val("FT"), 1),
                    "FG3M": _split(val("3PT"), 0), "REB": _num(val("REB")), "AST": _num(val("AST")),
                    "PTS": _num(val("PTS")),
                })
    return rows


def next_games_from(games: list[dict], today: str) -> dict:
    last: dict[str, str] = {}
    for g in sorted(games, key=lambda x: x["date"]):
        if g["status"] == 3:
            for t in (g["home"], g["away"]):
                last[t] = g["date"]
    nxt: dict[str, dict] = {}
    for g in sorted(games, key=lambda x: (x["date"], x["time_utc"])):
        if g["status"] == 3 or g["date"] < today:
            continue
        for t, opp, home in ((g["home"], g["away"], True), (g["away"], g["home"], False)):
            if t and t not in nxt:
                rest = (date.fromisoformat(g["date"]) - date.fromisoformat(last[t])).days if t in last else None
                nxt[t] = {"opp": opp, "home": home, "date": g["date"], "game_id": g["game_id"], "rest_days": rest}
    return nxt


@CONNECTORS.register("espn", kind="stats",
                     description="Calendario y box scores de la API pública de ESPN (sin key, caché incremental)")
class Espn(Connector):
    kind = "stats"

    def __init__(self, **options):
        super().__init__(**options)
        self._games: list[dict] = []
        self.last_fetch_stats: dict = {}

    def _cache(self):
        return self.options.get("cache") or os.environ.get("ESPN_CACHE", "data/espn_gamelog.csv")

    def _read(self):
        p = self._cache()
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def _write(self, rows):
        p = self._cache()
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        rows = sorted(rows, key=lambda r: (r["GAME_DATE"], r["GAME_ID"], str(r["PLAYER_ID"])))
        with open(p, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows({k: r.get(k) for k in FIELDS} for r in rows)

    def _schedule(self, workers=8, days_ahead=4):
        today = datetime.now(ET).date()
        start = season_start(today)
        days = [start + timedelta(days=i) for i in range((today - start).days + days_ahead + 1)]

        def one(d):
            try:
                return parse_scoreboard(get_json(SCOREBOARD.format(d.strftime("%Y%m%d"))))
            except Exception:
                return []
        games = {}
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for gs in ex.map(one, days):
                for g in gs:
                    games[g["game_id"]] = g
        self._games = list(games.values())
        return self._games

    def fetch(self, workers: int = 8, max_new_games: int | None = None, **kw):
        import pandas as pd

        from data import nba_reader

        games = self._schedule(workers)
        if not games:
            raise RuntimeError("ESPN no devolvió partidos para la temporada")
        years = [g["season_year"] for g in games if g.get("season_year")]
        season_id = "2" + str((max(years) - 1) if years else datetime.now(ET).year)
        cached = self._read()
        have = {r["GAME_ID"] for r in cached}
        finals = [g for g in games if g["status"] == 3 and g["game_id"] not in have]
        if max_new_games:
            finals = finals[:max_new_games]

        def one(g):
            try:
                return parse_summary(get_json(SUMMARY.format(g["game_id"])), g, season_id), None
            except Exception as exc:
                return [], f"{g['game_id']}: {type(exc).__name__}"

        new, errors = [], []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for rows, err in ex.map(one, finals):
                new += rows
                if err:
                    errors.append(err)
        rows = cached + new
        if new:
            self._write(rows)
        self.last_fetch_stats = {"season": season_id, "games_cached": len(have),
                                 "games_new": len(finals) - len(errors), "errors": errors[:10]}
        if not rows:
            raise RuntimeError("ESPN no devolvió box scores")
        df = pd.DataFrame(rows)
        for c in ("PLAYER_ID", "MIN", "FGA", "FTA", "FG3M", "REB", "AST", "PTS"):
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
        df["PLAYER_ID"] = df["PLAYER_ID"].astype(int)
        df["GAME_ID"] = df["GAME_ID"].astype(str)
        return nba_reader.normalize(df)

    def next_games(self, today: str | None = None) -> dict:
        if not self._games:
            self._schedule()
        return next_games_from(self._games, today or datetime.now(ET).date().isoformat())

    def health(self) -> dict:
        p = self._cache()
        return {"ok": True, "detail": f"caché {p}" if os.path.exists(p) else "sin caché aún (se crea en la primera corrida)"}
