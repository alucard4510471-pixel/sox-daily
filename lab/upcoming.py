"""Upcoming-event calendar: which events need a playbook edition today.

The playbook task runs once a day at 18:00 JST. The 第2版 comes from the last of those runs that is
safely before the event: the event's own day when it is at 20:00 JST or later (two hours of margin
for a late run), otherwise the day before (朝, 未定, or a time before 20:00). The 第1版 comes three
calendar days before the 第2版. Only importance 高 gets editions.
"""
import csv
import datetime
import os
import re

_CLOCK = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")
_MORNING, _UNDECIDED = "朝", "未定"
_SAME_DAY_FROM = 20 * 60          # minutes: an event at 20:00 JST or later still gets that day's 18:00 run
_IMPORTANCE = ("高", "中")


def _clock_minutes(time_jst):
    """Minutes after midnight for 'HH:MM' (00:00-23:59); None for 朝 / 未定; ValueError otherwise."""
    if time_jst in (_MORNING, _UNDECIDED):
        return None
    m = _CLOCK.fullmatch(time_jst) if isinstance(time_jst, str) else None
    if not m:
        raise ValueError("time_jst %r must be HH:MM (00:00-23:59), %s or %s" % (time_jst, _MORNING, _UNDECIDED))
    return int(m.group(1)) * 60 + int(m.group(2))


def _sort_minutes(time_jst):
    """Order within a day: clock times as they are, 朝 as 08:00, 未定 after every known time."""
    minutes = _clock_minutes(time_jst)
    if minutes is not None:
        return minutes
    return 8 * 60 if time_jst == _MORNING else 24 * 60


def _second_edition_day(row):
    day = datetime.date.fromisoformat(row["date"])
    minutes = _clock_minutes(row["time_jst"])
    return day if minutes is not None and minutes >= _SAME_DAY_FROM else day - datetime.timedelta(days=1)


def load_upcoming(path):
    """Rows of the calendar CSV sorted by date, then by time of day. ValueError names a bad row."""
    rows = []
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for r in reader:
            where = "%s line %d (%s %s %s)" % (os.path.basename(path), reader.line_num,
                                               r.get("date"), r.get("kind"), r.get("detail"))
            try:
                _clock_minutes(r["time_jst"])
            except ValueError as e:
                raise ValueError("%s: %s" % (where, e)) from None
            if r["importance"] not in _IMPORTANCE:
                raise ValueError("%s: importance %r must be %s" % (where, r["importance"], " or ".join(_IMPORTANCE)))
            rows.append(r)
    return sorted(rows, key=lambda r: (r["date"], _sort_minutes(r["time_jst"])))


def due(rows, today_jst):
    """[(row, '第1版' | '第2版')] for the 高 rows whose edition falls on today_jst (calendar days)."""
    out = []
    for r in rows:
        if r["importance"] != "高":
            continue
        second = _second_edition_day(r)
        if today_jst == second - datetime.timedelta(days=3):
            out.append((r, "第1版"))
        elif today_jst == second:
            out.append((r, "第2版"))
    return out
