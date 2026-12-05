"""Technical indicators on plain lists. Warm-up positions are None."""
import statistics


def sma(xs, w):
    return [None if i < w - 1 else sum(xs[i - w + 1:i + 1]) / w for i in range(len(xs))]


def rsi(xs, n=14):
    """Wilder RSI; first value at index n. Same numbers as b-price-sync's wilder_rsi."""
    out = [None] * len(xs)
    if len(xs) < n + 1:
        return out
    gains = [max(xs[i] - xs[i - 1], 0) for i in range(1, len(xs))]
    losses = [max(xs[i - 1] - xs[i], 0) for i in range(1, len(xs))]
    ag = sum(gains[:n]) / n
    al = sum(losses[:n]) / n
    for i in range(n, len(xs)):
        if i > n:
            ag = (ag * (n - 1) + gains[i - 1]) / n
            al = (al * (n - 1) + losses[i - 1]) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def rolling_max(xs, w):
    return [None if i < w - 1 else max(xs[i - w + 1:i + 1]) for i in range(len(xs))]


def rolling_min(xs, w):
    return [None if i < w - 1 else min(xs[i - w + 1:i + 1]) for i in range(len(xs))]


def drawdown(closes, highs, w=252):
    """Close / highest high of the past w bars (as many as exist) - 1."""
    return [c / max(highs[max(0, i - w + 1):i + 1]) - 1 for i, c in enumerate(closes)]


def cross(fast, slow):
    out = [""]
    for i in range(1, len(fast)):
        p = (fast[i - 1], slow[i - 1])
        c = (fast[i], slow[i])
        if None in p or None in c:
            out.append("")
        elif p[0] <= p[1] and c[0] > c[1]:
            out.append("golden")
        elif p[0] >= p[1] and c[0] < c[1]:
            out.append("dead")
        else:
            out.append("")
    return out[:len(fast)]


def vol(closes, w=60):
    """Sample standard deviation of the last w daily returns."""
    rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]
    return [None] + [None if i < w else statistics.stdev(rets[i - w:i]) for i in range(1, len(rets) + 1)]
