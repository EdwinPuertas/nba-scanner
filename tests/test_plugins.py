"""Capa de plugins: registrar un chequeo/bandera nuevos y activarlos por config.
Sin dependencias."""
import copy
import json
import os
import unittest

from core.registry import CHECKS, FLAGS, CONNECTORS, Registry, autodiscover
from rules.engine import evaluate, load_config, validate_config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def example(name="over-claro"):
    with open(os.path.join(ROOT, "examples", f"{name}.json"), encoding="utf-8") as f:
        p = json.load(f)
    p.pop("expected")
    return p


class TestRegistry(unittest.TestCase):
    def test_duplicate_rejected(self):
        r = Registry("x")
        r.register("a")(lambda: 1)
        with self.assertRaises(ValueError):
            r.register("a")(lambda: 2)

    def test_unknown_lists_available(self):
        with self.assertRaises(KeyError) as cm:
            CHECKS.get("no_existe")
        self.assertIn("ventaja", str(cm.exception))

    def test_builtin_config_is_valid(self):
        self.assertEqual(validate_config(load_config()), [])


class TestNewPlugins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "test_tendencia" not in CHECKS:
            @CHECKS.register("test_tendencia", description="prueba")
            def _t(ctx, params):
                return params.get("value", 0.0), "tendencia de prueba"

        if "TEST_SIEMPRE" not in FLAGS:
            @FLAGS.register("TEST_SIEMPRE", description="prueba")
            def _f(ctx, params):
                return True

    def test_new_check_changes_score_and_normalizes(self):
        cfg = copy.deepcopy(load_config())
        base = evaluate(example(), cfg)["score"]
        cfg["checks"]["test_tendencia"] = {"enabled": True, "weight": 100, "params": {"value": 0.0}}
        r = evaluate(example(), cfg)
        self.assertLess(r["score"], base)          # peso 100 en cero baja el puntaje a la mitad
        self.assertAlmostEqual(r["score"], base / 2, delta=1)
        self.assertIn("test_tendencia", [c["check"] for c in r["checks"]])

    def test_disabled_check_ignored(self):
        cfg = copy.deepcopy(load_config())
        cfg["checks"]["ventaja"]["enabled"] = False
        r = evaluate(example(), cfg)
        self.assertNotIn("ventaja", [c["check"] for c in r["checks"]])

    def test_new_flag_forces_verdict(self):
        cfg = copy.deepcopy(load_config())
        cfg["flags"]["TEST_SIEMPRE"] = {"enabled": True, "action": "force", "verdict": "EVITAR", "params": {}}
        r = evaluate(example(), cfg)
        self.assertEqual(r["verdict"], "EVITAR")
        self.assertIn("TEST_SIEMPRE", r["flags"])

    def test_force_beats_cap(self):
        p = example("edge-sospechoso")
        p["injury"] = {"status": "out"}
        r = evaluate(p)
        self.assertEqual(set(r["flags"]) >= {"EDGE_SOSPECHOSO", "JUGADOR_DUDOSO"}, True)
        self.assertEqual(r["verdict"], "EVITAR")

    def test_config_validation_catches_unknown(self):
        cfg = copy.deepcopy(load_config())
        cfg["checks"]["fantasma"] = {"enabled": True, "weight": 5}
        self.assertTrue(any("fantasma" in e for e in validate_config(cfg)))


class TestConnectors(unittest.TestCase):
    def test_all_connectors_report_health(self):
        autodiscover("connectors")
        for name in ("nba_api", "csv_cache", "synthetic", "odds_api", "lines_csv", "injuries_file"):
            h = CONNECTORS.get(name)().health()
            self.assertIn("ok", h)
            self.assertIn("detail", h)

    def test_odds_api_needs_key(self):
        autodiscover("connectors")
        os.environ.pop("ODDS_API_KEY", None)
        self.assertFalse(CONNECTORS.get("odds_api")().available())


if __name__ == "__main__":
    unittest.main()
