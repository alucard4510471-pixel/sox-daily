import unittest

from lab.ind import cross, drawdown, rolling_max, rolling_min, rsi, sma, vol

CLOSES = [100, 101.5, 100.8, 102.2, 103.9, 103.1, 102.4, 104.0, 105.6, 104.9,
          103.7, 105.1, 106.8, 107.5, 106.2, 105.0, 106.4, 108.1, 107.3, 109.0,
          110.2, 109.1, 107.9, 108.8, 110.5, 111.9, 110.7, 109.6, 111.0, 112.4,
          111.5, 110.3, 111.8, 113.2, 112.1, 110.9, 112.0, 113.7, 112.6, 114.1]


class IndTest(unittest.TestCase):
    def test_sma(self):
        self.assertEqual(sma([1, 2, 3, 4], 2), [None, 1.5, 2.5, 3.5])

    def test_rsi_all_up_is_100(self):
        self.assertEqual(rsi(list(range(1, 30)))[-1], 100.0)

    def test_rsi_matches_b_price_sync(self):
        # Expected value computed once with b-price-sync's wilder_rsi(closes, 14) on CLOSES.
        out = rsi(CLOSES)
        self.assertEqual(out[:14], [None] * 14)
        self.assertEqual(round(out[-1], 1), 63.4)

    def test_rsi_short_input_is_all_none(self):
        self.assertEqual(rsi([1, 2, 3]), [None, None, None])

    def test_rolling_max_min(self):
        self.assertEqual(rolling_max([1, 3, 2, 5], 2), [None, 3, 3, 5])
        self.assertEqual(rolling_min([4, 3, 5, 1], 2), [None, 3, 3, 1])

    def test_cross(self):
        self.assertEqual(cross([1, 3, 1], [2, 2, 2]), ["", "golden", "dead"])

    def test_cross_ignores_warmup_none(self):
        self.assertEqual(cross([None, 1, 3], [None, 2, 2]), ["", "", "golden"])

    def test_drawdown(self):
        self.assertAlmostEqual(drawdown([10, 5], [10, 6], 252)[1], -0.5)

    def test_drawdown_window_forgets_old_high(self):
        self.assertAlmostEqual(drawdown([10, 5, 5], [10, 6, 6], 2)[2], 5 / 6 - 1)

    def test_vol(self):
        out = vol([100, 110, 99, 108.9], 3)   # returns +10%, -10%, +10%
        self.assertEqual(out[:3], [None, None, None])
        self.assertAlmostEqual(out[3], 0.11547005, places=6)


if __name__ == "__main__":
    unittest.main()
