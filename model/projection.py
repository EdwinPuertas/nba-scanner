"""Proyección de la media y la desviación del stat para un partido.

Dos motores:
- "reglas": promedio ponderado + ajustes multiplicativos fijos (transparente).
- "ml": HistGradientBoostingRegressor (scikit-learn) sobre las mismas features.

La desviación (sd) se calibra con residuos fuera de muestra: sd = a + b*sqrt(mu).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from model.factors import (AWAY_FACTOR, B2B_FACTOR, HOME_FACTOR, OPP_EXPONENT,
                           W_L5, W_L10, W_SEASON)
from model.features import FEATURES


def rules_base(df: pd.DataFrame) -> np.ndarray:
    """Promedio ponderado sin ajustes de contexto."""
    return (W_L5 * df["s_l5"] + W_L10 * df["s_l10"] + W_SEASON * df["s_season"]).to_numpy()


def rules_mean(df: pd.DataFrame) -> np.ndarray:
    base = rules_base(df)
    adj = np.where(df["b2b"] == 1, B2B_FACTOR, 1.0)
    adj *= np.where(df["HOME"] == 1, HOME_FACTOR, AWAY_FACTOR)
    adj *= df["opp_factor"].fillna(1.0).to_numpy() ** OPP_EXPONENT
    return base * adj


def fit_sd(mu: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Ajusta |residuo| ~ a + b*sqrt(mu) y convierte a sd (×sqrt(pi/2))."""
    mask = np.isfinite(mu) & np.isfinite(y)
    X = np.column_stack([np.ones(mask.sum()), np.sqrt(np.clip(mu[mask], 0, None))])
    coef, *_ = np.linalg.lstsq(X, np.abs(y[mask] - mu[mask]), rcond=None)
    k = np.sqrt(np.pi / 2)
    return float(coef[0] * k), float(coef[1] * k)


def predict_sd(mu: np.ndarray, ab: tuple[float, float]) -> np.ndarray:
    a, b = ab
    return np.clip(a + b * np.sqrt(np.clip(mu, 0, None)), 1.0, None)


class Projector:
    def __init__(self, engine: str = "reglas", calib_frac: float = 0.2):
        if engine not in ("reglas", "ml"):
            raise ValueError("engine debe ser 'reglas' o 'ml'")
        self.engine = engine
        self.calib_frac = calib_frac
        self.model = None
        self.sd_ab = (2.0, 1.0)

    def _ml(self):
        from sklearn.ensemble import HistGradientBoostingRegressor
        return HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05,
                                             max_leaf_nodes=31, l2_regularization=1.0,
                                             random_state=0)

    def fit(self, train: pd.DataFrame) -> "Projector":
        train = train.dropna(subset=["target", "s_l10"]).sort_values("GAME_DATE")
        cut = int(len(train) * (1 - self.calib_frac))
        fit_part, calib = train.iloc[:cut], train.iloc[cut:]
        if self.engine == "ml":
            m = self._ml().fit(fit_part[FEATURES], fit_part["target"])
            mu_cal = m.predict(calib[FEATURES])
            self.model = self._ml().fit(train[FEATURES], train["target"])
        else:
            mu_cal = rules_mean(calib)
        self.sd_ab = fit_sd(np.asarray(mu_cal, float), calib["target"].to_numpy(float))
        return self

    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        mu = self.model.predict(df[FEATURES]) if self.engine == "ml" else rules_mean(df)
        mu = np.clip(np.asarray(mu, float), 0, None)
        return pd.DataFrame({"mu": mu, "sd": predict_sd(mu, self.sd_ab)}, index=df.index)
