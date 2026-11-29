import unittest

from market.odds import (american_to_decimal, implied_prob, kelly_fraction, no_vig_probs,
                         normal_sf, profit)


class TestOdds(unittest.TestCase):
    def test_american(self):
        self.assertAlmostEqual(american_to_decimal(-110), 1.9090909, places=6)
        self.assertAlmostEqual(american_to_decimal(150), 2.5)

    def test_breakeven_minus110(self):
        self.assertAlmostEqual(implied_prob(-110), 0.5238095, places=6)

    def test_no_vig_sums_to_one(self):
        po, pu, margin = no_vig_probs(-115, -105)
        self.assertAlmostEqual(po + pu, 1.0)
        self.assertGreater(margin, 0)

    def test_decimal_accepted(self):
        self.assertAlmostEqual(implied_prob(2.0), 0.5)

    def test_kelly_zero_without_edge(self):
        self.assertEqual(kelly_fraction(0.50, -110), 0.0)
        self.assertGreater(kelly_fraction(0.60, -110), 0.0)
        self.assertLessEqual(kelly_fraction(0.99, -110), 0.05)

    def test_profit(self):
        self.assertAlmostEqual(profit(-110, True), 0.9090909, places=6)
        self.assertEqual(profit(-110, False), -1.0)

    def test_normal_sf(self):
        self.assertAlmostEqual(normal_sf(10, 10, 3), 0.5)
        self.assertLess(normal_sf(20, 10, 3), 0.01)


if __name__ == "__main__":
    unittest.main()
