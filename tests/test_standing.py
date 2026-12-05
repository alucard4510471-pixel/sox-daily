import datetime
import json
import os
import random
import re
import statistics
import tempfile
import unittest
from unittest import mock

import standing
from lab import data, events, study
from lab.data import Bar

D = datetime.date


def _paren(label):
    return "（%s）" % label if label else ""


def _series(start, n, seed, drift=0.0004, vol=0.02):
    rnd = random.Random(seed)
    out, price, day = [], 100.0, start
    while len(out) < n:
        if day.weekday() < 5:
            price *= 1 + rnd.gauss(drift, vol)
            out.append(Bar(day, price, price * 1.01, price * 0.99, price, price, 1000))
        day += datetime.timedelta(days=1)
    return out


def _linear(start, n, base, step=1.0):
    """n weekday bars from start; the close of bar i is base + step * i (open/high/low the same)."""
    out, day = [], start
    while len(out) < n:
        if day.weekday() < 5:
            c = base + step * len(out)
            out.append(Bar(day, c, c, c, c, c, 1))
        day += datetime.timedelta(days=1)
    return out


def _write_fixture(root):
    start = D(2003, 1, 6)
    for i, sym in enumerate(["^SOX", "^NDX", "MU", "NVDA", "AVGO"]):
        data._write_csv(os.path.join(root, "data", data.safe(sym) + ".csv"), _series(start, 3200, i))
    for i, sym in enumerate(["SOXL", "TQQQ"]):  # real ETFs only from 2012
        data._write_csv(os.path.join(root, "data", data.safe(sym) + ".csv"), _series(D(2012, 1, 2), 2400, 10 + i))
    rows = [("2008-05-08", "AMC"), ("2012-06-20", "AMC"), ("2014-03-18", "BMO"), ("2019-09-24", "AMC"),
            ("2021-12-21", "AMC"), ("2023-06-28", "AMC")]
    for t in ("MU", "NVDA", "AVGO"):
        events._write_rows(os.path.join(root, "events", "earnings_%s.csv" % t), ["date", "timing"], rows)


class StandingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        _write_fixture(cls.tmp.name)
        cls.out = os.path.join(cls.tmp.name, "out")
        cls.res = standing.run_all(cls.tmp.name, cls.out, D(2015, 12, 3), refresh=False)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_run_all_shape(self):
        res = self.res
        self.assertEqual(set(res), {"asof", "generated_utc", "data_through", "last_earnings", "unavailable",
                                    "events", "synthetic", "baseline", "state"})
        self.assertEqual(res["unavailable"], {})
        self.assertEqual(res["asof"], "2015-12-03")
        for kind in ("FOMC_hike", "FOMC_hold", "FOMC_cut", "earnings_MU", "earnings_NVDA", "earnings_AVGO"):
            self.assertIn(kind, res["events"])
        self.assertNotIn("earnings_TSM", res["events"])
        for sym in ("SOX", "NDX", "SOXL", "TQQQ"):
            for h in ("d0", "d1", "d5", "d21"):
                self.assertEqual(set(res["events"]["FOMC_hold"][sym][h]),
                                 {"n", "median", "mean", "pct_up", "p25", "p75", "label"})
        self.assertIn("MU", res["events"]["earnings_MU"])
        self.assertGreater(res["events"]["FOMC_hold"]["SOX"]["d0"]["n"], 5)
        names = [s["name"] for s in res["state"]]
        self.assertEqual(len(names), 10)
        plan_keys = {"name", "condition", "n", "fwd21", "fwd63", "base21", "base63", "robust", "label"}
        for s in res["state"]:
            extra = {"groups"} if s["name"].endswith("_20日線の最初の試し") else set()
            self.assertEqual(set(s), plan_keys | {"n63", "label63", "n_episodes"} | extra, s["name"])
        self.assertTrue(os.path.exists(os.path.join(self.out, "standing.json")))
        with open(os.path.join(self.out, "standing.md"), encoding="utf-8") as f:
            md = f.read()
        self.assertIn("日付表が無いので未掲載", md)
        self.assertIn("作り値", md)

    def test_no_raw_prices_published(self):
        with open(os.path.join(self.out, "standing.json"), encoding="utf-8") as f:
            text = f.read()
        json.loads(text)
        self.assertIsNone(re.search(r"(-?\d+\.?\d*(e-?\d+)?\s*,\s*){30,}", text))

    def test_state_counts_are_the_measured_episodes(self):
        for s in self.res["state"]:
            self.assertEqual((s["n"], s["label"]), (s["fwd21"]["n"], study.label_n(s["fwd21"]["n"])), s["name"])
            self.assertEqual((s["n63"], s["label63"]), (s["fwd63"]["n"], study.label_n(s["fwd63"]["n"])), s["name"])
            self.assertGreaterEqual(s["n_episodes"], s["n"], s["name"])
            self.assertGreaterEqual(s["n"], s["n63"], s["name"])
            if "日線からの離れ" in s["name"] or "高値からの下げ" in s["name"]:
                # today is inside its own band: the newest band episode has no 21-day result yet
                self.assertGreater(s["n_episodes"], s["n"], s["name"])

    def test_json_carries_everything_the_markdown_shows(self):
        # standing.json is what the cloud task reads: the Markdown must be rebuilt from it alone
        with open(os.path.join(self.out, "standing.json"), encoding="utf-8") as f:
            js = json.load(f)
        with open(os.path.join(self.out, "standing.md"), encoding="utf-8") as f:
            md = f.read()
        self.assertEqual(standing._markdown(js), md)
        syms = {"SOX", "NDX", "SOXL", "TQQQ", "MU", "NVDA", "AVGO"}
        self.assertEqual(set(js["baseline"]), syms)
        self.assertEqual(set(js["data_through"]), syms)
        self.assertEqual(set(js["last_earnings"]), {"MU", "NVDA", "AVGO"})
        for kind, block in js["events"].items():
            self.assertEqual(set(js["synthetic"][kind]), set(block), kind)
            for sym in block:
                self.assertEqual(set(js["baseline"][sym]), set(standing.HNAME), (kind, sym))
        for s in js["state"]:
            self.assertRegex(s["robust"], r"（3つのうち\d）$")
            if s["name"].endswith("_20日線の最初の試し"):
                self.assertEqual(set(s["groups"]), {"lost", "held"})
                for g in s["groups"].values():
                    self.assertEqual(set(g), {"n", "broke", "median63", "label"})

    def test_every_verdict_says_how_many_checks_applied(self):
        for s in self.res["state"]:
            m = re.search(r"（3つのうち(\d)）$", s["robust"])
            self.assertIsNotNone(m, s["robust"])
            self.assertEqual(int(m.group(1)), 3 - s["robust"].count("該当なし"), s["robust"])
        for s in self.res["state"]:
            if s["name"].endswith("_デッドクロス直後"):
                self.assertNotIn("該当なし", s["robust"])      # the shift check runs (MA-length variants)

    def test_markdown_labels_every_count(self):
        with open(os.path.join(self.out, "standing.md"), encoding="utf-8") as f:
            md = f.read()
        for s in self.res["state"]:
            self.assertIn("21日 n=%d%s／63日 n=%d%s" % (s["n"], _paren(s["label"]), s["n63"], _paren(s["label63"])),
                          md, s["name"])
            if "groups" in s:
                for key, word in (("lost", "割った"), ("held", "割らなかった")):
                    g = s["groups"][key]
                    self.assertIn("%s %d回%s" % (word, g["n"], _paren(g["label"])), md, (s["name"], key))


class EventWindowTests(unittest.TestCase):
    """d0/d1/d5/d21 are cumulative from the close before the reaction day (Ruling 25)."""
    bars = _linear(D(2020, 1, 1), 60, 100.0)          # close of bar i is 100 + i; 2020-01-01 is a Wednesday

    def test_same_day_event_measured_from_the_close_before(self):
        for timing in ("DURING", "BMO"):
            got = standing._event_row(self.bars, self.bars[10].date, timing)       # reacts on bar 10
            self.assertEqual(got, [110 / 109 - 1, 111 / 109 - 1, 115 / 109 - 1, 131 / 109 - 1], timing)

    def test_amc_event_reacts_the_next_day(self):
        got = standing._event_row(self.bars, self.bars[10].date, "AMC")             # reacts on bar 11
        self.assertEqual(got, [111 / 110 - 1, 112 / 110 - 1, 116 / 110 - 1, 132 / 110 - 1])

    def test_sunday_announcement_reacts_on_monday(self):
        self.assertEqual((self.bars[2].date, self.bars[3].date), (D(2020, 1, 3), D(2020, 1, 6)))
        got = standing._event_row(self.bars, D(2020, 1, 5), "DURING")           # Sunday: Friday's close to Monday's
        self.assertEqual(got, [103 / 102 - 1, 104 / 102 - 1, 108 / 102 - 1, 124 / 102 - 1])

    def test_window_past_the_data_is_none(self):
        got = standing._event_row(self.bars, self.bars[50].date, "DURING")
        self.assertEqual(got, [150 / 149 - 1, 151 / 149 - 1, 155 / 149 - 1, None])


class SpliceTests(unittest.TestCase):
    """SOXL/TQQQ: the 3x synthetic before the fund's first real bar, the real fund from it on."""
    synth = _linear(D(2020, 1, 1), 80, 1000.0, step=10.0)       # synthetic bar i closes at 1000 + 10 i
    real = [Bar(b.date, 50.0 + j, 50.0 + j, 50.0 + j, 50.0 + j, 50.0 + j, 1)
            for j, b in enumerate(synth[30:])]                   # the fund starts on synthetic bar 30

    def _d0(self, day, timing):
        out, n_synth = standing._measure([(day, timing)], self.real, self.synth)
        return out["d0"]["median"], n_synth

    def test_event_before_the_launch_uses_the_synthetic(self):
        self.assertEqual(self._d0(self.synth[10].date, "DURING"), (1100 / 1090 - 1, 1))

    def test_amc_the_day_before_the_launch_still_uses_the_synthetic(self):
        self.assertEqual(self._d0(self.synth[29].date, "AMC"), (1300 / 1290 - 1, 1))

    def test_event_after_the_launch_uses_the_real_fund(self):
        self.assertEqual(self._d0(self.synth[40].date, "DURING"), (60 / 59 - 1, 0))     # real bar 10

    def test_counts_across_the_launch(self):
        dates = ([(self.synth[k].date, "DURING") for k in (5, 10, 20)] + [(self.synth[29].date, "AMC")]
                 + [(self.synth[k].date, "DURING") for k in (35, 45)])
        out, n_synth = standing._measure(dates, self.real, self.synth)
        self.assertEqual(n_synth, 4)
        self.assertEqual([out[h]["n"] for h in standing.HNAME], [6, 6, 6, 6])

    def test_event_block_counts_the_synthetic_per_symbol(self):
        idx = _linear(D(2020, 1, 1), 80, 500.0)
        tqqq = [Bar(b.date, 70.0 + j, 70.0 + j, 70.0 + j, 70.0 + j, 70.0 + j, 1)
                for j, b in enumerate(self.synth[15:])]          # starts on synthetic bar 15
        bars = {"SOX": idx, "NDX": idx, "SOXL": self.real, "SOXL_synth": self.synth,
                "TQQQ": tqqq, "TQQQ_synth": self.synth}
        dates = ([(self.synth[k].date, "DURING") for k in (5, 10, 20)] + [(self.synth[29].date, "AMC")]
                 + [(self.synth[k].date, "DURING") for k in (35, 45)])
        out, synth_n = standing._event_block(dates, bars, ("MU", idx))
        self.assertEqual(synth_n, {"SOX": 0, "NDX": 0, "SOXL": 4, "TQQQ": 2, "MU": 0})
        self.assertEqual(out["TQQQ"]["d0"]["n"], 6)


KNOWN_START = D(2019, 1, 1)
KNOWN_SOX = _linear(KNOWN_START, 420, 100.0)                     # ^SOX bar i closes at 100 + i
KNOWN_MEETINGS = [(KNOWN_SOX[60].date, "hold"), (KNOWN_SOX[150].date, "hike"), (KNOWN_SOX[160].date, "hold"),
                  (KNOWN_SOX[180].date, "cut"), (KNOWN_SOX[190].date, "pending")]


def _write_known_world(root):
    """Bars with known closes: ^SOX 100 + i, ^NDX 200 + i, MU 300 + i, NVDA 400 + i, AVGO 500 + i (5 bars
    shorter); SOXL/TQQQ start on bar 100 at 150 + j; every company reports after the close of bar 200."""
    for sym, base in (("^SOX", 100.0), ("^NDX", 200.0), ("MU", 300.0), ("NVDA", 400.0), ("AVGO", 500.0)):
        bars = _linear(KNOWN_START, 420, base)
        data._write_csv(os.path.join(root, "data", data.safe(sym) + ".csv"), bars[:415] if sym == "AVGO" else bars)
    for sym in ("SOXL", "TQQQ"):
        data._write_csv(os.path.join(root, "data", sym + ".csv"), _linear(KNOWN_START, 420, 50.0)[100:])
    for t in ("MU", "NVDA", "AVGO"):
        events._write_rows(os.path.join(root, "events", "earnings_%s.csv" % t), ["date", "timing"],
                           [(KNOWN_SOX[200].date.isoformat(), "AMC")])


class KnownPathTests(unittest.TestCase):
    """run_all on bars with known closes and a stubbed meetings table."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.tmp.name
        cls.sox = KNOWN_SOX
        _write_known_world(root)
        cls.out = os.path.join(root, "out")
        cls.before = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        with mock.patch.object(events, "fomc_meetings", return_value=KNOWN_MEETINGS):
            cls.res = standing.run_all(root, cls.out, D(2020, 8, 3), refresh=False)
        cls.after = datetime.datetime.now(datetime.timezone.utc)
        with open(os.path.join(cls.out, "standing.md"), encoding="utf-8") as f:
            cls.md = f.read()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_generated_time_and_data_dates(self):
        res = self.res
        made = datetime.datetime.strptime(res["generated_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        self.assertTrue(self.before <= made <= self.after, res["generated_utc"])
        last = self.sox[-1].date.isoformat()
        self.assertEqual(res["data_through"], {"SOX": last, "NDX": last, "SOXL": last, "TQQQ": last,
                                               "MU": last, "NVDA": last, "AVGO": self.sox[414].date.isoformat()})
        reported = self.sox[200].date.isoformat()
        self.assertEqual(res["last_earnings"], {"MU": reported, "NVDA": reported, "AVGO": reported})
        header = self.md.split("\n## ")[0]
        self.assertIn(res["generated_utc"], header)
        for sym, day in list(res["data_through"].items()) + list(res["last_earnings"].items()):
            self.assertIn("%s %s" % (sym, day), header)

    def test_baseline_per_symbol_uses_the_event_horizons(self):
        base = self.res["baseline"]
        self.assertEqual(sorted(base), ["AVGO", "MU", "NDX", "NVDA", "SOX", "SOXL", "TQQQ"])
        for sym in base:
            self.assertEqual(sorted(base[sym]), ["d0", "d1", "d21", "d5"])
        # every bar is a "close before the reaction day": d0 = 1 bar on, d21 = 22 bars on
        self.assertEqual(base["SOX"]["d0"]["n"], 419)
        self.assertEqual(base["SOX"]["d0"]["median"], 310 / 309 - 1)
        self.assertEqual(base["SOX"]["d21"]["n"], 398)
        self.assertEqual(base["SOX"]["d21"]["median"], statistics.median([(122 + i) / (100 + i) - 1 for i in range(398)]))
        self.assertEqual(base["MU"]["d0"]["median"], 510 / 509 - 1)       # the company's own bars

    def test_fund_baseline_splices_synthetic_and_real_like_the_events(self):
        # windows starting before the fund's first bar on the 3x synthetic (100 of them), later ones on
        # the fund (319): every synthetic day (>1.4%) is above every real one (<0.7%), so the median is
        # the 210th smallest real day, j = 109
        self.assertEqual(self.res["baseline"]["SOXL"]["d0"]["n"], 419)
        self.assertEqual(self.res["baseline"]["SOXL"]["d0"]["median"], 260 / 259 - 1)

    def test_every_event_table_has_a_normal_row_per_symbol(self):
        for kind, block in self.res["events"].items():
            table = self.md.split("## %s\n" % kind)[1].split("\n## ")[0]
            for sym in block:
                cells = [standing._cell(self.res["baseline"][sym][h]) for h in standing.HNAME]
                self.assertIn("| %s 普段 | %s |" % (sym, " | ".join(cells)), table, (kind, sym))

    def test_kinds_follow_the_decisions_and_pending_is_skipped(self):
        ev = self.res["events"]
        self.assertEqual(sorted(k for k in ev if k.startswith("FOMC")), ["FOMC_cut", "FOMC_hike", "FOMC_hold"])
        self.assertEqual([ev["FOMC_" + k]["SOX"]["d0"]["n"] for k in ("hike", "hold", "cut")], [1, 2, 1])
        self.assertEqual(ev["FOMC_hike"]["SOX"]["d0"]["median"], 250 / 249 - 1)
        self.assertEqual(ev["FOMC_hold"]["SOX"]["d0"]["median"], statistics.median([160 / 159 - 1, 260 / 259 - 1]))
        self.assertEqual(ev["FOMC_cut"]["SOX"]["d0"]["median"], 280 / 279 - 1)
        self.assertEqual(ev["FOMC_hike"]["NDX"]["d21"]["median"], 371 / 349 - 1)

    def test_amc_earnings_react_the_next_day(self):
        ev = self.res["events"]["earnings_MU"]
        self.assertEqual(ev["MU"]["d0"]["median"], 501 / 500 - 1)        # MU bar 201 over bar 200
        self.assertEqual(ev["SOX"]["d1"]["median"], 302 / 300 - 1)

    def test_synthetic_counts_in_the_json(self):
        syn = self.res["synthetic"]
        self.assertEqual(syn["FOMC_hold"], {"SOX": 0, "NDX": 0, "SOXL": 1, "TQQQ": 1})     # bar 60 is before bar 100
        self.assertEqual(syn["FOMC_hike"], {"SOX": 0, "NDX": 0, "SOXL": 0, "TQQQ": 0})
        self.assertEqual(syn["earnings_MU"], {"SOX": 0, "NDX": 0, "SOXL": 0, "TQQQ": 0, "MU": 0})
        self.assertIn("| SOXL（うち作り値 1回） |", self.md.split("## FOMC_hold\n")[1].split("\n## ")[0])


class ChecksTextTests(unittest.TestCase):
    def test_counts_the_checks_that_applied(self):
        self.assertEqual(standing._checks_text([("ずらし", [1, 1]), ("時代", [1, 1]), ("除外", [1])]),
                         "崩れない（ずらし同じ向き／時代同じ向き／除外同じ向き）（3つのうち3）")
        self.assertEqual(standing._checks_text([("ずらし", None), ("時代", [-1, -1]), ("除外", [-1])]),
                         "崩れない（ずらし該当なし／時代同じ向き／除外同じ向き）（3つのうち2）")
        self.assertEqual(standing._checks_text([("ずらし", [1, -1]), ("時代", [1, 1]), ("除外", [1])]),
                         "崩れる（ずらし向きが違う／時代同じ向き／除外同じ向き）（3つのうち3）")


class DeadCrossShiftTests(unittest.TestCase):
    """The shift check moves the moving-average lengths (Ruling 39) and keeps Ruling 29's direction."""
    base = {21: {"median": 0.01}, 63: {"median": 0.03}}

    def _shift(self, medians):
        calls = []

        def fake_rows(bars, fast=50, slow=200):
            calls.append((fast, slow))
            m = medians[(fast, slow)]
            return [{"date": D(2005, 1, 3), "fwd21": m, "fwd63": m}, {"date": D(2015, 1, 5), "fwd21": m, "fwd63": m}], False

        with mock.patch.object(standing, "_dead_rows", fake_rows):
            _, _, checks = standing._dead_state([], self.base)
        self.assertEqual(sorted(set(calls)), [(40, 200), (50, 150), (50, 200), (50, 250), (60, 200)])
        return dict(checks)["ずらし"]

    def test_all_variants_on_the_base_side_pass(self):
        medians = {(50, 200): -0.05, (40, 200): -0.04, (60, 200): -0.06, (50, 150): -0.03, (50, 250): -0.02}
        shift = self._shift(medians)
        self.assertEqual(shift, [-1, -1, -1, -1, -1])
        self.assertEqual(study.verdict(shift), "崩れない")

    def test_one_variant_on_the_other_side_fails(self):
        medians = {(50, 200): -0.05, (40, 200): -0.04, (60, 200): -0.06, (50, 150): -0.03, (50, 250): 0.02}
        shift = self._shift(medians)
        self.assertEqual(shift, [-1, -1, -1, -1, 1])
        self.assertEqual(study.verdict(shift), "崩れる")


class UnavailableTickerTests(unittest.TestCase):
    """An earnings ticker that cannot be fetched is marked 取得できず; FOMC and the market state still come out."""

    def _run(self, root, failing):
        real_load = standing.load

        def fake_load(sym, **kw):
            if sym == failing:
                raise OSError("Yahoo down")
            return real_load(sym, **kw)

        with mock.patch.object(standing, "load", fake_load), \
                mock.patch.object(events, "fomc_meetings", return_value=KNOWN_MEETINGS):
            return standing.run_all(root, os.path.join(root, "out"), D(2020, 8, 3), refresh=False)

    def test_failed_tickers_are_marked_and_the_rest_is_published(self):
        with tempfile.TemporaryDirectory() as root:
            _write_known_world(root)
            os.remove(os.path.join(root, "events", "earnings_AVGO.csv"))     # no SEC table and no fetch
            res = self._run(root, "NVDA")
            with open(os.path.join(root, "out", "standing.md"), encoding="utf-8") as f:
                md = f.read()
            with open(os.path.join(root, "out", "standing.json"), encoding="utf-8") as f:
                js = f.read()
        self.assertEqual(list(res["unavailable"]), ["NVDA", "AVGO"])
        self.assertTrue(res["unavailable"]["NVDA"].startswith("取得できず（Yahoo: OSError: Yahoo down"))
        self.assertTrue(res["unavailable"]["AVGO"].startswith("取得できず（SEC: RuntimeError"))
        self.assertEqual([k for k in res["events"] if k.startswith("earnings_")], ["earnings_MU"])
        self.assertEqual([k for k in res["events"] if k.startswith("FOMC_")], ["FOMC_hike", "FOMC_hold", "FOMC_cut"])
        self.assertEqual(len(res["state"]), 10)
        self.assertNotIn("NVDA", res["baseline"])
        self.assertNotIn("AVGO", res["baseline"])
        self.assertEqual((res["data_through"]["NVDA"], res["last_earnings"]["NVDA"], res["last_earnings"]["AVGO"]),
                         (None, None, None))
        self.assertIn("## earnings_NVDA\n\n取得できず（Yahoo: OSError: Yahoo down", md)
        self.assertIn("## earnings_AVGO\n\n取得できず（SEC: RuntimeError", md)
        self.assertNotIn(root, md)                 # the local data folder is not written out
        self.assertNotIn(json.dumps(root)[1:-1], js)

    def test_core_index_failure_still_aborts(self):
        with tempfile.TemporaryDirectory() as root:
            _write_known_world(root)
            with self.assertRaises(OSError):
                self._run(root, "^SOX")

    def test_reason_hides_a_relative_or_empty_data_folder(self):
        cached = os.path.join(".lab_data", "events", "earnings_MU.csv")
        self.assertEqual(standing._why("SEC", RuntimeError("no cache at %s" % cached), ".lab_data"),
                         "取得できず（SEC: RuntimeError: no cache at %s）" % os.path.join("<data>", "events", "earnings_MU.csv"))
        self.assertEqual(standing._why("SEC", RuntimeError("down"), ""), "取得できず（SEC: RuntimeError: down）")


class TwentyDayGroupTests(unittest.TestCase):
    def test_groups_count_low_breaks_and_the_63_day_median_with_labels(self):
        rows = [{"lost": True, "broke": True, "fwd63": 0.1}, {"lost": True, "broke": False, "fwd63": -0.2},
                {"lost": False, "broke": False, "fwd63": 0.3}]
        self.assertEqual(standing._groups(rows), {
            "lost": {"n": 2, "broke": 1, "median63": statistics.median([0.1, -0.2]), "label": "参考にとどめる"},
            "held": {"n": 1, "broke": 0, "median63": 0.3, "label": "参考にとどめる"}})

    def _entry(self, n_after):
        entries = standing._states("X", EpisodeWindowTests._bars(n_after), D(2002, 1, 1))
        return [s for s in entries if s["name"] == "X_20日線の最初の試し"][0]

    def test_complete_episode_is_counted_with_its_group(self):
        e = self._entry(200)
        self.assertEqual((e["n"], e["n63"], e["n_episodes"]), (1, 1, 1))
        self.assertEqual((e["groups"]["held"]["n"], e["groups"]["held"]["broke"]), (1, 0))   # kept rising
        self.assertEqual(e["groups"]["lost"]["n"], 0)

    def test_episode_with_an_open_window_is_found_but_not_counted(self):
        e = self._entry(60)
        self.assertEqual((e["n"], e["n63"], e["n_episodes"]), (0, 0, 1))
        self.assertEqual(e["groups"]["held"]["n"] + e["groups"]["lost"]["n"], 0)

    def test_now_flag_marks_an_episode_whose_window_is_still_open(self):
        self.assertIn("今：該当", self._entry(60)["condition"])          # 60 bars after: inside its 126 days
        self.assertIn("今：非該当", self._entry(200)["condition"])       # window closed


def _without_run_time(res):
    return {k: v for k, v in res.items() if k != "generated_utc"}


class StartCutTests(unittest.TestCase):
    def test_cache_reaching_back_to_1990_gives_the_same_result_as_one_from_1994(self):
        # the PC cache of ^NDX and MU starts 1990 (loaded once with load's default start); a fresh
        # runner's starts 1994 — both must give the same numbers
        series = {sym: _series(D(1990, 1, 2), 2900, i) for i, sym in enumerate(["^SOX", "^NDX", "MU", "NVDA", "AVGO"])}
        series.update({sym: _series(D(1997, 1, 2), 1100, 10 + i) for i, sym in enumerate(["SOXL", "TQQQ"])})
        earnings = [("1992-04-08", "AMC"), ("1995-03-08", "AMC"), ("1998-06-17", "BMO"), ("2000-09-21", "AMC")]
        results = []
        with tempfile.TemporaryDirectory() as tmp:
            for name, cut in (("from1990", None), ("from1994", D(1994, 1, 1))):
                root = os.path.join(tmp, name)
                for sym, bars in series.items():
                    kept = [b for b in bars if cut is None or b.date >= cut]
                    data._write_csv(os.path.join(root, "data", data.safe(sym) + ".csv"), kept)
                for t in ("MU", "NVDA", "AVGO"):
                    events._write_rows(os.path.join(root, "events", "earnings_%s.csv" % t), ["date", "timing"], earnings)
                results.append(standing.run_all(root, os.path.join(root, "out"), D(2001, 3, 1), refresh=False))
        self.assertEqual(_without_run_time(results[0]), _without_run_time(results[1]))


class EpisodeWindowTests(unittest.TestCase):
    @staticmethod
    def _bars(n_after):
        prices = [100.0] * 300 + [100 - 1.0 * k for k in range(1, 41)]      # 100 -> 60
        prices += [60 + 2.0 * k for k in range(1, 11)]                       # bounce to 80
        prices += [80 + 0.5 * k for k in range(1, n_after + 1)]              # keeps rising, no low break
        day, out = D(2000, 1, 3), []
        for p in prices:
            while day.weekday() >= 5:
                day += datetime.timedelta(days=1)
            out.append(Bar(day, p, p, p, p, p, 1))
            day += datetime.timedelta(days=1)
        return out

    def test_episode_needs_whole_126_day_window(self):
        self.assertEqual(len(standing._episodes(self._bars(200))), 1)     # window complete
        self.assertEqual(len(standing._episodes(self._bars(60))), 0)      # window runs past the last bar
        self.assertEqual(len(standing._episodes(self._bars(125))), 1)     # exact fit counts


if __name__ == "__main__":
    unittest.main()
