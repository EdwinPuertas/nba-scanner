"""Conversión de cuotas, probabilidad implícita sin margen (no-vig) y Kelly.

Solo librería estándar.
"""
from __future__ import annotations

import math


def american_to_decimal(odds: float) -> float:
    """-110 -> 1.909..., +150 -> 2.5"""
    if odds == 0:
        raise ValueError("Cuota americana 0 no es válida")
    if odds > 0:
        return 1.0 + odds / 100.0
    return 1.0 + 100.0 / abs(odds)


def to_decimal(odds: float) -> float:
    """Acepta cuota americana (|x| >= 100) o decimal (1 < x < 100)."""
    if abs(odds) >= 100:
        return american_to_decimal(odds)
    if odds <= 1.0:
        raise ValueError(f"Cuota decimal inválida: {odds}")
    return float(odds)


def implied_prob(odds: float) -> float:
    return 1.0 / to_decimal(odds)


def no_vig_probs(over_odds: float, under_odds: float) -> tuple[float, float, float]:
    """Devuelve (p_over, p_under, margen) quitando el margen de la casa
    por normalización proporcional."""
    po, pu = implied_prob(over_odds), implied_prob(under_odds)
    total = po + pu
    return po / total, pu / total, total - 1.0


def kelly_fraction(p: float, odds: float, fraction: float = 0.25, cap: float = 0.05) -> float:
    """Kelly fraccional (por defecto 1/4), con tope. Devuelve % del bankroll."""
    b = to_decimal(odds) - 1.0
    f = (p * b - (1.0 - p)) / b
    return max(0.0, min(cap, f * fraction))


def profit(odds: float, won: bool, stake: float = 1.0) -> float:
    return stake * (to_decimal(odds) - 1.0) if won else -stake


def normal_sf(x: float, mu: float, sd: float) -> float:
    """P(X > x) para X ~ Normal(mu, sd)."""
    sd = max(sd, 1e-6)
    return 0.5 * math.erfc((x - mu) / (sd * math.sqrt(2.0)))
