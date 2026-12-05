import csv
import datetime
import json
import os
import tempfile
import unittest
from unittest import mock

from lab import events
from lab.data import Bar

D = datetime.date
FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def _read(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def _bars(*days):
    return [Bar(d, 1, 1, 1, 1, 1, 1) for d in days]


class FredTests(unittest.TestCase):
    def test_parse_fred_skips_missing_and_reads_either_header(self):
        levels = events.parse_fred(_read("fred_dfedtaru.csv"))
        self.assertEqual(len(levels), 6)
        self.assertEqual(levels[0], (D(2022, 3, 15), 0.25))
        legacy = events.parse_fred("DATE,DFEDTAR\n2001-01-03,6.0000\n2001-01-04,.\n")
        self.assertEqual(legacy, [(D(2001, 1, 3), 6.0)])

    def test_parse_fred_changes(self):
        levels = events.parse_fred(_read("fred_dfedtaru.csv"))
        self.assertEqual(events.changes(levels),
                         [(D(2022, 3, 17), 0.25), (D(2022, 5, 5), 0.5)])

    def test_combine_target_switches_series_on_2008_12_16(self):
        old = [(D(2008, 12, 15), 1.0), (D(2008, 12, 16), 1.0)]
        new = [(D(2008, 12, 16), 0.25), (D(2008, 12, 17), 0.25)]
        self.assertEqual(events.combine_target(old, new),
                         [(D(2008, 12, 15), 1.0), (D(2008, 12, 16), 0.25), (D(2008, 12, 17), 0.25)])

    def test_fomc_changes_refresh_saves_and_failure_falls_back(self):
        levels = events.parse_fred(_read("fred_dfedtaru.csv"))
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(events, "target_levels", return_value=levels):
                got = events.fomc_changes(root=root, refresh=True)
            self.assertEqual(got[0], (D(2022, 3, 17), 0.25))
            path = os.path.join(root, "events", "fomc_changes.csv")
            with open(path, encoding="utf-8") as f:
                self.assertEqual(next(csv.reader(f)), ["date", "delta"])
            with mock.patch.object(events, "target_levels", side_effect=OSError("down")):
                self.assertEqual(events.fomc_changes(root=root, refresh=True), got)
                self.assertEqual(events.fomc_changes(root=root, refresh=False), got)

    def test_fomc_changes_failure_without_cache_names_source(self):
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(events, "target_levels", side_effect=OSError("down")):
                with self.assertRaises(RuntimeError) as cm:
                    events.fomc_changes(root=root, refresh=True)
            self.assertIn("fred.stlouisfed.org", str(cm.exception))


class ClassifyMeetingsTests(unittest.TestCase):
    def test_hike_with_next_day_effect(self):
        target = [(D(2022, 3, 14), 0.25), (D(2022, 3, 15), 0.25), (D(2022, 3, 16), 0.25),
                  (D(2022, 3, 17), 0.50), (D(2022, 3, 18), 0.50)]
        self.assertEqual(events.classify_meetings([D(2022, 3, 16)], target),
                         [(D(2022, 3, 16), "hike")])

    def test_same_day_cut(self):
        target = [(D(2008, 12, 15), 1.0), (D(2008, 12, 16), 0.25),
                  (D(2008, 12, 17), 0.25), (D(2008, 12, 18), 0.25)]
        self.assertEqual(events.classify_meetings([D(2008, 12, 16)], target),
                         [(D(2008, 12, 16), "cut")])

    def test_hold(self):
        target = [(D(2023, 9, 19), 5.5), (D(2023, 9, 20), 5.5), (D(2023, 9, 21), 5.5),
                  (D(2023, 9, 22), 5.5)]
        self.assertEqual(events.classify_meetings([D(2023, 9, 20)], target),
                         [(D(2023, 9, 20), "hold")])

    def test_sunday_announcement_cut(self):
        target = [(D(2020, 3, 13), 1.75), (D(2020, 3, 14), 1.75), (D(2020, 3, 15), 1.75),
                  (D(2020, 3, 16), 1.0), (D(2020, 3, 17), 1.0)]
        self.assertEqual(events.classify_meetings([D(2020, 3, 15)], target),
                         [(D(2020, 3, 15), "cut")])

    def test_future_meeting_is_pending(self):
        target = [(D(2026, 12, 1), 4.0), (D(2026, 12, 2), 4.0)]
        self.assertEqual(events.classify_meetings([D(2026, 12, 9)], target),
                         [(D(2026, 12, 9), "pending")])


class FomcMeetingsTests(unittest.TestCase):
    def test_reads_committed_table(self):
        rows = events.fomc_meetings()
        self.assertIn((D(2022, 3, 16), "hike"), rows)
        self.assertIn((D(2020, 3, 15), "cut"), rows)
        self.assertEqual(rows, sorted(rows))


class SecTests(unittest.TestCase):
    def test_parse_sec_202_only(self):
        js = json.loads(_read("sec_submissions.json"))
        self.assertEqual(events.parse_sec(js), [
            (D(2025, 12, 17), "AMC"), (D(2026, 9, 30), "AMC")])

    def test_parse_sec_page_of_older_filings(self):
        page = json.loads(_read("sec_submissions_old.json"))
        self.assertEqual(events.parse_sec(page), [
            (D(2011, 2, 17), "DURING"),
            (D(2012, 3, 29), "AMC")])  # 00:49 UTC on 3/30 is 20:49 on 3/29 Eastern

    def test_timing_is_eastern_clock_converted_from_utc(self):
        def one(stamp):
            page = {"form": ["8-K"], "items": ["2.02"], "acceptanceDateTime": [stamp],
                    "filingDate": [stamp[:10]]}
            return events.parse_sec(page)[0]
        self.assertEqual(one("2026-07-15T11:30:00.000Z"), (D(2026, 7, 15), "BMO"))  # 07:30 EDT
        self.assertEqual(one("2026-01-15T14:00:00.000Z"), (D(2026, 1, 15), "BMO"))  # 09:00 EST
        self.assertEqual(one("2026-01-15T14:30:00.000Z"), (D(2026, 1, 15), "DURING"))  # 09:30 EST
        self.assertEqual(one("2026-07-15T19:59:00.000Z"), (D(2026, 7, 15), "DURING"))  # 15:59 EDT
        self.assertEqual(one("2026-07-15T20:00:00.000Z"), (D(2026, 7, 15), "AMC"))  # 16:00 EDT
        self.assertEqual(one("2026-01-15T21:00:00.000Z"), (D(2026, 1, 15), "AMC"))  # 16:00 EST
        self.assertEqual(one("2005-03-29T22:10:06.000Z"), (D(2005, 3, 29), "AMC"))
        # DST boundaries: 2026-03-08 (second Sunday of March), 2005 used the April rule
        self.assertEqual(one("2026-03-09T13:30:00.000Z"), (D(2026, 3, 9), "DURING"))  # 09:30 EDT
        self.assertEqual(one("2005-03-15T14:00:00.000Z"), (D(2005, 3, 15), "BMO"))  # EST in March 2005

    def test_earnings_dates_reads_files_pages_and_caches(self):
        main = json.loads(_read("sec_submissions.json"))
        page = json.loads(_read("sec_submissions_old.json"))

        def fake_get(url):
            if url.endswith("CIK0000723125.json"):
                return main
            if url.endswith("CIK0000723125-submissions-001.json"):
                return page
            raise AssertionError(url)

        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(events, "_get_json", side_effect=fake_get):
                got = events.earnings_dates("MU", root=root, refresh=True)
            self.assertEqual(got[0], (D(2011, 2, 17), "DURING"))
            self.assertEqual(got[-1], (D(2026, 9, 30), "AMC"))
            self.assertEqual(len(got), 4)
            with mock.patch.object(events, "_get_json", side_effect=OSError("down")):
                self.assertEqual(events.earnings_dates("MU", root=root, refresh=True), got)
                self.assertEqual(events.earnings_dates("MU", root=root, refresh=False), got)

    def test_cik_from_committed_map(self):
        self.assertEqual(events._cik("MU"), 723125)
        self.assertEqual(events._cik("mu"), 723125)

    def test_cik_unknown_ticker_raises_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(events, "_CIK_LOCAL_CSV", os.path.join(tmp, "cik_local.csv")):
                with self.assertRaises(ValueError) as cm:
                    events._cik("ZZZZ")
        self.assertIn("lab/cik.csv", str(cm.exception))

    def test_cik_reads_the_local_map_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, "cik_local.csv")
            with open(local, "w", encoding="utf-8", newline="") as f:
                f.write('ticker,cik,name\nMU,999,Made-up duplicate\nZZZZ,1234567,"Made-up Holdings, Inc."\n')
            with mock.patch.object(events, "_CIK_LOCAL_CSV", local):
                self.assertEqual(events._cik("zzzz"), 1234567)
                self.assertEqual(events._cik("MU"), 723125)          # the committed map wins

    def test_cik_map_rows_are_valid_and_unique(self):
        with open(events._CIK_CSV, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["ticker"] for r in rows], sorted(r["ticker"] for r in rows))
        self.assertEqual(len({r["ticker"] for r in rows}), len(rows))
        for r in rows:
            self.assertTrue(r["cik"].isdigit() and int(r["cik"]) > 0, r)
            self.assertTrue(r["name"])

    def test_committed_map_holds_only_the_tickers_standing_uses(self):
        import standing
        with open(events._CIK_CSV, encoding="utf-8", newline="") as f:
            tickers = [r["ticker"] for r in csv.DictReader(f)]
        self.assertEqual(sorted(tickers), sorted(standing.TICKERS))

    def test_local_map_is_git_ignored(self):
        with open(os.path.join(os.path.dirname(events._CIK_CSV), os.pardir, ".gitignore"), encoding="utf-8") as f:
            self.assertIn("lab/cik_local.csv", f.read().split())

    def test_earnings_failure_without_cache_names_source(self):
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(events, "_get_json", side_effect=OSError("down")):
                with self.assertRaises(RuntimeError) as cm:
                    events.earnings_dates("MU", root=root, refresh=True)
            self.assertIn("sec.gov", str(cm.exception))


class ReactionIndexTests(unittest.TestCase):
    bars = _bars(D(2026, 9, 29), D(2026, 9, 30), D(2026, 10, 1), D(2026, 10, 2))

    def test_reaction_index_amc_next_day(self):
        self.assertEqual(events.reaction_index(self.bars, D(2026, 9, 30), "AMC"), 2)

    def test_reaction_index_bmo_and_during_same_day(self):
        self.assertEqual(events.reaction_index(self.bars, D(2026, 9, 30), "BMO"), 1)
        self.assertEqual(events.reaction_index(self.bars, D(2026, 9, 30), "DURING"), 1)

    def test_reaction_index_holiday_rolls_forward(self):
        bars = _bars(D(2026, 11, 25), D(2026, 11, 27), D(2026, 11, 30))
        self.assertEqual(events.reaction_index(bars, D(2026, 11, 26), "BMO"), 1)
        self.assertEqual(events.reaction_index(bars, D(2026, 11, 25), "AMC"), 1)

    def test_reaction_index_none_past_the_data(self):
        self.assertIsNone(events.reaction_index(self.bars, D(2026, 10, 2), "AMC"))
        self.assertIsNone(events.reaction_index(self.bars, D(2026, 10, 5), "BMO"))


if __name__ == "__main__":
    unittest.main()
