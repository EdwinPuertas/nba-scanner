"""Cada ejemplo de examples/ debe dar el veredicto esperado. Sin dependencias."""
import glob
import json
import os
import unittest

from rules.scoring import score_prop

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestExamples(unittest.TestCase):
    def test_examples_match_expected(self):
        files = sorted(glob.glob(os.path.join(ROOT, "examples", "*.json")))
        self.assertGreater(len(files), 0)
        for path in files:
            with self.subTest(example=os.path.basename(path)):
                with open(path, encoding="utf-8") as f:
                    prop = json.load(f)
                exp = prop.pop("expected")
                r = score_prop(prop)
                self.assertEqual(r["verdict"], exp["verdict"])
                self.assertEqual(r["side"], exp["side"])
                self.assertEqual(sorted(r["flags"]), sorted(exp["flags"]))

    def test_score_bounds_and_weights(self):
        with open(os.path.join(ROOT, "examples", "over-claro.json"), encoding="utf-8") as f:
            prop = json.load(f)
        prop.pop("expected")
        r = score_prop(prop)
        self.assertEqual(sum(c["max"] for c in r["checks"]), 100)
        self.assertTrue(0 <= r["score"] <= 100)
        for c in r["checks"]:
            self.assertTrue(0 <= c["points"] <= c["max"])

    def test_symmetry_over_under(self):
        """Si la proyección queda por debajo de la línea, el lado debe ser UNDER."""
        prop = {"line": 20.5, "projection": {"mean": 17.0, "sd": 4.0},
                "recent": {"games": 20, "stat_mean_l10": 18, "stat_sd_l10": 4, "min_sd_l10": 2}}
        self.assertEqual(score_prop(prop)["side"], "UNDER")

    def test_no_edge_forces_evitar(self):
        prop = {"line": 20.5, "projection": {"mean": 20.5, "sd": 5.0}, "recent": {"games": 20}}
        r = score_prop(prop)
        self.assertIn("SIN_VENTAJA", r["flags"])
        self.assertEqual(r["verdict"], "EVITAR")


if __name__ == "__main__":
    unittest.main()
