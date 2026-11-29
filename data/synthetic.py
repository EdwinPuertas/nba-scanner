"""Generador de game logs sintéticos con el mismo formato que nba_api.

Sirve para probar el pipeline sin conexión. Los efectos (rival,
descanso, localía, rol) se conocen de antemano, así que se puede
verificar si el modelo los recupera.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TEAMS = ["ATL", "BOS", "BKN", "CHA", "CHI", "CLE", "DAL", "DEN", "DET", "GSW",
         "HOU", "IND", "LAC", "LAL", "MEM", "MIA", "MIL", "MIN", "NOP", "NYK",
         "OKC", "ORL", "PHI", "PHX", "POR", "SAC", "SAS", "TOR", "UTA", "WAS"]


def generate(seasons: int = 2, players_per_team: int = 9, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    pid = 1
    roster = {}
    for t in TEAMS:
        roster[t] = []
        for k in range(players_per_team):
            base_min = max(10.0, 36 - 3.2 * k + rng.normal(0, 2))
            ppm = max(0.25, rng.normal(0.55, 0.12))  # puntos por minuto
            roster[t].append({"id": pid, "name": f"Jugador {t}-{k + 1}", "min": base_min, "ppm": ppm})
            pid += 1
    defense = {t: rng.normal(1.0, 0.05) for t in TEAMS}  # >1 concede más
    game_id = 1
    last_played = {}

    for s in range(seasons):
        year = 2023 + s
        start = pd.Timestamp(f"{year}-10-24")
        for d in range(165):
            date = start + pd.Timedelta(days=d)
            if rng.random() < 0.15:
                continue
            teams = list(rng.permutation(TEAMS))
            n_games = rng.integers(4, 12)
            for g in range(n_games):
                home, away = teams[2 * g], teams[2 * g + 1]
                for team, opp, is_home in ((home, away, 1), (away, home, 0)):
                    rest = (date - last_played.get(team, date - pd.Timedelta(days=3))).days
                    last_played[team] = date
                    for p in roster[team]:
                        # cambio de rol ocasional
                        if rng.random() < 0.004:
                            p["min"] = float(np.clip(p["min"] + rng.normal(0, 6), 8, 40))
                        if rng.random() < 0.06:
                            continue  # no jugó
                        minutes = float(np.clip(rng.normal(p["min"], 3.5), 4, 46))
                        mu = minutes * p["ppm"] * defense[opp]
                        mu *= 1.02 if is_home else 0.98
                        mu *= 0.95 if rest <= 1 else 1.0
                        pts = int(rng.poisson(max(mu, 0.1)))
                        fga = int(rng.poisson(max(pts / 1.15, 0.1)))
                        rows.append({
                            "SEASON_ID": f"2{year}",
                            "PLAYER_ID": p["id"], "PLAYER_NAME": p["name"],
                            "TEAM_ABBREVIATION": team,
                            "GAME_ID": f"{game_id:08d}",
                            "GAME_DATE": date.strftime("%Y-%m-%d"),
                            "MATCHUP": f"{team} vs. {opp}" if is_home else f"{team} @ {opp}",
                            "MIN": round(minutes, 1), "FGA": fga,
                            "FTA": int(rng.poisson(pts * 0.25)), "FG3M": int(rng.poisson(pts * 0.1)),
                            "REB": int(rng.poisson(minutes * 0.15)), "AST": int(rng.poisson(minutes * 0.1)),
                            "PTS": pts,
                        })
                game_id += 1
    return pd.DataFrame(rows)


def games_from_players(seasons: int = 2, seed: int = 3, upcoming: int = 8) -> pd.DataFrame:
    """Partidos por equipo derivados de los game logs sintéticos (para demo y tests)."""
    from data import nba_reader
    df = nba_reader.normalize(generate(seasons=seasons, seed=seed))
    t = df.groupby(["GAME_ID", "GAME_DATE", "SEASON", "TEAM_ABBREVIATION", "HOME"])["PTS"].sum().reset_index()
    h = t[t.HOME == 1].rename(columns={"TEAM_ABBREVIATION": "home", "PTS": "home_pts"})
    a = t[t.HOME == 0][["GAME_ID", "TEAM_ABBREVIATION", "PTS"]].rename(
        columns={"TEAM_ABBREVIATION": "away", "PTS": "away_pts"})
    g = h.merge(a, on="GAME_ID").rename(columns={"GAME_ID": "game_id", "GAME_DATE": "date", "SEASON": "season"})
    g["status"] = 3
    g = g.sort_values("date").reset_index(drop=True)
    g["home_pts"] = g["home_pts"].astype(float)
    g["away_pts"] = g["away_pts"].astype(float)
    if upcoming:
        # los próximos partidos van a partir de hoy, como en producción
        idx = g.index[-upcoming:]
        g.loc[idx, ["status", "home_pts", "away_pts"]] = [1, None, None]
        g.loc[idx, "date"] = pd.Timestamp.now().normalize() + pd.Timedelta(days=1)
    return g[["game_id", "date", "season", "home", "away", "home_pts", "away_pts", "status"]]
