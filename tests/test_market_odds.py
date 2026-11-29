"""Parser de cuotas de ESPN con la estructura real observada desde GitHub Actions."""
import unittest

from connectors.market_odds import american, no_vig, parse_core_odds


def side(open_ml, close_ml, current_ml=None, ml=None):
    s = {"open": {"moneyLine": {"american": open_ml}}}
    if close_ml is not None:
        s["close"] = {"moneyLine": {"american": close_ml}}
    if current_ml is not None:
        s["current"] = {"moneyLine": {"american": current_ml}}
    if ml is not None:
        s["moneyLine"] = ml
    return s


DK = {"items": [{"provider": {"id": "100", "name": "Draft Kings", "priority": 1},
                 "spread": -13.5, "overUnder": 222.5,
                 "homeTeamOdds": side("-486", "-620", ml=-620), "awayTeamOdds": side("+373", "+453", ml=453)}]}
ESPNBET = {"items": [
    {"provider": {"id": "58", "name": "ESPN BET", "priority": 0}, "spread": -2.5, "overUnder": 225.5,
     "homeTeamOdds": side("-135", "-140"), "awayTeamOdds": side("+115", "+120")},
    {"provider": {"id": "59", "name": "ESPN Bet - Live Odds", "priority": 0}, "spread": 16.5,
     "homeTeamOdds": side("-135", None, current_ml="+600"), "awayTeamOdds": side("+115", None, current_ml="-900")}]}


class TestMarketOdds(unittest.TestCase):
    def test_american(self):
        self.assertEqual(american("+453"), 453.0)
        self.assertEqual(american("-620"), -620.0)
        self.assertEqual(american("EVEN"), 100.0)
        self.assertIsNone(american(""))

    def test_no_vig_sums_to_one(self):
        p = no_vig(-620, 453)
        self.assertAlmostEqual(p, (620 / 720) / (620 / 720 + 100 / 553), places=6)

    def test_draftkings_close(self):
        r = parse_core_odds(DK)
        self.assertEqual(r["provider"], "Draft Kings")
        self.assertEqual((r["ml_home_close"], r["ml_away_close"]), (-620.0, 453.0))
        self.assertGreater(r["p_home_close"], r["p_home_open"])      # la línea se movió hacia el local
        self.assertEqual(r["spread_home"], -13.5)

    def test_live_provider_ignored(self):
        r = parse_core_odds(ESPNBET)
        self.assertEqual(r["provider"], "ESPN BET")
        self.assertAlmostEqual(r["p_home_close"], no_vig(-140, 120))

    def test_empty(self):
        self.assertIsNone(parse_core_odds({"items": []}))


if __name__ == "__main__":
    unittest.main()


class TestKalshi(unittest.TestCase):
    def test_price_formats(self):
        from connectors.market_odds import kalshi_price
        self.assertAlmostEqual(kalshi_price({"yes_bid": 55, "yes_ask": 57}), 0.56)
        self.assertAlmostEqual(kalshi_price({"yes_bid_dollars": "0.5500", "yes_ask_dollars": "0.5700"}), 0.56)
        self.assertAlmostEqual(kalshi_price({"last_price_dollars": "0.4200"}), 0.42)
        self.assertIsNone(kalshi_price({"yes_bid": None, "yes_ask": None, "last_price": None}))

    def test_team_from_ticker(self):
        from connectors.espn import tri
        self.assertEqual(tri("KXNBAGAME-26DEC02MINLAC-LAC".rsplit("-", 1)[-1]), "LAC")
        self.assertEqual(tri("GS"), "GSW")
