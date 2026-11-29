"""Motor de reglas enchufable.

Lee rules/config.json, carga todos los chequeos y banderas registrados
(rules/checks/*, rules/flags/*) y evalúa un prop. Solo librería estándar.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache

from core.registry import CHECKS, FLAGS, autodiscover
from market.odds import implied_prob, kelly_fraction, no_vig_probs, normal_sf

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
RANK = {"EVITAR": 0, "NEUTRO": 1, "VALOR": 2, "FUERTE": 3}

autodiscover("rules.checks")
autodiscover("rules.flags")


@lru_cache(maxsize=8)
def _load(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def load_config(path: str | None = None) -> dict:
    return json.loads(_load(path or os.environ.get("RULES_CONFIG", CONFIG_PATH)))


def validate_config(cfg: dict) -> list[str]:
    errors = []
    for name in cfg.get("checks", {}):
        if name not in CHECKS:
            errors.append(f"chequeo '{name}' en config pero no registrado")
    for name in cfg.get("flags", {}):
        if name not in FLAGS:
            errors.append(f"bandera '{name}' en config pero no registrada")
        elif cfg["flags"][name].get("verdict") not in RANK:
            errors.append(f"bandera '{name}': veredicto inválido")
    if not any(c.get("enabled") for c in cfg.get("checks", {}).values()):
        errors.append("no hay chequeos activos")
    return errors


def market_context(prop: dict) -> dict:
    line = float(prop["line"])
    over_odds = float(prop.get("over_odds", -110))
    under_odds = float(prop.get("under_odds", -110))
    mu, sd = float(prop["projection"]["mean"]), float(prop["projection"]["sd"])
    p_over = normal_sf(line, mu, sd)
    nv_over, nv_under, margin = no_vig_probs(over_odds, under_odds)
    be_over, be_under = implied_prob(over_odds), implied_prob(under_odds)
    e_over, e_under = (p_over - be_over) * 100, ((1 - p_over) - be_under) * 100
    if e_over >= e_under:
        side, p, nv, be, edge, odds = "OVER", p_over, nv_over, be_over, e_over, over_odds
    else:
        side, p, nv, be, edge, odds = "UNDER", 1 - p_over, nv_under, be_under, e_under, under_odds
    return {"prop": prop, "line": line, "mu": mu, "sd": sd, "side": side,
            "sign": 1 if side == "OVER" else -1, "p_side": p, "p_market_novig": nv,
            "p_breakeven": be, "edge": edge, "odds": odds, "margin": margin}


def evaluate(prop: dict, cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    ctx = market_context(prop)

    checks, total_w, total_pts = [], 0.0, 0.0
    for name, c in cfg["checks"].items():
        if not c.get("enabled"):
            continue
        frac, detail = CHECKS.get(name)(ctx, c.get("params", {}))
        frac = max(0.0, min(1.0, float(frac)))
        w = float(c["weight"])
        total_w += w
        total_pts += frac * w
        checks.append({"check": name, "points": round(frac * w, 1), "max": w, "detail": detail})
    score = round(100 * total_pts / total_w) if total_w else 0

    verdict = next(v for t, v in cfg["verdicts"] if score >= t)
    flags = []
    for name, f in cfg["flags"].items():
        if not f.get("enabled") or not FLAGS.get(name)(ctx, f.get("params", {})):
            continue
        flags.append(name)
        if f["action"] == "force":
            verdict = f["verdict"]
        elif f["action"] == "cap" and RANK[verdict] > RANK[f["verdict"]]:
            verdict = f["verdict"]
    # una bandera "force" a EVITAR no puede ser deshecha por un "cap" posterior
    forced = [cfg["flags"][n]["verdict"] for n in flags if cfg["flags"][n]["action"] == "force"]
    if forced:
        verdict = min(forced + [verdict], key=RANK.get)

    k = cfg.get("kelly", {})
    stake = (kelly_fraction(ctx["p_side"], ctx["odds"], k.get("fraction", 0.25), k.get("cap", 0.05))
             if verdict in ("FUERTE", "VALOR") else 0.0)

    return {
        "player": prop.get("player"), "stat": prop.get("stat", "PTS"), "line": ctx["line"],
        "side": ctx["side"], "p_model": round(ctx["p_side"], 4),
        "p_market_novig": round(ctx["p_market_novig"], 4), "p_breakeven": round(ctx["p_breakeven"], 4),
        "edge_pp": round(ctx["edge"], 2), "market_margin": round(ctx["margin"], 4),
        "score": score, "verdict": verdict, "flags": flags, "checks": checks,
        "kelly_quarter_pct": round(stake * 100, 2), "version": cfg.get("version"),
    }
