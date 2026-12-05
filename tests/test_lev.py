import datetime
import unittest

from lab.data import Bar
from lab.lev import synthetic, tracking


def bar(d, close):
    return Bar(datetime.date(2026, 1, d), 0, 0, 0, close, close, 0)


class LevTest(unittest.TestCase):
    def test_synthetic_one_day(self):   # index +1%, 3x, no expense, no rate -> +3%
        s = synthetic([bar(5, 100), bar(6, 101)], 3.0, 0.0, 0.0)
        self.assertEqual(s[0], (datetime.date(2026, 1, 5), 100.0))
        self.assertAlmostEqual(s[1][1], 103.0)

    def test_synthetic_costs(self):
        s = synthetic([bar(5, 100), bar(6, 100)], 3.0, 0.009, 0.03)   # flat index -> cost only
        self.assertAlmostEqual(s[1][1], 100 * (1 - (0.009 + 2 * 0.03) / 252))

    def test_tracking_perfect(self):
        bars = [bar(5, 100), bar(6, 103), bar(7, 101), bar(8, 105)]
        s = synthetic(bars, 1.0, 0.0, 0.0)
        t = tracking(s, bars)
        self.assertAlmostEqual(t["corr"], 1.0)
        self.assertAlmostEqual(t["drift"], 0.0)

    def test_tracking_uses_common_dates_only(self):
        bars = [bar(5, 100), bar(6, 103), bar(7, 101), bar(8, 105)]
        s = synthetic(bars, 1.0, 0.0, 0.0)
        t = tracking(s, [b for b in bars if b.date.day != 7])
        self.assertEqual(t["n"], 2)   # 3 common dates -> 2 daily changes


if __name__ == "__main__":
    unittest.main()
