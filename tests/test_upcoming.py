import datetime
import os
import tempfile
import unittest

from lab.upcoming import due, load_upcoming

D = datetime.date
HEADER = "date,time_jst,kind,detail,importance,source\n"


def _row(date, time_jst, importance="高", detail="x"):
    return {"date": date, "time_jst": time_jst, "kind": "FOMC", "detail": detail,
            "importance": importance, "source": "https://example.org"}


def _calendar(rows, first=D(2026, 11, 28), last=D(2026, 12, 12)):
    """{day: [(detail, edition)]} for every day in [first, last] on which due() returns something."""
    out, day = {}, first
    while day <= last:
        got = [(r["detail"], e) for r, e in due(rows, day)]
        if got:
            out[day] = got
        day += datetime.timedelta(days=1)
    return out


class DueTest(unittest.TestCase):
    def test_evening_row_second_edition_on_the_day(self):
        # 22:30 JST is after the 18:00 run of the same day
        self.assertEqual(_calendar([_row("2026-12-07", "22:30")]),
                         {D(2026, 12, 4): [("x", "第1版")], D(2026, 12, 7): [("x", "第2版")]})

    def test_morning_row_second_edition_the_day_before(self):
        # nothing on 12/4, 12/5 or 12/7: the 12/7 18:00 run comes after a morning event
        self.assertEqual(_calendar([_row("2026-12-07", "朝")]),
                         {D(2026, 12, 3): [("x", "第1版")], D(2026, 12, 6): [("x", "第2版")]})

    def test_undecided_time_behaves_like_morning(self):
        self.assertEqual(_calendar([_row("2026-12-07", "未定")]),
                         {D(2026, 12, 3): [("x", "第1版")], D(2026, 12, 6): [("x", "第2版")]})

    def test_boundary_at_2000(self):
        self.assertEqual(_calendar([_row("2026-12-07", "19:59")]),
                         {D(2026, 12, 3): [("x", "第1版")], D(2026, 12, 6): [("x", "第2版")]})
        self.assertEqual(_calendar([_row("2026-12-07", "20:00")]),
                         {D(2026, 12, 4): [("x", "第1版")], D(2026, 12, 7): [("x", "第2版")]})

    def test_early_morning_clock_time_is_the_day_before(self):
        self.assertEqual(_calendar([_row("2026-12-10", "04:00")]),
                         {D(2026, 12, 6): [("x", "第1版")], D(2026, 12, 9): [("x", "第2版")]})

    def test_medium_never_due(self):
        rows = [_row("2026-12-07", t, importance="中") for t in ("22:30", "20:00", "19:59", "朝", "未定")]
        self.assertEqual(_calendar(rows), {})

    def test_two_events_on_one_day(self):
        rows = [_row("2026-12-10", "未定", detail="fomc"), _row("2026-12-10", "22:30", detail="cpi")]
        self.assertEqual(_calendar(rows),
                         {D(2026, 12, 6): [("fomc", "第1版")], D(2026, 12, 7): [("cpi", "第1版")],
                          D(2026, 12, 9): [("fomc", "第2版")], D(2026, 12, 10): [("cpi", "第2版")]})

    def test_invalid_time_raises(self):
        with self.assertRaises(ValueError):
            due([_row("2026-12-07", "夜")], D(2026, 12, 4))


class LoadTest(unittest.TestCase):
    def _load(self, body):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "e.csv")
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(HEADER + body)
            return load_upcoming(p)

    def test_load_sorted_by_date(self):
        rows = self._load("2026-12-10,朝,決算,b,高,u\n2026-12-04,22:30,雇用統計,a,高,u\n")
        self.assertEqual([r["date"] for r in rows], ["2026-12-04", "2026-12-10"])

    def test_load_sorts_within_a_day_by_clock(self):
        # 朝 counts as 08:00; 未定 comes after every known time
        rows = self._load("2026-12-10,22:30,CPI,cpi,高,u\n"
                          "2026-12-10,未定,FOMC,fomc,高,u\n"
                          "2026-12-10,朝,決算,avgo,高,u\n"
                          "2026-12-10,09:00,決算,nine,中,u\n"
                          "2026-12-10,04:00,決算,four,中,u\n"
                          "2026-12-04,22:30,雇用統計,jobs,高,u\n")
        self.assertEqual([r["detail"] for r in rows], ["jobs", "four", "avgo", "nine", "cpi", "fomc"])

    def test_invalid_time_jst_raises_naming_the_row(self):
        for bad in ("25:00", "12:60", "9:30", "24:00", "夜", ""):
            with self.subTest(time_jst=bad):
                with self.assertRaises(ValueError) as cm:
                    self._load("2026-12-04,22:30,雇用統計,good,高,u\n2026-12-10,%s,CPI,badrow,高,u\n" % bad)
                msg = str(cm.exception)
                self.assertIn("line 3", msg)
                self.assertIn("badrow", msg)
                self.assertIn("time_jst", msg)

    def test_clock_times_at_the_ends_of_the_day_are_valid(self):
        rows = self._load("2026-12-10,23:59,CPI,late,高,u\n2026-12-10,00:00,CPI,early,高,u\n")
        self.assertEqual([r["detail"] for r in rows], ["early", "late"])

    def test_invalid_importance_raises_naming_the_row(self):
        for bad in ("低", "high", ""):
            with self.subTest(importance=bad):
                with self.assertRaises(ValueError) as cm:
                    self._load("2026-12-10,22:30,CPI,badrow,%s,u\n" % bad)
                msg = str(cm.exception)
                self.assertIn("line 2", msg)
                self.assertIn("badrow", msg)
                self.assertIn("importance", msg)

    def test_shipped_csv_is_valid(self):
        p = os.path.join(os.path.dirname(__file__), "..", "events_upcoming.csv")
        rows = load_upcoming(p)          # raises on a bad time_jst or importance
        self.assertTrue(rows)
        for r in rows:
            D.fromisoformat(r["date"])
            self.assertIn(r["kind"], ("雇用統計", "FOMC", "CPI", "決算", "日銀"))
            self.assertTrue(r["source"].startswith("https://"))


if __name__ == "__main__":
    unittest.main()
