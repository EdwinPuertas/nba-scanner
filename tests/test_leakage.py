"""Prueba de fuga de información: si cambio los resultados FUTUROS, las
features de un partido no pueden cambiar. Requiere pandas/numpy."""
import unittest

import numpy as np

try:
    import pandas  # noqa: F401
    HAVE_PANDAS = True
except ImportError:  # pragma: no cover
    HAVE_PANDAS = False


@unittest.skipUnless(HAVE_PANDAS, "requiere pandas")
class TestLeakage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from data.nba_reader import normalize
        from data.synthetic import generate
        cls.df = normalize(generate(seasons=1, players_per_team=4, seed=1))

    def test_future_does_not_change_past_features(self):
        from model.features import FEATURES, build_features

        df = self.df
        cutoff = df["GAME_DATE"].quantile(0.6)
        base = build_features(df, "PTS")

        perturbed = df.copy()
        future = perturbed["GAME_DATE"] > cutoff
        rng = np.random.default_rng(0)
        perturbed.loc[future, "PTS"] = rng.integers(0, 60, future.sum())
        perturbed.loc[future, "MIN"] = rng.uniform(1, 48, future.sum())
        perturbed.loc[future, "FGA"] = rng.integers(0, 40, future.sum())
        pert = build_features(perturbed, "PTS")

        key = ["GAME_ID", "PLAYER_ID"]
        a = base[base["GAME_DATE"] <= cutoff].set_index(key).sort_index()[FEATURES]
        b = pert[pert["GAME_DATE"] <= cutoff].set_index(key).sort_index()[FEATURES]
        # Incluye partidos del día del corte: sus features tampoco pueden ver el futuro
        np.testing.assert_allclose(a.to_numpy(float), b.to_numpy(float), equal_nan=True)

    def test_target_not_in_features(self):
        from model.features import build_features

        f = build_features(self.df, "PTS").dropna(subset=["s_l5"])
        # Si s_l5 incluyera el partido actual, la correlación sería casi perfecta
        corr = np.corrcoef(f["s_l5"], f["target"])[0, 1]
        self.assertLess(corr, 0.9)


if __name__ == "__main__":
    unittest.main()
