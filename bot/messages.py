"""Mensajes del bot y armado del prop a partir del snapshot (solo stdlib).

Comando:
    /prop <jugador> <línea> [cuota_over cuota_under] [vs EQUIPO | @ EQUIPO] [b2b]
Ejemplos:
    /prop Jugador BOS-1 24.5
    /prop LeBron James 25.5 -115 -105 @ BOS b2b
"""
from __future__ import annotations

import difflib

from model.factors import adjust, sd_from_mu
from rules.scoring import score_prop

HELP = (
    "🏀 *Escáner de props NBA* (proyecto académico)\n\n"
    "/prop <jugador> <línea> [over under] [vs|@ EQUIPO] [b2b]\n"
    "Ej: `/prop LeBron James 25.5 -115 -105 @ BOS b2b`\n\n"
    "Veredictos: FUERTE · VALOR · NEUTRO · EVITAR\n"
    "No es consejo de apuestas. El puntaje es automático y tiene error."
)

EMOJI = {"FUERTE": "🟢", "VALOR": "🟡", "NEUTRO": "⚪", "EVITAR": "🔴"}


def _is_number(tok: str) -> bool:
    try:
        float(tok)
        return True
    except ValueError:
        return False


def parse_prop_command(text: str) -> dict:
    toks = text.split()[1:]
    idx = next((i for i, t in enumerate(toks) if _is_number(t)), None)
    if idx is None or idx == 0:
        raise ValueError("Falta el jugador o la línea. Usa /ayuda")
    name = " ".join(toks[:idx])
    line = float(toks[idx])
    rest = toks[idx + 1:]
    odds = [float(t) for t in rest[:2] if _is_number(t)]
    out = {"name": name, "line": line, "over_odds": -110.0, "under_odds": -110.0,
           "home": None, "opp": None, "b2b": False}
    if len(odds) == 2:
        out["over_odds"], out["under_odds"] = odds
    for i, t in enumerate(rest):
        tl = t.lower()
        if tl in ("vs", "vs.") and i + 1 < len(rest):
            out["home"], out["opp"] = True, rest[i + 1].upper()
        elif tl == "@" and i + 1 < len(rest):
            out["home"], out["opp"] = False, rest[i + 1].upper()
        elif tl == "b2b":
            out["b2b"] = True
    return out


def find_player(snapshot: dict, name: str) -> dict | None:
    players = snapshot["players"]
    key = name.lower().strip()
    if key in players:
        return players[key]
    match = difflib.get_close_matches(key, players.keys(), n=1, cutoff=0.6)
    return players[match[0]] if match else None


def build_prop(snapshot: dict, cmd: dict) -> dict:
    p = find_player(snapshot, cmd["name"])
    if p is None:
        raise LookupError(f"No encontré a «{cmd['name']}» en los datos")
    opp_factor = float(snapshot["team_def"].get(cmd["opp"], 1.0)) if cmd["opp"] else 1.0
    mu = adjust(p["base_mean"], b2b=cmd["b2b"], home=cmd["home"], opp_factor=opp_factor)
    sd = sd_from_mu(mu, snapshot["sd_model"]["a"], snapshot["sd_model"]["b"])
    recent = dict(p["recent"])
    if recent.get("stat_sd_l10") is None:
        recent["stat_sd_l10"] = sd
    return {
        "player": p["name"], "stat": snapshot["stat"], "line": cmd["line"],
        "over_odds": cmd["over_odds"], "under_odds": cmd["under_odds"],
        "projection": {"mean": round(mu, 2), "sd": round(sd, 2)},
        "recent": recent,
        "context": {"home": cmd["home"], "rest_days": 1 if cmd["b2b"] else 2, "opp_factor": opp_factor},
    }


def format_card(r: dict, prop: dict) -> str:
    e = EMOJI.get(r["verdict"], "")
    lines = [
        f"{e} *{r['verdict']}* — {r['score']}/100",
        f"*{r['player']}* {r['stat']} {r['side']} {r['line']}",
        f"Proyección: {prop['projection']['mean']:.1f} ± {prop['projection']['sd']:.1f}",
        f"Modelo {r['p_model']:.0%} vs equilibrio {r['p_breakeven']:.0%} ({r['edge_pp']:+.1f} pp)",
        "",
    ]
    for c in r["checks"]:
        lines.append(f"• {c['check']}: {c['points']:.0f}/{c['max']} — {c['detail']}")
    if r["flags"]:
        lines.append("")
        lines.append("⚠️ " + ", ".join(r["flags"]))
    lines.append("")
    lines.append("_Académico. No es consejo de apuestas._")
    return "\n".join(lines)


def handle_text(text: str, snapshot: dict | None) -> str:
    t = text.strip()
    if t.startswith(("/start", "/ayuda", "/help")):
        return HELP
    if t.startswith("/prop"):
        if snapshot is None:
            return "No hay snapshot cargado. Ejecuta `python pipeline.py snapshot`."
        try:
            cmd = parse_prop_command(t)
            prop = build_prop(snapshot, cmd)
        except (ValueError, LookupError) as exc:
            return f"❌ {exc}"
        return format_card(score_prop(prop), prop)
    return "Comando no reconocido. Usa /ayuda"
