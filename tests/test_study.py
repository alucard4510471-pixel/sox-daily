import datetime
import unittest

from lab.data import Bar
from lab.study import (baseline, exclude, label_n, outcomes, select, split,
                       summary, verdict)


def _bars(closes):
    return [Bar(datetime.date(2026, 1, 1) + datetime.timedelta(k), 0, c + 1, c - 1, c, c, 0)
            for k, c in enumerate(closes)]


class StudyTest(unittest.TestCase):
    def test_select_declusters(self):
        self.assertEqual(select(100, lambda i: i in (10, 11, 12, 40, 41), gap=20), [10, 40])

    def test_select_gap_boundary_and_start(self):
        self.assertEqual(select(100, lambda i: i in (5, 25, 46), start=10, gap=20), [25, 46])
        self.assertEqual(select(100, lambda i: i in (10, 30, 51), gap=20), [10, 51])

    def test_outcomes_beyond_data_is_none(self):
        bars = [Bar(datetime.date(2026, 1, 1) + datetime.timedelta(k), 0, 101 + k, 99 + k, 100 + k, 100 + k, 0) for k in range(10)]
        r = outcomes(bars, [8], horizons=(1, 5))[0]
        self.assertIsNotNone(r["fwd1"])
        self.assertIsNone(r["fwd5"])
        self.assertIsNone(r["maxdd5"])
        self.assertIsNone(r["maxup5"])

    def test_outcomes_values(self):
        r = outcomes(_bars([100, 110, 90, 105]), [0], horizons=(1, 3))[0]
        self.assertEqual(r["date"], datetime.date(2026, 1, 1))
        self.assertEqual(r["close"], 100)
        self.assertAlmostEqual(r["fwd1"], 0.10)
        self.assertAlmostEqual(r["fwd3"], 0.05)
        self.assertAlmostEqual(r["maxdd3"], 89 / 100 - 1)
        self.assertAlmostEqual(r["maxup3"], 111 / 100 - 1)

    def test_outcomes_broke_level(self):
        lows = [100, 99, 98, 94, 97, 96]
        bars = [Bar(datetime.date(2026, 1, 1) + datetime.timedelta(k), 0, l + 2, l, l + 1, l + 1, 0) for k, l in enumerate(lows)]
        r = outcomes(bars, [0], horizons=(1,), level=lambda i: 95, within=5)[0]
        self.assertTrue(r["broke"])
        self.assertEqual(r["days_to_break"], 3)

    def test_outcomes_level_not_broken_and_unknown(self):
        bars = _bars([100, 100, 100, 100])
        r = outcomes(bars, [0], horizons=(1,), level=lambda i: 50, within=3)[0]
        self.assertIs(r["broke"], False)
        self.assertIsNone(r["days_to_break"])
        r = outcomes(bars, [0], horizons=(1,), level=lambda i: 50, within=10)[0]
        self.assertIsNone(r["broke"])
        self.assertIsNone(r["days_to_break"])

    def test_summary_empty(self):
        s = summary([None, None])
        self.assertEqual(s["n"], 0)
        self.assertEqual(s["label"], "参考にとどめる")
        self.assertIsNone(s["median"])

    def test_summary_values(self):
        s = summary([None, -1.0, 1.0, 2.0, 3.0])
        self.assertEqual(s["n"], 4)
        self.assertEqual(s["median"], 1.5)
        self.assertEqual(s["mean"], 1.25)
        self.assertEqual(s["pct_up"], 0.75)
        self.assertEqual(s["p25"], 0.5)
        self.assertEqual(s["p75"], 2.25)
        one = summary([2.0])
        self.assertEqual((one["p25"], one["p75"]), (2.0, 2.0))

    def test_baseline(self):
        b = baseline(_bars([100, 110, 99, 120]), horizons=(1, 2), start=1)
        self.assertEqual(b[1]["n"], 2)
        self.assertEqual(b[2]["n"], 1)

    def test_label_n(self):
        self.assertEqual(label_n(10), "")
        self.assertEqual(label_n(9), "数が少ない")
        self.assertEqual(label_n(5), "数が少ない")
        self.assertEqual(label_n(4), "参考にとどめる")

    def test_verdict(self):
        self.assertEqual(verdict([1, 1, 1]), "崩れない")
        self.assertEqual(verdict([-1, -1]), "崩れない")
        self.assertEqual(verdict([1, -1, 1]), "崩れる")
        self.assertEqual(verdict([1, 0]), "崩れる")
        self.assertEqual(verdict([]), "崩れる")

    def test_split_and_exclude(self):
        rows = [{"date": datetime.date(y, 6, 1)} for y in (2001, 2009, 2012)]
        before, after = split(rows)
        self.assertEqual([r["date"].year for r in before], [2001, 2009])
        self.assertEqual([r["date"].year for r in after], [2012])
        self.assertEqual([r["date"].year for r in exclude(rows)], [2009, 2012])
        self.assertEqual(len(exclude(rows, periods=())), 3)


if __name__ == "__main__":
    unittest.main()
