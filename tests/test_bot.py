"""Mensajes del bot con un snapshot mínimo (sin red, sin dependencias)."""
import unittest

from bot.messages import handle_text, parse_prop_command

SNAP = {
    "stat": "PTS",
    "sd_model": {"a": 1.0, "b": 0.9},
    "team_def": {"BOS": 0.95, "WAS": 1.08},
    "players": {
        "lebron james": {
            "name": "LeBron James", "team": "LAL", "last_game": "2026-11-28",
            "base_mean": 25.0,
            "recent": {"games": 15, "stat_mean_l10": 25.4, "stat_sd_l10": 5.0,
                       "min_mean_l5": 35.0, "min_mean_l10": 34.8, "min_sd_l10": 2.2},
        }
    },
}


class TestBot(unittest.TestCase):
    def test_parse_full(self):
        c = parse_prop_command("/prop LeBron James 25.5 -115 -105 @ BOS b2b")
        self.assertEqual(c["name"], "LeBron James")
        self.assertEqual(c["line"], 25.5)
        self.assertEqual((c["over_odds"], c["under_odds"]), (-115.0, -105.0))
        self.assertEqual((c["home"], c["opp"], c["b2b"]), (False, "BOS", True))

    def test_parse_minimal(self):
        c = parse_prop_command("/prop LeBron James 25.5")
        self.assertEqual((c["over_odds"], c["home"], c["b2b"]), (-110.0, None, False))

    def test_card(self):
        out = handle_text("/prop lebron james 22.5 vs WAS", SNAP)
        self.assertIn("LeBron James", out)
        self.assertIn("OVER", out)
        self.assertIn("No es consejo", out)

    def test_fuzzy_name(self):
        self.assertIn("LeBron James", handle_text("/prop lebron jame 22.5", SNAP))

    def test_unknown_player(self):
        self.assertIn("No encontré", handle_text("/prop Nadie Nunca 10.5", SNAP))

    def test_bad_command(self):
        self.assertIn("Falta", handle_text("/prop 10.5", SNAP))

    def test_help(self):
        self.assertIn("/prop", handle_text("/ayuda", SNAP))


if __name__ == "__main__":
    unittest.main()
