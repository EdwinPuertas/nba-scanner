"""Features sin fuga de información.

Regla de oro: cada feature de un partido usa SOLO partidos anteriores
(shift(1) antes de cualquier rolling). tests/test_leakage.py lo verifica.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FEATURES = ["s_l5", "s_l10", "s_l20", "s_season", "s_sd10", "min_l5", "min_l10",
            "min_sd10", "fga_l10", "games", "rest_days", "b2b", "HOME", "opp_factor"]


def _roll(g: pd.core.groupby.SeriesGroupBy, n: int, fn: str = "mean") -> pd.Series:
    return g.transform(lambda x: getattr(x.shift(1).rolling(n, min_periods=1), fn)())


def opponent_factor(df: pd.DataFrame, stat: str, window: int = 10) -> pd.DataFrame:
    """Cuánto concede cada equipo en `stat` (últimos `window` partidos,
    antes de la fecha) dividido por la media de la liga hasta ese momento."""
    conceded = (df.groupby(["GAME_ID", "GAME_DATE", "OPP"], as_index=False)[stat].sum()
                  .rename(columns={"OPP": "DEF_TEAM", stat: "conceded"})
                  .sort_values("GAME_DATE"))
    conceded["def_l10"] = conceded.groupby("DEF_TEAM")["conceded"].transform(
        lambda x: x.shift(1).rolling(window, min_periods=3).mean())
    daily = conceded.groupby("GAME_DATE")["conceded"].agg(["sum", "count"]).sort_index()
    league = (daily["sum"].cumsum().shift(1) / daily["count"].cumsum().shift(1)).rename("league_mean")
    conceded = conceded.merge(league, left_on="GAME_DATE", right_index=True, how="left")
    conceded["opp_factor"] = (conceded["def_l10"] / conceded["league_mean"]).clip(0.8, 1.2)
    return conceded[["GAME_ID", "DEF_TEAM", "opp_factor"]]


def build_features(df: pd.DataFrame, stat: str = "PTS") -> pd.DataFrame:
    df = df.sort_values(["PLAYER_ID", "GAME_DATE"]).copy()
    gp = df.groupby("PLAYER_ID")
    gs = df.groupby(["PLAYER_ID", "SEASON"])

    df["s_l5"] = _roll(gp[stat], 5)
    df["s_l10"] = _roll(gp[stat], 10)
    df["s_l20"] = _roll(gp[stat], 20)
    df["s_sd10"] = _roll(gp[stat], 10, "std")
    df["s_season"] = gs[stat].transform(lambda x: x.shift(1).expanding().mean())
    df["min_l5"] = _roll(gp["MIN"], 5)
    df["min_l10"] = _roll(gp["MIN"], 10)
    df["min_sd10"] = _roll(gp["MIN"], 10, "std")
    df["fga_l10"] = _roll(gp["FGA"], 10)
    df["games"] = gs.cumcount()  # partidos previos en la temporada
    df["rest_days"] = gp["GAME_DATE"].diff().dt.days.clip(upper=7).fillna(7)
    df["b2b"] = (df["rest_days"] <= 1).astype(int)

    opp = opponent_factor(df, stat)
    df = df.merge(opp, left_on=["GAME_ID", "OPP"], right_on=["GAME_ID", "DEF_TEAM"], how="left")
    df["opp_factor"] = df["opp_factor"].fillna(1.0)
    df["s_season"] = df["s_season"].fillna(df["s_l20"])
    df["target"] = df[stat]
    return df.drop(columns=["DEF_TEAM"]).sort_values(["GAME_DATE", "PLAYER_ID"]).reset_index(drop=True)


def next_game_rows(df: pd.DataFrame, stat: str = "PTS") -> pd.DataFrame:
    """Features para el PRÓXIMO partido de cada jugador: se agrega una fila
    ficticia futura y se reutiliza build_features (mismo código, sin fuga)."""
    last = df.sort_values("GAME_DATE").groupby("PLAYER_ID").tail(1).copy()
    future = last.copy()
    future["GAME_DATE"] = df["GAME_DATE"].max() + pd.Timedelta(days=1)
    future["GAME_ID"] = "NEXT_" + future["PLAYER_ID"].astype(str)
    future["OPP"] = "UNK"
    for c in ("MIN", "FGA", stat):
        future[c] = np.nan
    feats = build_features(pd.concat([df, future], ignore_index=True), stat)
    return feats[feats["GAME_ID"].astype(str).str.startswith("NEXT_")]
