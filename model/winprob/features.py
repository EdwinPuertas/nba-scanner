"""Features por partido SIN fuga: todo se calcula con partidos anteriores.

Entrada: DataFrame de partidos (date, season, home, away, home_pts, away_pts, status).
Salida:
- games: una fila por partido con features previas al partido y, si terminó, home_win.
- team_state: estado actual de cada equipo (para la jornada siguiente y la tabla de equipos).
- sequences: para el Transformer, los últimos K partidos de cada equipo antes de cada juego.
"""
from __future__ import annotations

from collections import defaultdict, deque

import numpy as np
import pandas as pd

ELO_START = 1500.0
ELO_K = 20.0
ELO_HOME = 70.0          # ventaja de local en puntos Elo
ELO_REVERT = 0.75        # regresión a la media entre temporadas
SEQ_LEN = 10
SEQ_DIM = 5              # [ganó, margen/20, fue local, elo rival/100, descanso/3]

# Mercado: probabilidad sin margen de la cuota de cierre (o la actual si no ha cerrado).
# Si un partido no tiene cuota, market_p = probabilidad del Elo y has_market = 0.
MARKET_FEATURES = ["market_p", "market_logit", "has_market", "market_spread"]

FEATURES = ["elo_diff", "home_elo", "away_elo",
            "home_win10", "away_win10", "home_margin10", "away_margin10",
            "home_win_season", "away_win_season", "home_games", "away_games",
            "home_rest", "away_rest", "home_b2b", "away_b2b",
            "home_streak", "away_streak", "win10_diff", "margin10_diff"] + MARKET_FEATURES


def _mov_mult(margin: float, elo_diff: float) -> float:
    """Multiplicador por margen de victoria (FiveThirtyEight)."""
    return ((abs(margin) + 3) ** 0.8) / (7.5 + 0.006 * elo_diff)


class TeamTracker:
    def __init__(self):
        self.elo = defaultdict(lambda: ELO_START)
        self.hist = defaultdict(lambda: deque(maxlen=82))       # (ganó, margen, local, elo_rival, descanso)
        self.last_date = {}
        self.season_wl = defaultdict(lambda: [0, 0])
        self.season = {}
        self.results = defaultdict(list)                       # 'W'/'L' de toda la historia

    def new_season_check(self, team, season):
        if self.season.get(team) is not None and self.season[team] != season:
            self.elo[team] = ELO_START + ELO_REVERT * (self.elo[team] - ELO_START)
            self.season_wl[team] = [0, 0]
        self.season[team] = season

    def snapshot(self, team, when) -> dict:
        h = list(self.hist[team])[-10:]
        w, l = self.season_wl[team]
        rest = (when - self.last_date[team]).days if team in self.last_date else 7
        streak = 0
        for r in reversed(self.results[team]):
            if streak == 0:
                streak = 1 if r == "W" else -1
            elif (r == "W") == (streak > 0):
                streak += 1 if streak > 0 else -1
            else:
                break
        return {
            "elo": self.elo[team],
            "win10": float(np.mean([x[0] for x in h])) if h else 0.5,
            "margin10": float(np.mean([x[1] for x in h])) if h else 0.0,
            "win_season": w / (w + l) if (w + l) else 0.5,
            "games": w + l, "rest": min(rest, 7), "b2b": int(rest <= 1), "streak": streak,
            "form3": "".join(self.results[team][-3:]),
            "form10": "".join(self.results[team][-10:]),
        }

    def sequence(self, team) -> np.ndarray:
        h = list(self.hist[team])[-SEQ_LEN:]
        seq = np.zeros((SEQ_LEN, SEQ_DIM), dtype=np.float32)
        for i, (won, margin, home, opp_elo, rest) in enumerate(h):
            seq[SEQ_LEN - len(h) + i] = [won, margin / 20.0, home, (opp_elo - ELO_START) / 100.0, min(rest, 7) / 3.0]
        return seq

    def update(self, home, away, hp, ap, when):
        eh, ea = self.elo[home], self.elo[away]
        exp_h = 1.0 / (1.0 + 10 ** (-((eh + ELO_HOME) - ea) / 400.0))
        hw = 1.0 if hp > ap else 0.0
        margin = hp - ap
        winner_diff = (eh + ELO_HOME - ea) if hw else (ea - eh - ELO_HOME)
        delta = ELO_K * _mov_mult(margin, winner_diff) * (hw - exp_h)
        self.elo[home] = eh + delta
        self.elo[away] = ea - delta
        for t, opp_elo, won, m, is_home in ((home, ea, hw, margin, 1), (away, eh, 1 - hw, -margin, 0)):
            rest = (when - self.last_date[t]).days if t in self.last_date else 7
            self.hist[t].append((won, m, is_home, opp_elo, rest))
            self.last_date[t] = when
            self.season_wl[t][0 if won else 1] += 1
            self.results[t].append("W" if won else "L")


def _num(x):
    try:
        v = float(x)
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def build(games: pd.DataFrame, with_sequences: bool = True, odds: dict | None = None):
    """odds: {game_id: fila de connectors.market_odds} (opcional)."""
    odds = odds or {}
    g = games.sort_values(["date", "game_id"]).reset_index(drop=True)
    tr = TeamTracker()
    rows, seq_h, seq_a = [], [], []
    for r in g.itertuples(index=False):
        when = pd.Timestamp(r.date).date()
        for t in (r.home, r.away):
            tr.new_season_check(t, r.season)
        sh, sa = tr.snapshot(r.home, when), tr.snapshot(r.away, when)
        row = {"game_id": r.game_id, "date": pd.Timestamp(r.date), "season": r.season,
               "home": r.home, "away": r.away, "status": r.status,
               "home_pts": r.home_pts, "away_pts": r.away_pts,
               "home_form3": sh["form3"], "away_form3": sa["form3"]}
        for side, s in (("home", sh), ("away", sa)):
            for k in ("elo", "win10", "margin10", "win_season", "games", "rest", "b2b", "streak"):
                row[f"{side}_{k}"] = s[k]
        row["elo_diff"] = sh["elo"] + ELO_HOME - sa["elo"]
        row["win10_diff"] = sh["win10"] - sa["win10"]
        row["margin10_diff"] = sh["margin10"] - sa["margin10"]
        row["elo_prob"] = 1.0 / (1.0 + 10 ** (-row["elo_diff"] / 400.0))
        o = odds.get(str(r.game_id)) or {}
        pm = _num(o.get("p_home_close")) or _num(o.get("p_home_open"))
        row["has_market"] = int(pm is not None)
        row["market_p"] = pm if pm is not None else row["elo_prob"]
        row["market_p_open"] = _num(o.get("p_home_open"))
        row["market_logit"] = float(np.log(row["market_p"] / (1 - row["market_p"])))
        row["market_spread"] = _num(o.get("spread_home")) or 0.0
        row["market_provider"] = o.get("provider")
        finished = r.status == 3 and pd.notna(r.home_pts) and pd.notna(r.away_pts)
        row["home_win"] = int(r.home_pts > r.away_pts) if finished else np.nan
        rows.append(row)
        if with_sequences:
            seq_h.append(tr.sequence(r.home))
            seq_a.append(tr.sequence(r.away))
        if finished:
            tr.update(r.home, r.away, float(r.home_pts), float(r.away_pts), when)
    out = pd.DataFrame(rows)
    seqs = (np.stack(seq_h), np.stack(seq_a)) if with_sequences and rows else (None, None)

    today = pd.Timestamp.now().date()
    team_state = {}
    for t in sorted(set(g["home"]) | set(g["away"])):
        s = tr.snapshot(t, today)
        w, l = tr.season_wl[t]
        team_state[t] = {**s, "wins": w, "losses": l}
    return out, team_state, seqs
