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
            code = runner.main(["--source", "synthetic", "--skip-backtest", "--max-props", "20"])
            self.assertEqual(code, 0)
            for f in ("status.json", "verdicts.json", "events.json", "history.json"):
                self.assertTrue(os.path.exists(os.path.join(tmp, f)), f)
            with open(os.path.join(tmp, "status.json"), encoding="utf-8") as f:
                st = json.load(f)
            self.assertEqual(st["data_source"], "synthetic")
            self.assertEqual(st["line_kind"], "proxy")
            self.assertEqual(len(st["agents"]), 7)
            with open(os.path.join(tmp, "verdicts.json"), encoding="utf-8") as f:
                v = json.load(f)
            self.assertEqual(len(v), 20)
            self.assertTrue(all(x["verdict"] in ("FUERTE", "VALOR", "NEUTRO", "EVITAR") for x in v))
        finally:
            runner.SITE_DATA = old
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
