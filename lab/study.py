"""場面の拾い出し・その後の成績・普段との比較・崩れないかの確認。"""
import statistics

HORIZONS = (1, 5, 21, 63, 126)


def select(n, cond, start=0, gap=20):
    """cond が真の日を拾う。前に取った日から gap 営業日を超えたら次を取る。"""
    taken = []
    for i in range(start, n):
        if cond(i) and (not taken or i - taken[-1] > gap):
            taken.append(i)
    return taken


def outcomes(bars, idx, horizons=HORIZONS, level=None, within=126):
    """各場面のその後。データの外にはみ出す先は None。"""
    n = len(bars)
    rows = []
    for i in idx:
        c = bars[i].close
        row = {"date": bars[i].date, "close": c}
        for h in horizons:
            if i + h < n:
                window = bars[i + 1:i + h + 1]
                row[f"fwd{h}"] = bars[i + h].close / c - 1
                row[f"maxdd{h}"] = min(b.low for b in window) / c - 1
                row[f"maxup{h}"] = max(b.high for b in window) / c - 1
            else:
                row[f"fwd{h}"] = row[f"maxdd{h}"] = row[f"maxup{h}"] = None
        if level is not None:
            lv = level(i)
            row["broke"], row["days_to_break"] = False, None
            for k in range(i + 1, min(i + within, n - 1) + 1):
                if bars[k].low < lv:
                    row["broke"], row["days_to_break"] = True, k - i
                    break
            else:
                if i + within > n - 1:  # データの終わりで打ち切り：不明
                    row["broke"] = None
        rows.append(row)
    return rows


def label_n(n):
    if n >= 10:
        return ""
    return "数が少ない" if n >= 5 else "参考にとどめる"


def summary(values):
    v = [x for x in values if x is not None]
    n = len(v)
    if n == 0:
        return {"n": 0, "median": None, "mean": None, "pct_up": None,
                "p25": None, "p75": None, "label": label_n(0)}
    if n == 1:
        p25 = p75 = v[0]
    else:
        q = statistics.quantiles(v, n=4, method="inclusive")
        p25, p75 = q[0], q[2]
    return {"n": n, "median": statistics.median(v), "mean": statistics.mean(v),
            "pct_up": sum(1 for x in v if x > 0) / n, "p25": p25, "p75": p75,
            "label": label_n(n)}


def baseline(bars, horizons=HORIZONS, start=0):
    """全営業日を場面とみなした普段の成績。"""
    rows = outcomes(bars, range(start, len(bars)), horizons)
    return {h: summary([r[f"fwd{h}"] for r in rows]) for h in horizons}


def split(rows, cut="2010-01-01"):
    before = [r for r in rows if r["date"].isoformat() < cut]
    after = [r for r in rows if r["date"].isoformat() >= cut]
    return before, after


def exclude(rows, periods=(("2000-01-01", "2002-12-31"), ("2008-01-01", "2008-12-31"))):
    return [r for r in rows
            if not any(a <= r["date"].isoformat() <= b for a, b in periods)]


def verdict(signs):
    if signs and (all(s > 0 for s in signs) or all(s < 0 for s in signs)):
        return "崩れない"
    return "崩れる"
