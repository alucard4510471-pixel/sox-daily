"""Historical dates of market events: FOMC rate decisions and company earnings releases."""
import csv
import datetime
import io
import json
import os
import urllib.request

from .data import ROOT

_UA = "precedent-lab/1.0 (personal research)"
_FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
_CIK_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cik.csv")              # standing's tickers
_CIK_LOCAL_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cik_local.csv")  # git-ignored: others
_SEC_SUBMISSIONS = "https://data.sec.gov/submissions/"
_MEETINGS_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fomc_meetings.csv")
_DFEDTARU_START = datetime.date(2008, 12, 16)


# ---- cache helpers ----

def _events_path(root, name):
    return os.path.join(root, "events", name)


def _write_rows(path, header, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _read_rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        return [(datetime.date.fromisoformat(r[0]), r[1]) for r in list(csv.reader(f))[1:]]


def _cached_or_fetched(path, source, refresh, fetch, write, read):
    """refresh: fetch and save, falling back to the cache if the fetch fails; else read the cache."""
    if refresh:
        try:
            result = fetch()
        except Exception as e:
            if not os.path.exists(path):
                raise RuntimeError("could not fetch %s and no cache at %s: %s" % (source, path, e))
            return read(path)
        write(path, result)
        return result
    if not os.path.exists(path):
        raise RuntimeError("no cache at %s (source %s); run with refresh=True" % (path, source))
    return read(path)


# ---- FOMC target rate (FRED) ----

def parse_fred(text):
    """FRED graph CSV (header 'observation_date' or 'DATE') -> [(date, level)], '.' rows skipped."""
    rows = list(csv.reader(io.StringIO(text)))[1:]
    return [(datetime.date.fromisoformat(r[0]), float(r[1])) for r in rows if len(r) > 1 and r[1] not in ("", ".")]


def combine_target(old, new):
    """DFEDTAR levels up to 2008-12-15, then DFEDTARU levels from 2008-12-16."""
    return ([x for x in old if x[0] < _DFEDTARU_START] + [x for x in new if x[0] >= _DFEDTARU_START])


def changes(levels):
    """Level series -> [(date, delta)] on each date whose level differs from the previous one."""
    return [(d, round(v - pv, 10)) for (_, pv), (d, v) in zip(levels, levels[1:]) if v != pv]


def _get_text(url, user_agent=None):
    # FRED stalls the connection for agents like "Mozilla/5.0" or ours, so FRED gets urllib's default
    req = urllib.request.Request(url, headers={"User-Agent": user_agent} if user_agent else {})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def target_levels():
    """Daily FOMC target level (upper limit since 2008-12-16) from FRED."""
    return combine_target(parse_fred(_get_text(_FRED_URL + "DFEDTAR")),
                          parse_fred(_get_text(_FRED_URL + "DFEDTARU")))


def fomc_changes(root=ROOT, refresh=True):
    """Target-rate changes as [(effective_date, delta in percentage points)].

    Dates are FRED *effective* dates: since about 2015 a change takes effect the day after the
    announcement (the 2022-03-16 hike appears on 2022-03-17). Cached in events/fomc_changes.csv.
    """
    path = _events_path(root, "fomc_changes.csv")
    return _cached_or_fetched(
        path, "FRED DFEDTAR/DFEDTARU (fred.stlouisfed.org)", refresh,
        lambda: changes(target_levels()),
        lambda p, rows: _write_rows(p, ["date", "delta"], [(d.isoformat(), v) for d, v in rows]),
        lambda p: [(d, float(v)) for d, v in _read_rows(p)])


# ---- FOMC meetings ----

def classify_meetings(dates, target):
    """Label each announcement date hike/cut/hold from the daily target level series.

    hike/cut: the level two calendar days after the announcement is above/below the level on the
    last day before it (covers next-day effectiveness and Sunday announcements). 'pending' when
    the 'after' date is beyond the end of the series.
    """
    levels = dict(target)
    first, last = min(levels), max(levels)

    def level_at(day, step):
        while first <= day <= last:
            if day in levels:
                return levels[day]
            day += datetime.timedelta(days=step)
        return None

    out = []
    for d in dates:
        after_day = d + datetime.timedelta(days=2)
        if after_day > last:
            out.append((d, "pending"))
            continue
        before, after = level_at(d - datetime.timedelta(days=1), -1), level_at(after_day, -1)
        out.append((d, "hold" if before is None or after is None or before == after
                    else "hike" if after > before else "cut"))
    return out


def fomc_meetings(root=ROOT):
    """Announcement dates and decisions from the committed lab/fomc_meetings.csv (root is unused)."""
    with open(_MEETINGS_CSV, encoding="utf-8", newline="") as f:
        return [(datetime.date.fromisoformat(r["date"]), r["decision"]) for r in csv.DictReader(f)]


# ---- earnings (SEC 8-K item 2.02) ----

def _us_eastern_offset_hours(utc):
    """-4 during US daylight time, else -5 (rules in force 2007+, and 1987-2006)."""
    def nth_sunday(year, month, n):
        d = datetime.date(year, month, 1)
        d += datetime.timedelta(days=(6 - d.weekday()) % 7 + 7 * (n - 1))
        return d

    y = utc.year
    if y >= 2007:
        start, end = nth_sunday(y, 3, 2), nth_sunday(y, 11, 1)
    else:
        start = nth_sunday(y, 4, 1)
        last = datetime.date(y, 10, 31)
        end = last - datetime.timedelta(days=(last.weekday() + 1) % 7)
    begin = datetime.datetime.combine(start, datetime.time(7))   # 02:00 EST
    finish = datetime.datetime.combine(end, datetime.time(6))    # 02:00 EDT
    return -4 if begin <= utc < finish else -5


def _timing(stamp):
    """acceptanceDateTime (UTC despite the form) -> (Eastern date, AMC/BMO/DURING)."""
    utc = datetime.datetime.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S")
    et = utc + datetime.timedelta(hours=_us_eastern_offset_hours(utc))
    clock = et.time()
    kind = "AMC" if clock >= datetime.time(16) else "BMO" if clock < datetime.time(9, 30) else "DURING"
    return et.date(), kind


def parse_sec(js):
    """8-K filings with item 2.02 -> [(date, timing)] sorted.

    js is a submissions document (uses filings.recent) or one older-filings page (column lists).
    SEC's acceptanceDateTime ends in "Z" and is UTC (MU's 2.02 filings show 20:0x in summer and
    21:0x in winter = 16:0x Eastern), so it is converted to Eastern before classifying.
    """
    cols = js["filings"]["recent"] if "filings" in js else js
    out = set()
    for i, form in enumerate(cols["form"]):
        if form != "8-K" or "2.02" not in cols["items"][i].split(","):
            continue
        stamp = cols.get("acceptanceDateTime", [""] * (i + 1))[i]
        if stamp:
            out.add(_timing(stamp))
        else:
            out.add((datetime.date.fromisoformat(cols["filingDate"][i]), "DURING"))
    return sorted(out)


def _get_json(url):
    return json.loads(_get_text(url, _UA))


def _cik(ticker):
    """CIK from the committed map lab/cik.csv (only the tickers standing.py uses), then the
    git-ignored lab/cik_local.csv (any other ticker) when it exists; no network."""
    paths = [_CIK_CSV] + ([_CIK_LOCAL_CSV] if os.path.exists(_CIK_LOCAL_CSV) else [])
    for path in paths:
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                if row["ticker"] == ticker.upper():
                    return int(row["cik"])
    raise ValueError("ticker %s not in lab/cik.csv or lab/cik_local.csv; add a row (ticker,cik,name) to "
                     "lab/cik_local.csv (lab/cik.csv holds only standing.py's tickers), verified against "
                     "the tickers list of https://data.sec.gov/submissions/CIK##########.json" % ticker)


def _fetch_earnings(ticker):
    js = _get_json("%sCIK%010d.json" % (_SEC_SUBMISSIONS, _cik(ticker)))
    found = set(parse_sec(js))
    for f in js["filings"].get("files", []):
        found |= set(parse_sec(_get_json(_SEC_SUBMISSIONS + f["name"])))
    return sorted(found)


def earnings_dates(ticker, root=ROOT, refresh=True):
    """Earnings release dates [(date, 'AMC'|'BMO'|'DURING')] from SEC 8-K item 2.02 filings.

    Only the current registrant's filings are read; predecessor registrants are out of scope
    (e.g. AVGO before 2018, MRVL before 2021).
    """
    path = _events_path(root, "earnings_%s.csv" % ticker.upper())
    return _cached_or_fetched(
        path, "SEC EDGAR submissions for %s (sec.gov)" % ticker, refresh,
        lambda: _fetch_earnings(ticker),
        lambda p, rows: _write_rows(p, ["date", "timing"], [(d.isoformat(), t) for d, t in rows]),
        _read_rows)


# ---- reaction day ----

def reaction_index(bars, d, timing):
    """Index of the first bar that reacts to news on d: after d for AMC, else on/after d. None if none."""
    for i, b in enumerate(bars):
        if b.date > d or (b.date == d and timing != "AMC"):
            return i
    return None
