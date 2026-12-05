import datetime
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.parse

from unittest import mock

import lab.data
from lab.data import Bar, align, load, merge, parse_yahoo, safe, _write_csv

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "yahoo_sample.json")


class DataTest(unittest.TestCase):
    def test_parse_yahoo_fixture(self):
        with open(FIX, encoding="utf-8") as f:
            bars = parse_yahoo(json.load(f))
        self.assertEqual(len(bars), 5)  # the fixture has 6 rows, one with close=None
        self.assertTrue(all(b.close is not None for b in bars))
        self.assertEqual(bars, sorted(bars, key=lambda b: b.date))

    def test_local_date_uses_gmtoffset(self):
        js = {"chart": {"result": [{"meta": {"gmtoffset": 32400}, "timestamp": [1764705600],   # 2025-12-02 20:00 UTC
              "indicators": {"quote": [{"open": [1], "high": [2], "low": [0.5], "close": [1.5], "volume": [10]}]}}]}}
        self.assertEqual(parse_yahoo(js)[0].date, datetime.date(2025, 12, 3))   # 05:00 JST on the 3rd
        js["chart"]["result"][0]["meta"]["gmtoffset"] = -18000
        js["chart"]["result"][0]["timestamp"] = [1764730800]   # 2025-12-03 03:00 UTC = 22:00 EST on the 2nd
        self.assertEqual(parse_yahoo(js)[0].date, datetime.date(2025, 12, 2))

    def test_adjclose_falls_back_to_close(self):
        js = {"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": [1764720000],
              "indicators": {"quote": [{"open": [1], "high": [2], "low": [0.5], "close": [1.5], "volume": [10]}]}}]}}
        self.assertEqual(parse_yahoo(js)[0].adjclose, 1.5)

    def test_merge_overwrites_same_date(self):
        d = datetime.date(2026, 12, 3)
        old = [Bar(d, 1, 1, 1, 1.0, 1.0, 1)]
        new = [Bar(d, 1, 2, 1, 1.5, 1.5, 2)]
        self.assertEqual(merge(old, new)[0].close, 1.5)

    def test_merge_sorted(self):
        a = Bar(datetime.date(2026, 1, 5), 1, 1, 1, 1.0, 1.0, 1)
        b = Bar(datetime.date(2026, 1, 6), 1, 1, 1, 2.0, 2.0, 1)
        self.assertEqual(merge([b], [a]), [a, b])

    def test_align_common_dates(self):
        a = [Bar(datetime.date(2026, 1, k), 0, 0, 0, k, k, 0) for k in (5, 6, 7)]
        b = [Bar(datetime.date(2026, 1, k), 0, 0, 0, k, k, 0) for k in (6, 7, 8)]
        x, y = align(a, b)
        self.assertEqual([r.date.day for r in x], [6, 7])
        self.assertEqual([r.date.day for r in y], [6, 7])

    def test_safe(self):
        self.assertEqual(safe("^SOX"), "_SOX")
        self.assertEqual(safe("USDJPY=X"), "USDJPY_X")

    def test_root_is_the_folder_next_to_the_repository(self):
        # a copy of lab/data.py in <tmp>/repo/lab/ must point at <tmp>/前例ラボ, wherever <tmp> is
        with tempfile.TemporaryDirectory() as tmp:
            dst = os.path.join(tmp, "repo", "lab", "data.py")
            os.makedirs(os.path.dirname(dst))
            shutil.copy(lab.data.__file__, dst)
            spec = importlib.util.spec_from_file_location("copied_lab_data", dst)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.assertEqual(os.path.normcase(mod.ROOT), os.path.normcase(os.path.join(tmp, "前例ラボ")))

    def test_load_roundtrip_offline(self):
        bars = [Bar(datetime.date(2026, 1, 5), 1.5, 2.5, 1.0, 2.0, 1.9, 100),
                Bar(datetime.date(2026, 1, 6), 2.0, 3.0, 1.5, 2.5, 2.4, 200)]
        with tempfile.TemporaryDirectory() as tmp:
            _write_csv(os.path.join(tmp, "data", "_SOX.csv"), bars)
            self.assertEqual(load("^SOX", refresh=False, root=tmp), bars)

    def _bars(self, days, adj_factor=1.0):
        return [Bar(datetime.date(2026, 1, d), 1, 1, 1, 10.0, 10.0 * adj_factor, 1) for d in days]

    def test_refresh_incremental_when_ratio_unchanged(self):
        old = self._bars(range(1, 21))
        fresh = self._bars(range(15, 26))
        with tempfile.TemporaryDirectory() as tmp:
            _write_csv(os.path.join(tmp, "data", "X.csv"), old)
            with mock.patch.object(lab.data, "_fetch", return_value=fresh) as f:
                got = load("X", start="2000-01-01", root=tmp)
            f.assert_called_once_with("X", datetime.date(2026, 1, 10))
            self.assertEqual(got, merge(old, fresh))
            self.assertEqual(len(got), 25)

    def test_refresh_full_refetch_when_adjclose_rescaled(self):
        old = self._bars(range(1, 21))
        full = self._bars(range(1, 26), adj_factor=0.98)
        fresh = self._bars(range(15, 26), adj_factor=0.98)

        def fake(symbol, since):
            return full if since == datetime.date(2000, 1, 1) else fresh
        with tempfile.TemporaryDirectory() as tmp:
            _write_csv(os.path.join(tmp, "data", "X.csv"), old)
            with mock.patch.object(lab.data, "_fetch", side_effect=fake) as f:
                got = load("X", start="2000-01-01", root=tmp)
            self.assertEqual(f.call_args_list[-1][0], ("X", datetime.date(2000, 1, 1)))
            self.assertEqual(got, full)
            self.assertEqual(load("X", refresh=False, root=tmp), full)


CHART = {"chart": {"result": [{"meta": {"gmtoffset": -18000}, "timestamp": [1764685800],    # 2025-12-02 14:30 UTC
                               "indicators": {"quote": [{"open": [10.0], "high": [11.0], "low": [9.0],
                                                         "close": [10.5], "volume": [100]}],
                                              "adjclose": [{"adjclose": [10.5]}]}}],
                   "error": None}}


class RetryTest(unittest.TestCase):
    """Yahoo fetches retry: 4 rounds of query1 then query2, sleeping 2*(round+1) s after each failure."""

    def _urlopen(self, answers, seen):
        def fake(req, timeout=None):
            seen.append(req)
            answer = answers[len(seen) - 1]
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(json.dumps(answer).encode("utf-8"))
        return fake

    def test_load_survives_two_failed_attempts(self):
        seen, sleeps = [], []
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(lab.data.urllib.request, "urlopen",
                                   self._urlopen([OSError("q1 down"), OSError("q2 down"), CHART], seen)), \
                    mock.patch.object(lab.data.time, "sleep", side_effect=sleeps.append):
                bars = load("^SOX", start="1994-01-01", root=tmp)
        self.assertEqual([b.close for b in bars], [10.5])
        self.assertEqual([urllib.parse.urlsplit(r.full_url).netloc for r in seen],
                         ["query1.finance.yahoo.com", "query2.finance.yahoo.com", "query1.finance.yahoo.com"])
        self.assertEqual(sleeps, [2, 2])

    def test_url_uses_period1_period2_and_the_browser_agent(self):
        seen = []
        with mock.patch.object(lab.data.urllib.request, "urlopen", self._urlopen([CHART], seen)):
            lab.data._fetch("^SOX", datetime.date(1994, 1, 1), sleep=self.fail)
        url = urllib.parse.urlsplit(seen[0].full_url)
        self.assertEqual(url.path, "/v8/finance/chart/%5ESOX")
        query = urllib.parse.parse_qs(url.query)
        self.assertEqual(query["period1"], ["757382400"])           # 1994-01-01 00:00 UTC
        self.assertEqual(query["interval"], ["1d"])
        self.assertNotIn("range", query)
        self.assertEqual(seen[0].get_header("User-agent"), "Mozilla/5.0")

    def test_raises_the_last_error_after_four_rounds(self):
        seen, sleeps = [], []
        errors = [OSError("attempt %d" % i) for i in range(8)]
        with mock.patch.object(lab.data.urllib.request, "urlopen", self._urlopen(errors, seen)):
            with self.assertRaises(OSError) as cm:
                lab.data._fetch("^SOX", datetime.date(1994, 1, 1), sleep=sleeps.append)
        self.assertIs(cm.exception, errors[-1])
        self.assertEqual([urllib.parse.urlsplit(r.full_url).netloc[:6] for r in seen], ["query1", "query2"] * 4)
        self.assertEqual(sleeps, [2, 2, 4, 4, 6, 6, 8])                 # none after the last attempt

    def test_yahoo_error_document_is_retried(self):
        seen, sleeps = [], []
        error_doc = {"chart": {"result": None, "error": {"code": "Not Found", "description": "x"}}}
        with mock.patch.object(lab.data.urllib.request, "urlopen", self._urlopen([error_doc, CHART], seen)):
            bars = lab.data._fetch("^SOX", datetime.date(1994, 1, 1), sleep=sleeps.append)
        self.assertEqual(len(bars), 1)
        self.assertEqual(sleeps, [2])


if __name__ == "__main__":
    unittest.main()
