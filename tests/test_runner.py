"""Corrida completa de los agentes con datos sintéticos (requiere pandas)."""
import json
import os
import shutil
import tempfile
import unittest

try:
    import pandas  # noqa: F401
    import sklearn  # noqa: F401
    HAVE = True
except ImportError:  # pragma: no cover
    HAVE = False


@unittest.skipUnless(HAVE, "requiere pandas y scikit-learn")
class TestRunner(unittest.TestCase):
    def test_synthetic_run_publishes_json(self):
        import agents.runner as runner
        tmp = tempfile.mkdtemp()
        old = runner.SITE_DATA
        runner.SITE_DATA = tmp
        try:
            os.environ["LOGIC_MODELS_DIR"] = os.path.join(tmp, "models")
            code = runner.main(["--source", "synthetic", "--skip-backtest", "--max-props", "20"])
            self.assertEqual(code, 0)
            for f in ("status.json", "verdicts.json", "events.json", "history.json", "winprob.json", "teams.json", "players.json"):
                self.assertTrue(os.path.exists(os.path.join(tmp, f)), f)
            with open(os.path.join(tmp, "status.json"), encoding="utf-8") as f:
                st = json.load(f)
            self.assertEqual(st["data_source"], "synthetic")
            self.assertEqual(st["line_kind"], "proxy")
            self.assertEqual(len(st["agents"]), 12)
            self.assertEqual({a["name"] for a in st["agents"] if a["status"] == "error"}, set())
            with open(os.path.join(tmp, "verdicts.json"), encoding="utf-8") as f:
                v = json.load(f)
            self.assertEqual(len(v), 20)
            self.assertTrue(all(x["verdict"] in ("FUERTE", "VALOR", "NEUTRO", "EVITAR") for x in v))
        finally:
            runner.SITE_DATA = old
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE, "requiere pandas y scikit-learn")
class TestWinprob(unittest.TestCase):
    def test_parallel_training_and_ensemble(self):
        from data.synthetic import games_from_players
        from model.winprob.features import build
        from model.winprob.train import train_and_predict
        tmp = tempfile.mkdtemp()
        os.environ["LOGIC_MODELS_DIR"] = tmp
        try:
            feats, team_state, seqs = build(games_from_players())
            res = train_and_predict(feats, seqs, include=["bayes", "markov", "arboles"])
            card = res["card"]
            self.assertEqual(set(card["models"]), {"bayes", "markov", "arboles"})
            self.assertAlmostEqual(sum(card["ensamble"]["weights"].values()), 1.0, places=3)
            self.assertLess(card["ensamble"]["logloss"], 0.69)            # mejor que una moneda
            self.assertEqual(len(res["games"]), 8)
            for g in res["games"]:
                self.assertTrue(0 < g["p_home"] < 1)
                self.assertEqual(g["votes_home"] + g["votes_away"], 3)
            for f in ("bayes.pkl", "markov.pkl", "arboles.pkl", "model_card.json", "markov_transitions.json"):
                self.assertTrue(os.path.exists(os.path.join(tmp, f)), f)
            self.assertEqual(len(team_state), 30)
        finally:
            shutil.rmtree(tmp)

    def test_features_have_no_leakage(self):
        """Cambiar resultados futuros no puede cambiar features pasadas."""
        import numpy as np
        from data.synthetic import games_from_players
        from model.winprob.features import FEATURES, build
        g = games_from_players(upcoming=0)
        cut = g["date"].quantile(0.6)
        a, _, _ = build(g, with_sequences=False)
        g2 = g.copy()
        fut = g2["date"] > cut
        g2.loc[fut, ["home_pts", "away_pts"]] = g2.loc[fut, ["away_pts", "home_pts"]].to_numpy()  # invierte ganadores
        b, _, _ = build(g2, with_sequences=False)
        m = a["date"] <= cut
        np.testing.assert_allclose(a.loc[m, FEATURES].to_numpy(float), b.loc[m, FEATURES].to_numpy(float))


@unittest.skipUnless(HAVE, "requiere pandas y scikit-learn")
class TestMarketFeature(unittest.TestCase):
    def test_market_feature_and_voter(self):
        from data.synthetic import games_from_players
        from model.winprob.features import build
        from model.winprob.train import train_and_predict
        g = games_from_players()
        f0, _, _ = build(g, with_sequences=False)
        odds = {str(gid): {"p_home_close": float(p), "provider": "test"} for gid, p in zip(f0["game_id"], f0["elo_prob"])}
        tmp = tempfile.mkdtemp()
        os.environ["LOGIC_MODELS_DIR"] = tmp
        try:
            f, _, seqs = build(g, odds=odds)
            self.assertEqual(int(f["has_market"].sum()), len(f))
            res = train_and_predict(f, seqs, include=["bayes", "arboles", "mercado"])
            self.assertIn("mercado", res["card"]["models"])
            self.assertIn("mercado", res["weights"])
            self.assertAlmostEqual(res["card"]["market_coverage"]["val"], 1.0)
            self.assertIsNotNone(res["card"]["solo_con_cuota"])
        finally:
            shutil.rmtree(tmp)

    def test_missing_odds_fall_back_to_elo(self):
        from data.synthetic import games_from_players
        from model.winprob.features import build
        f, _, _ = build(games_from_players(), with_sequences=False, odds={})
        self.assertEqual(int(f["has_market"].sum()), 0)
        self.assertTrue((f["market_p"] == f["elo_prob"]).all())


@unittest.skipUnless(HAVE, "requiere pandas y scikit-learn")
class TestEvaluacion(unittest.TestCase):
    def test_yesterday_predictions_scored_against_results(self):
        import csv
        import json as _json
        import pandas as pd
        import agents.runner as runner
        tmp = tempfile.mkdtemp()
        old = runner.PRED_LOG
        runner.PRED_LOG = os.path.join(tmp, "log.csv")
        try:
            games = pd.DataFrame([
                {"game_id": "1", "date": pd.Timestamp("2026-11-29"), "season": 2027, "home": "BOS", "away": "LAL",
                 "home_pts": 110, "away_pts": 100, "status": 3},
                {"game_id": "2", "date": pd.Timestamp("2026-11-29"), "season": 2027, "home": "DEN", "away": "UTA",
                 "home_pts": 95, "away_pts": 101, "status": 3},
                {"game_id": "3", "date": pd.Timestamp("2026-12-01"), "season": 2027, "home": "MIA", "away": "NYK",
                 "home_pts": None, "away_pts": None, "status": 1}])
            with open(runner.PRED_LOG, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=runner.PRED_FIELDS)
                w.writeheader()
                base = {"home": "BOS", "away": "LAL", "date": "2026-11-29", "has_market": 1, "market_p": 0.6,
                        "models": _json.dumps({"bayes": 0.7, "markov": 0.4})}
                # dos predicciones del partido 1: debe usarse la más reciente (0.8)
                w.writerow({**base, "game_id": "1", "logged_at": "2026-11-29T09:00:00", "p_home": 0.3, "p_home_models": 0.3})
                w.writerow({**base, "game_id": "1", "logged_at": "2026-11-29T22:00:00", "p_home": 0.8, "p_home_models": 0.75})
                w.writerow({**base, "game_id": "2", "home": "DEN", "away": "UTA", "logged_at": "2026-11-29T22:00:00",
                            "p_home": 0.7, "p_home_models": 0.7})
            run = runner.Run()
            run.state["games"] = games
            res = runner.agent_evaluacion(run)
            t = run.state["track"]
            self.assertEqual(t["dia"]["n"], 2)
            self.assertAlmostEqual(t["dia"]["sistema"]["accuracy"], 0.5)        # acierta BOS, falla DEN
            self.assertEqual(t["partidos"][0]["p_home"] if t["partidos"][0]["game_id"] == "1" else t["partidos"][1]["p_home"], 0.8)
            self.assertEqual(t["dia"]["modelos"]["bayes"]["n"], 2)
            self.assertIn("50%", res["detail"])
        finally:
            runner.PRED_LOG = old
            shutil.rmtree(tmp)
