"""Backtest walk-forward: se entrena con todo lo anterior a cada mes (o semana,
al inicio de temporada) y se predice ese periodo. Nunca se usa información futura.

Líneas:
- Si se pasa un CSV de líneas reales (ver docs/arquitectura.md), se usan.
- Si no, se usa una LÍNEA PROXY = floor(promedio 10 juegos) + 0.5 a -110/-110.
  La línea proxy NO es el mercado: sirve para medir calibración, no rentabilidad.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from market.odds import normal_sf, profit
from model.projection import Projector
from rules.scoring import score_prop


def proxy_lines(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["line"] = np.floor(df["s_l10"]) + 0.5
    out["over_odds"] = -110.0
    out["under_odds"] = -110.0
    return out


def attach_lines(df: pd.DataFrame, lines_csv: str | None, stat: str) -> tuple[pd.DataFrame, str]:
    if not lines_csv:
        return df.join(proxy_lines(df)), "proxy"
    lines = pd.read_csv(lines_csv, parse_dates=["date"])
    lines = lines[lines["stat"].str.upper() == stat]
    lines["key"] = lines["player_name"].str.lower().str.strip()
    df = df.assign(key=df["PLAYER_NAME"].str.lower().str.strip())
    merged = df.merge(lines.drop(columns=["stat", "player_name"]),
                      left_on=["key", "GAME_DATE"], right_on=["key", "date"], how="inner")
    return merged.drop(columns=["key", "date"]), "real"


def to_prop(row: pd.Series, stat: str) -> dict:
    prop = {
        "player": row["PLAYER_NAME"], "stat": stat, "line": float(row["line"]),
        "over_odds": float(row["over_odds"]), "under_odds": float(row["under_odds"]),
        "projection": {"mean": float(row["mu"]), "sd": float(row["sd"])},
        "recent": {
            "games": int(row["games"]),
            "stat_mean_l10": float(row["s_l10"]),
            "stat_sd_l10": float(row["s_sd10"]) if pd.notna(row["s_sd10"]) else float(row["sd"]),
            "min_mean_l5": float(row["min_l5"]), "min_mean_l10": float(row["min_l10"]),
            "min_sd_l10": float(row["min_sd10"]) if pd.notna(row["min_sd10"]) else 0.0,
        },
        "context": {"home": bool(row["HOME"]), "rest_days": int(row["rest_days"]),
                    "opp_factor": float(row["opp_factor"])},
    }
    # La línea de cierre NO se pasa al motor: solo se conoce al inicio del partido
    # y usarla aquí sería fuga (inflaría el CLV). Solo se usa para medir el CLV.
    return prop


def run(feats: pd.DataFrame, stat: str = "PTS", engine: str = "reglas",
        lines_csv: str | None = None, min_train_months: int = 2) -> dict:
    feats = feats.dropna(subset=["target", "s_l10"]).copy()
    # Mensual si hay historia suficiente; semanal al inicio de temporada
    n_months = feats["GAME_DATE"].dt.to_period("M").nunique()
    freq, min_train = ("M", min_train_months) if n_months > min_train_months + 1 else ("W", 3)
    feats["month"] = feats["GAME_DATE"].dt.to_period(freq)
    months = sorted(feats["month"].unique())
    preds = []
    for m in months[min_train:]:
        train = feats[feats["GAME_DATE"] < m.start_time]
        test = feats[feats["month"] == m]
        if len(train) < 500 or test.empty:
            continue
        proj = Projector(engine).fit(train)
        preds.append(test.join(proj.predict(test)))
    if not preds:
        raise RuntimeError("No hay suficientes datos para el walk-forward")
    res = pd.concat(preds)
    res, line_kind = attach_lines(res, lines_csv, stat)

    res["p_over"] = [normal_sf(l, mu, sd) for l, mu, sd in zip(res["line"], res["mu"], res["sd"])]
    res["over_hit"] = (res["target"] > res["line"]).astype(int)
    scored = [score_prop(to_prop(r, stat)) for _, r in res.iterrows()]
    res["side"] = [s["side"] for s in scored]
    res["score"] = [s["score"] for s in scored]
    res["verdict"] = [s["verdict"] for s in scored]
    res["edge_pp"] = [s["edge_pp"] for s in scored]
    return {"predictions": res, "line_kind": line_kind, "engine": engine, "stat": stat}


def metrics(bt: dict) -> dict:
    res = bt["predictions"]
    y = res["target"].to_numpy(float)
    p = res["p_over"].clip(1e-4, 1 - 1e-4).to_numpy()
    o = res["over_hit"].to_numpy()
    out = {
        "engine": bt["engine"], "stat": bt["stat"], "line_kind": bt["line_kind"],
        "n_games": int(len(res)),
        "mae_model": float(np.mean(np.abs(y - res["mu"]))),
        "mae_baseline_l10": float(np.mean(np.abs(y - res["s_l10"]))),
        "mae_baseline_season": float(np.mean(np.abs(y - res["s_season"]))),
        "brier": float(np.mean((p - o) ** 2)),
        "brier_coinflip": 0.25,
        "logloss": float(-np.mean(o * np.log(p) + (1 - o) * np.log(1 - p))),
    }
    # calibración por deciles de P(over)
    bins = pd.cut(res["p_over"], np.linspace(0, 1, 11), include_lowest=True)
    cal = res.groupby(bins, observed=True).agg(p_pred=("p_over", "mean"), p_real=("over_hit", "mean"),
                                               n=("over_hit", "size"))
    out["calibration"] = cal.round(3).reset_index(drop=True).to_dict("records")
    # simulación por veredicto (apuesta plana de 1 unidad)
    by_verdict = {}
    for v in ("FUERTE", "VALOR", "NEUTRO", "EVITAR"):
        sub = res[res["verdict"] == v]
        if sub.empty:
            continue
        won = np.where(sub["side"] == "OVER", sub["target"] > sub["line"], sub["target"] < sub["line"])
        odds = np.where(sub["side"] == "OVER", sub["over_odds"], sub["under_odds"])
        pnl = [profit(od, w) for od, w in zip(odds, won)]
        by_verdict[v] = {"n": int(len(sub)), "hit_rate": round(float(np.mean(won)), 4),
                         "roi": round(float(np.sum(pnl) / len(sub)), 4)}
    out["by_verdict"] = by_verdict
    if "close_line" in res.columns and res["close_line"].notna().any():
        bets = res[res["verdict"].isin(["FUERTE", "VALOR"]) & res["close_line"].notna()]
        sign = np.where(bets["side"] == "OVER", 1, -1)
        out["clv_rate"] = float(np.mean((bets["close_line"] - bets["line"]) * sign > 0)) if len(bets) else math.nan
    return out


def report_md(m: dict) -> str:
    lines = [f"# Backtest walk-forward — {m['stat']} ({m['engine']})", "",
             f"- Partidos evaluados: {m['n_games']}",
             f"- Tipo de línea: **{m['line_kind']}**" +
             (" (proxy: mide calibración, no rentabilidad)" if m["line_kind"] == "proxy" else ""),
             "", "## Error de la proyección (MAE)", "",
             f"| Modelo | Base: prom. 10 | Base: prom. temporada |", "|---|---|---|",
             f"| {m['mae_model']:.3f} | {m['mae_baseline_l10']:.3f} | {m['mae_baseline_season']:.3f} |",
             "", "## Probabilidad de OVER", "",
             f"- Brier: {m['brier']:.4f} (moneda al aire: 0.25)",
             f"- Log-loss: {m['logloss']:.4f} (moneda al aire: 0.6931)", "",
             "| P predicha | P real | n |", "|---|---|---|"]
    for c in m["calibration"]:
        lines.append(f"| {c['p_pred']:.3f} | {c['p_real']:.3f} | {c['n']} |")
    lines += ["", "## Por veredicto (apuesta plana de 1 u)", "",
              "| Veredicto | n | Acierto | ROI |", "|---|---|---|---|"]
    for v, d in m["by_verdict"].items():
        lines.append(f"| {v} | {d['n']} | {d['hit_rate']:.1%} | {d['roi']:+.1%} |")
    if "clv_rate" in m:
        lines += ["", f"- CLV (picks que le ganan a la línea de cierre): {m['clv_rate']:.1%}"]
    return "\n".join(lines) + "\n"
