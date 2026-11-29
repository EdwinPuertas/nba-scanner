"""Lector de datos de la NBA (equivalente a chain/ en QuantOrb).

Descarga los game logs de jugadores con nba_api (stats.nba.com) y los
guarda en caché como CSV. stats.nba.com limita las peticiones: se
espera entre temporadas.
"""
from __future__ import annotations

import os
import time

import pandas as pd

CACHE_DIR = os.path.join(os.path.dirname(__file__), "cache")

COLUMNS = ["SEASON_ID", "PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "GAME_ID",
           "GAME_DATE", "MATCHUP", "MIN", "FGA", "FTA", "FG3M", "REB", "AST", "PTS"]


def fetch_season(season: str, season_type: str = "Regular Season") -> pd.DataFrame:
    """season en formato '2024-25'."""
    from nba_api.stats.endpoints import leaguegamelog  # import tardío: dependencia opcional

    gl = leaguegamelog.LeagueGameLog(
        season=season,
        player_or_team_abbreviation="P",
        season_type_all_star=season_type,
        timeout=60,
    )
    df = gl.get_data_frames()[0]
    return df[[c for c in COLUMNS if c in df.columns]]


def load_seasons(seasons: list[str], refresh: bool = False, pause: float = 1.5) -> pd.DataFrame:
    os.makedirs(CACHE_DIR, exist_ok=True)
    frames = []
    for s in seasons:
        path = os.path.join(CACHE_DIR, f"gamelog_{s}.csv")
        if os.path.exists(path) and not refresh:
            frames.append(pd.read_csv(path))
            continue
        df = fetch_season(s)
        df.to_csv(path, index=False)
        frames.append(df)
        time.sleep(pause)
    return normalize(pd.concat(frames, ignore_index=True))


def _parse_min(x) -> float:
    if isinstance(x, str) and ":" in x:
        m, s = x.split(":")
        return float(m) + float(s) / 60
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["GAME_DATE"] = pd.to_datetime(df["GAME_DATE"])
    df["MIN"] = df["MIN"].map(_parse_min)
    df["HOME"] = df["MATCHUP"].str.contains("vs.", regex=False).astype(int)
    df["OPP"] = df["MATCHUP"].str.split().str[-1]
    df["SEASON"] = df["SEASON_ID"].astype(str).str[-4:]
    df = df[df["MIN"] > 0]
    return df.sort_values(["GAME_DATE", "GAME_ID", "PLAYER_ID"]).reset_index(drop=True)
