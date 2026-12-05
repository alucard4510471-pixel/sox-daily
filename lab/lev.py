"""Synthetic leveraged-ETF series and a check against the real fund."""
import math
from collections import namedtuple

from lab.data import align

_Point = namedtuple("_Point", "date close")


def synthetic(bars, lev=3.0, expense=0.009, rate=0.03):
    """Start at 100; each day lev*r - (expense + (lev-1)*rate)/252."""
    if not bars:
        return []
    cost = (expense + (lev - 1) * rate) / 252
    level = 100.0
    out = [(bars[0].date, level)]
    for prev, cur in zip(bars, bars[1:]):
        level *= 1 + lev * (cur.close / prev.close - 1) - cost
        out.append((cur.date, level))
    return out


def _cagr(first, last, days):
    return (last / first) ** (365.25 / days) - 1


def tracking(synth, actual):
    """Daily-change correlation and annualised gap (synthetic minus actual) on common dates."""
    a, b = align([_Point(d, v) for d, v in synth], actual)
    sx = [x.close for x in a]
    ax = [x.adjclose for x in b]
    sr = [sx[i] / sx[i - 1] - 1 for i in range(1, len(sx))]
    ar = [ax[i] / ax[i - 1] - 1 for i in range(1, len(ax))]
    days = (a[-1].date - a[0].date).days if len(a) > 1 else 0
    if len(sr) < 2 or days == 0:
        return {"corr": None, "drift": None, "n": len(sr)}
    return {"corr": _corr(sr, ar),
            "drift": _cagr(sx[0], sx[-1], days) - _cagr(ax[0], ax[-1], days),
            "n": len(sr)}


def _corr(x, y):
    mx, my = sum(x) / len(x), sum(y) / len(y)
    sxy = sum((p - mx) * (q - my) for p, q in zip(x, y))
    return sxy / math.sqrt(sum((p - mx) ** 2 for p in x) * sum((q - my) ** 2 for q in y))
