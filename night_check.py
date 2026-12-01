# 夜の市況（米国の寄り前と寄り後）の値段、青信号、生命線だけを計算して night_pre.* / night_open.* に書く。
# GitHub Actions が平日に早めに起動し、米東部 8:38 と 10:14 まで待って取得する。個人の保有・注文はここに置かない。
# 使い方：python3 night_check.py pre [wait]  ／ python3 night_check.py open [wait]
import datetime as dt, json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SLOT = {"pre": (8, 38), "open": (10, 14)}      # 取得する米東部時刻
LATE = {"pre": (9, 25), "open": (12, 0)}       # これより遅れたら取らない
SYMS = ["SOXL", "SOXS", "SOXX", "TQQQ", "QQQ", "SPY", "MU", "NVDA", "VRT", "SPCX", "HYG", "BIZD",
        "^SOX", "^NDX", "^VIX", "^TNX", "NQ=F", "ES=F", "BZ=F", "JPY=X"]


def et_off(u):
    y = u.year
    a = dt.date(y, 3, 8); a += dt.timedelta(days=(6 - a.weekday()) % 7)      # 3月第2日曜
    b = dt.date(y, 11, 1); b += dt.timedelta(days=(6 - b.weekday()) % 7)     # 11月第1日曜
    s = dt.datetime(a.year, a.month, a.day, 7); e = dt.datetime(b.year, b.month, b.day, 6)
    return -4 if s <= u < e else -5


def et_now():
    u = dt.datetime.utcnow()
    return u + dt.timedelta(hours=et_off(u))


def chart(sym, rng, iv, pre=False):
    s = sym.replace("^", "%5E").replace("=", "%3D"); err = None
    for n in range(4):
        for host in ("query1", "query2"):
            try:
                u = "https://%s.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=%s%s" % (host, s, rng, iv, "&includePrePost=true" if pre else "")
                return json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=30))["chart"]["result"][0]
            except Exception as e:
                err = e; time.sleep(2 * (n + 1))
    raise err


def daily(sym, rng, today):
    r = chart(sym, rng, "1d"); q = r["indicators"]["quote"][0]; out = []
    for i, t in enumerate(r.get("timestamp", [])):
        u = dt.datetime.utcfromtimestamp(t); d = (u + dt.timedelta(hours=et_off(u))).date()
        if q["close"][i] is not None and d < today:
            out.append((d, q["close"][i], q["low"][i], q["volume"][i] or 0))
    return out


def live(sym, today):
    r = chart(sym, "2d", "5m", True); q = r["indicators"]["quote"][0]; bars = []
    for i, t in enumerate(r.get("timestamp", [])):
        if q["close"][i] is None:
            continue
        u = dt.datetime.utcfromtimestamp(t); e = u + dt.timedelta(hours=et_off(u))
        if e.date() == today:
            bars.append((e, q["close"][i], q["low"][i] or q["close"][i], q["high"][i] or q["close"][i]))
    return bars


def signals(J, today):
    sp, qq, sx = daily("^GSPC", "2y", today), daily("QQQ", "2y", today), daily("^SOX", "2y", today)
    qd = {r[0]: r for r in qq}; D = [r[0] for r in sp if r[0] in qd]; S = {r[0]: r for r in sp}
    c = [(S[d][1], S[d][3], qd[d][1], qd[d][3]) for d in D]; n = len(c)
    hq = max(range(max(0, n - 252), n), key=lambda i: c[i][2]); iq = min(range(hq, n), key=lambda i: c[i][2])
    hs = max(range(max(0, n - 252), n), key=lambda i: c[i][0]); is_ = min(range(hs, n), key=lambda i: c[i][0])
    dd = c[iq][2] / c[hq][2] - 1; base = max(iq, is_); ftd = lit = None
    for i in range(base + 4, n):
        a, b = c[i][0] / c[i - 1][0] - 1, c[i][2] / c[i - 1][2] - 1
        if ftd is None and a >= .0125 and b >= .0125 and c[i][1] > c[i - 1][1] and c[i][3] > c[i - 1][3]:
            ftd = i
        if ftd is not None and lit is None:
            ms, mq = sum(x[0] for x in c[i - 49:i + 1]) / 50, sum(x[2] for x in c[i - 49:i + 1]) / 50
            if c[i][0] > ms and c[i][2] > mq:
                lit = i
    ms, mq = sum(x[0] for x in c[-50:]) / 50, sum(x[2] for x in c[-50:]) / 50
    J["green"] = {"asof": str(D[-1]), "in_correction": dd <= -.10, "drawdown": round(dd, 4), "base_date": str(D[base]), "day_no_tonight": n - base,
                  "ftd_date": str(D[ftd]) if ftd is not None else None, "lit_date": str(D[lit]) if lit is not None else None,
                  "spx_vs50": round(c[-1][0] / ms - 1, 4), "qqq_vs50": round(c[-1][2] / mq - 1, 4)}
    wk = {}
    for r in sx:
        wk[r[0].isocalendar()[:2]] = r[1]
    w = list(wk.values()); m, p = sum(w[-30:]) / 30, sum(w[-31:-1]) / 30
    J["life"] = {"asof": str(sx[-1][0]), "sox_vs_30w": round(w[-1] / m - 1, 4), "slope": round(m / p - 1, 4), "alive": bool(w[-1] > m and m > p)}
    r60 = [sx[i][1] / sx[i - 1][1] - 1 for i in range(len(sx) - 60, len(sx))]; mu = sum(r60) / 60
    J["sox_sd60"] = round((sum((x - mu) ** 2 for x in r60) / 59) ** .5, 4)


def main():
    slot = sys.argv[1]; now = et_now()
    tgt = now.replace(hour=SLOT[slot][0], minute=SLOT[slot][1], second=0, microsecond=0)
    late = now.replace(hour=LATE[slot][0], minute=LATE[slot][1], second=0, microsecond=0)
    if "wait" in sys.argv[2:]:
        if now.weekday() >= 5 or now > late:
            print("skip", now); return
        try:
            if json.load(open(os.path.join(HERE, "night_%s.json" % slot), encoding="utf-8"))["et_date"] == str(now.date()):
                print("done already", now); return
        except Exception:
            pass
        while et_now() < tgt:
            time.sleep(min(60, max(1, (tgt - et_now()).total_seconds())))
    now = et_now(); today = now.date(); jst = dt.datetime.utcnow() + dt.timedelta(hours=9)
    J = {"slot": slot, "et_date": str(today), "generated_et": now.strftime("%Y-%m-%d %H:%M"), "generated_jst": jst.strftime("%Y-%m-%d %H:%M"), "q": {}, "errors": []}
    for s in SYMS:
        try:
            dd = daily(s, "10d", today); pc = dd[-1][1]; bars = live(s, today); pd = str(dd[-1][0])
            if "=" in s or s in ("HYG", "BIZD"):   # 先物・為替は限月の乗り換え、HYG・BIZDは分配金落ちがあるため、Yahooの調整済み前日値を使う
                pc = chart(s, "1d", "5m")["meta"].get("chartPreviousClose") or pc; pd = "yahoo"
            div = dd[-1][1] - pc if s in ("HYG", "BIZD") and dd[-1][1] - pc > 0.05 else 0
            row = {"prev": round(pc, 4), "prev_date": pd}
            if div:
                row["ex_div"] = round(div, 4)
            if bars:
                reg = [b for b in bars if b[0].hour * 60 + b[0].minute >= 570]
                row.update({"last": round(bars[-1][1], 4), "time_et": bars[-1][0].strftime("%H:%M"), "chg": round(bars[-1][1] / pc - 1, 5)})
                if reg and "=" not in s:
                    row.update({"low": round(min(b[2] for b in reg), 4), "high": round(max(b[3] for b in reg), 4)})
            J["q"][s] = row
        except Exception as e:
            J["errors"].append("%s:%s" % (s, type(e).__name__))
    J["market_today"] = bool(J["q"].get("SPY", {}).get("last"))      # 休場日は当日の足が無い
    est = {}
    for idx, etf, k in (("^SOX", "SOXX", "sox"), ("^NDX", "QQQ", "ndx")):
        a, b = J["q"].get(idx, {}), J["q"].get(etf, {})
        if slot == "open" and a.get("last"):
            est[k] = {"value": a["last"], "kind": "指数", "low": a.get("low"), "prev": a["prev"]}
        elif a.get("prev") and b.get("chg") is not None:
            est[k] = {"value": round(a["prev"] * (1 + b["chg"]), 1), "kind": "ETFからの推計", "prev": a["prev"]}
    J["est"] = est
    try:
        signals(J, today)
    except Exception as e:
        J["errors"].append("signals:%s" % type(e).__name__)
    json.dump(J, open(os.path.join(HERE, "night_%s.json" % slot), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    L = ["夜の市況（%s・米東部 %s／日本 %s）%s" % ({"pre": "寄り前", "open": "寄り後"}[slot], J["generated_et"], J["generated_jst"], "" if J["market_today"] else "　★今日の足が無い：休場の可能性")]
    for s in SYMS:
        r = J["q"].get(s)
        if r:
            L.append("%-6s %s" % (s, ("%.2f（%+.2f%%・%s ET%s）" % (r["last"], r["chg"] * 100, r["time_et"], "・分配金落ち約$%.2fを調整済み" % r["ex_div"] if r.get("ex_div") else "")) if r.get("last") else "前日終値 %.2f（今日の値なし）" % r["prev"]))
    for k, nm in (("sox", "SOX"), ("ndx", "ナスダック100")):
        if k in est:
            L.append("%s %.0f（%s）" % (nm, est[k]["value"], est[k]["kind"]))
    g, l = J.get("green"), J.get("life")
    if g:
        L.append("青信号：%s（底 %s から今夜で%d日目・FTD %s・50日線比 S&P %+.1f%% QQQ %+.1f%%）" % ("点灯 " + g["lit_date"] if g["lit_date"] else "未点灯", g["base_date"], g["day_no_tonight"], g["ftd_date"] or "まだ", g["spx_vs50"] * 100, g["qqq_vs50"] * 100))
    if l:
        L.append("生命線：%s（SOXは30週線の %+.1f%%・傾き %+.2f%%/週）" % ("生きている" if l["alive"] else "切れている", l["sox_vs_30w"] * 100, l["slope"] * 100))
    if J["errors"]:
        L.append("取れなかったもの：" + "、".join(J["errors"]))
    open(os.path.join(HERE, "night_%s.txt" % slot), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


main()
