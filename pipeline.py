"""Orquestador.

    python pipeline.py fetch --seasons 2023-24 2024-25          # descarga con nba_api
    python pipeline.py synthetic                                 # datos de prueba sin red
    python pipeline.py backtest --stat PTS --engine reglas
    python pipeline.py backtest --stat PTS --engine ml --lines data/lines.csv
    python pipeline.py snapshot --stat PTS                       # proyecciones para el bot
"""
from __future__ import annotations

import argparse
import json
import os

import pandas as pd

from data import nba_reader, synthetic

ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(ROOT, "data", "cache")
GAMELOG = os.path.join(CACHE, "gamelog_all.csv")
OUT = os.path.join(ROOT, "out")


def load_gamelog() -> pd.DataFrame:
    if not os.path.exists(GAMELOG):
        raise SystemExit("No hay datos. Ejecuta primero: python pipeline.py fetch ...  o  synthetic")
    return nba_reader.normalize(pd.read_csv(GAMELOG))


def cmd_fetch(a):
    df = nba_reader.load_seasons(a.seasons, refresh=a.refresh)
    df.to_csv(GAMELOG, index=False)
    print(f"{len(df)} filas guardadas en {GAMELOG}")


def cmd_synthetic(a):
    os.makedirs(CACHE, exist_ok=True)
    df = synthetic.generate(seasons=a.seasons, seed=a.seed)
    df.to_csv(GAMELOG, index=False)
    print(f"{len(df)} filas sintéticas guardadas en {GAMELOG}")


def cmd_export_cache(a):
    """Descarga con nba_api y guarda data/gamelog.csv para versionarlo (CI lo lee con csv_cache)."""
    df = nba_reader.load_seasons(a.seasons, refresh=a.refresh)
    path = os.path.join(ROOT, "data", "gamelog.csv")
    df.to_csv(path, index=False)
    print(f"{len(df)} filas en {path}. Haz commit de ese archivo para que GitHub Actions lo use.")


def cmd_backtest(a):
    from backtest.walkforward import metrics, report_md, run
    from model.features import build_features

    feats = build_features(load_gamelog(), a.stat)
    bt = run(feats, a.stat, a.engine, a.lines)
    m = metrics(bt)
    os.makedirs(OUT, exist_ok=True)
    tag = f"{a.stat}_{a.engine}"
    bt["predictions"].to_csv(os.path.join(OUT, f"predicciones_{tag}.csv"), index=False)
    with open(os.path.join(OUT, f"metricas_{tag}.json"), "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=2, default=str)
    md = report_md(m)
    with open(os.path.join(OUT, f"reporte_{tag}.md"), "w", encoding="utf-8") as f:
        f.write(md)
    print(md)


def cmd_snapshot(a):
    from model.features import build_features, next_game_rows
    from model.projection import Projector, rules_base

    df = load_gamelog()
    feats = build_features(df, a.stat)
    proj = Projector("reglas").fit(feats)
    nxt = next_game_rows(df, a.stat)
    # Contexto del próximo partido desconocido: el bot lo aplica (rival, localía, b2b)
    nxt = nxt.assign(base=rules_base(nxt))

    conceded = df.groupby(["GAME_ID", "GAME_DATE", "OPP"])[a.stat].sum().reset_index()
    league = conceded[a.stat].mean()
    team_def = (conceded.sort_values("GAME_DATE").groupby("OPP")[a.stat]
                .apply(lambda x: x.tail(10).mean() / league).clip(0.8, 1.2).round(3).to_dict())

    players = {}
    for _, r in nxt.iterrows():
        players[r["PLAYER_NAME"].lower()] = {
            "name": r["PLAYER_NAME"], "team": r["TEAM_ABBREVIATION"],
            "last_game": str(pd.Timestamp(df.loc[df["PLAYER_ID"] == r["PLAYER_ID"], "GAME_DATE"].max()).date()),
            "base_mean": round(float(r["base"]), 2),
            "recent": {
                "games": int(r["games"]), "stat_mean_l10": round(float(r["s_l10"]), 2),
                "stat_sd_l10": round(float(r["s_sd10"]), 2) if pd.notna(r["s_sd10"]) else None,
                "min_mean_l5": round(float(r["min_l5"]), 1), "min_mean_l10": round(float(r["min_l10"]), 1),
                "min_sd_l10": round(float(r["min_sd10"]), 2) if pd.notna(r["min_sd10"]) else 0.0,
            },
        }
    snap = {"stat": a.stat, "generated_from": str(df["GAME_DATE"].max().date()),
            "sd_model": {"a": round(proj.sd_ab[0], 4), "b": round(proj.sd_ab[1], 4)},
            "team_def": team_def, "players": players}
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, f"snapshot_{a.stat}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    print(f"Snapshot de {len(players)} jugadores en {path}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("fetch"); p.add_argument("--seasons", nargs="+", required=True)
    p.add_argument("--refresh", action="store_true"); p.set_defaults(fn=cmd_fetch)
    p = sub.add_parser("export-cache"); p.add_argument("--seasons", nargs="+", required=True)
    p.add_argument("--refresh", action="store_true"); p.set_defaults(fn=cmd_export_cache)
    p = sub.add_parser("synthetic"); p.add_argument("--seasons", type=int, default=2)
    p.add_argument("--seed", type=int, default=7); p.set_defaults(fn=cmd_synthetic)
    p = sub.add_parser("backtest"); p.add_argument("--stat", default="PTS")
    p.add_argument("--engine", choices=["reglas", "ml"], default="reglas")
    p.add_argument("--lines", default=None); p.set_defaults(fn=cmd_backtest)
    p = sub.add_parser("snapshot"); p.add_argument("--stat", default="PTS"); p.set_defaults(fn=cmd_snapshot)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
