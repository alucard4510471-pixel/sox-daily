"""Daily price bars from Yahoo, cached as CSV under ROOT/data."""
import csv
import datetime
import json
import os
import time
import urllib.parse
import urllib.request
from collections import namedtuple

# the 前例ラボ folder next to the repository (data/, events/, studies/, 台帳.csv)
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, "前例ラボ"))

Bar = namedtuple("Bar", "date open high low close adjclose volume")

_FIELDS = ["date", "open", "high", "low", "close", "adjclose", "volume"]
_EPOCH = datetime.datetime(1970, 1, 1)


def safe(symbol):
    return symbol.replace("^", "_").replace("=", "_")


def parse_yahoo(js):
    res = js["chart"]["result"][0]
    offset = res.get("meta", {}).get("gmtoffset") or 0
    q = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose")
    bars = []
    for i, ts in enumerate(res.get("timestamp") or []):
        close = q["close"][i]
        if close is None:
            continue
        day = (_EPOCH + datetime.timedelta(seconds=ts + offset)).date()
        a = adj[i] if adj and adj[i] is not None else close
        bars.append(Bar(day, q["open"][i], q["high"][i], q["low"][i], close, a, q["volume"][i]))
    return sorted(bars, key=lambda b: b.date)


def merge(old, new):
    by_date = {b.date: b for b in old}
    by_date.update({b.date: b for b in new})
    return [by_date[d] for d in sorted(by_date)]


def align(a, b):
    common = {r.date for r in a} & {r.date for r in b}
    return [r for r in a if r.date in common], [r for r in b if r.date in common]


def _num(s):
    return None if s == "" else float(s)


def _read_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return [Bar(datetime.date.fromisoformat(r["date"]), _num(r["open"]), _num(r["high"]),
                    _num(r["low"]), float(r["close"]), float(r["adjclose"]),
                    None if r["volume"] == "" else int(float(r["volume"])))
                for r in csv.DictReader(f)]


def _write_csv(path, bars):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(_FIELDS)
        for b in bars:
            w.writerow(["" if v is None else v for v in (b.date.isoformat(),) + tuple(b[1:])])


_HOSTS = ("query1", "query2")
_ROUNDS = 4


def _get_chart(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _fetch(symbol, start_date, sleep=None):
    """Daily bars since start_date (period1/period2, interval=1d).

    Up to 4 rounds of query1 then query2, sleeping 2*(round+1) s after each failed attempt (a Yahoo
    error document counts as a failure); the last error is raised when every attempt fails.
    sleep defaults to time.sleep; tests pass their own.
    """
    sleep = sleep or time.sleep
    p1 = int((datetime.datetime.combine(start_date, datetime.time()) - _EPOCH).total_seconds())
    p2 = int(time.time()) + 86400
    path = ("/v8/finance/chart/%s?period1=%d&period2=%d&interval=1d"
            % (urllib.parse.quote(symbol), p1, p2))
    err = None
    for rnd in range(_ROUNDS):
        for host in _HOSTS:
            try:
                return parse_yahoo(_get_chart("https://%s.finance.yahoo.com%s" % (host, path)))
            except Exception as e:
                err = e
                if (rnd, host) != (_ROUNDS - 1, _HOSTS[-1]):
                    sleep(2 * (rnd + 1))
    raise err


def _rescaled(old, fresh, tol=1e-6):
    """True if Yahoo re-based adjclose since the cache was written (dividend/distribution)."""
    cached = {b.date: b for b in old}
    for b in fresh:
        o = cached.get(b.date)
        if o:
            r_old, r_new = o.adjclose / o.close, b.adjclose / b.close
            if abs(r_old - r_new) > tol * abs(r_old):
                return True
    return False


def load(symbol, start="1990-01-01", refresh=True, root=ROOT):
    """Cached daily bars of symbol (root/data/<symbol>.csv), refreshed from Yahoo when refresh is True.

    start only matters when the history is fetched from scratch: the first fetch (no cache yet) and
    the full refetch after Yahoo re-bases adjclose. A cache that begins earlier is returned whole,
    so a caller that needs a cut-off date filters the bars itself.
    """
    path = os.path.join(root, "data", safe(symbol) + ".csv")
    bars = _read_csv(path) if os.path.exists(path) else []
    if refresh:
        since = (bars[-1].date - datetime.timedelta(days=10)) if bars else datetime.date.fromisoformat(start)
        fresh = _fetch(symbol, since)
        if _rescaled(bars, fresh):
            bars = _fetch(symbol, datetime.date.fromisoformat(start))
        else:
            bars = merge(bars, fresh)
        _write_csv(path, bars)
    return bars
