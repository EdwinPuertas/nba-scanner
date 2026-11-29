"""Pesos y ajustes del motor de proyección por reglas (solo librería estándar,
para que el bot pueda usarlos sin numpy/pandas). Ver docs/scoring.md."""
from __future__ import annotations

import math

W_L5, W_L10, W_SEASON = 0.40, 0.35, 0.25
B2B_FACTOR = 0.96
HOME_FACTOR, AWAY_FACTOR = 1.01, 0.99
OPP_EXPONENT = 1.0


def base_mean(l5: float, l10: float, season: float) -> float:
    return W_L5 * l5 + W_L10 * l10 + W_SEASON * season


def adjust(base: float, b2b: bool = False, home: bool | None = None, opp_factor: float = 1.0) -> float:
    mu = base * (B2B_FACTOR if b2b else 1.0)
    if home is True:
        mu *= HOME_FACTOR
    elif home is False:
        mu *= AWAY_FACTOR
    return mu * (opp_factor ** OPP_EXPONENT)


def sd_from_mu(mu: float, a: float, b: float) -> float:
    return max(1.0, a + b * math.sqrt(max(mu, 0.0)))
