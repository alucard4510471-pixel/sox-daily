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


def ma_info(dates, c, lows, price=None, live=False):
    """平均線（20・50・200日）の位置。c は確定した終値の列。live=True の時は price を今夜の値として、今夜の終値の判定をする"""
    n = len(c); cur = price if price else c[-1]
    mean = lambda xs: sum(xs) / len(xs)
    R = {"asof": str(dates[-1]), "price": round(cur, 3), "live": live}
    for w in (20, 50, 200):
        m = mean(c[-w:]); th = mean(c[-(w - 1):])
        R["ma%d" % w] = round(m, 3); R["gap%d" % w] = round(cur / m - 1, 4); R["next%d" % w] = round(th, 3)
        R["above%d" % w] = c[-1] > m                     # 直近の終値が線の上か
        if live:
            R["close_above%d" % w] = cur > th           # 今の値で引けたら線の上か
        else:
            pm = mean(c[-w - 1:-1])
            R["cross%d" % w] = "up" if (c[-1] > m and c[-2] <= pm) else ("down" if (c[-1] < m and c[-2] >= pm) else "")
    R["slope50"] = round((mean(c[-50:]) / mean(c[-55:-5])) ** 0.2 - 1, 5)
    cc = c + [cur] * 60
    f = lambda k, w: mean(cc[n + k - w:n + k])
    R["flat10_ma50"], R["flat20_ma50"] = round(f(10, 50), 3), round(f(20, 50), 3)
    R["days_to_above50_flat"] = next((k for k in range(1, 61) if cur > f(k, 50)), None)
    s0 = mean(c[-50:]) > mean(c[-200:]); R["golden"] = s0
    R["days_to_cross_flat"] = next((k for k in range(1, 61) if (f(k, 50) > f(k, 200)) != s0), None)
    R["last_cross"] = None
    for k in range(n - 1, max(201, n - 400), -1):
        if (mean(c[k - 49:k + 1]) > mean(c[k - 199:k + 1])) != (mean(c[k - 50:k]) > mean(c[k - 200:k])):
            R["last_cross"] = str(dates[k]); break
    if not live:
        pg = mean(c[-51:-1]) > mean(c[-201:-1]); R["cross_today"] = "golden" if (s0 and not pg) else ("dead" if (pg and not s0) else "")
    j = min(range(n - 60, n), key=lambda i: lows[i]); R["low60"], R["low60_date"] = round(lows[j], 3), str(dates[j])
    return R


def ma_text(name, R):
    p = R["price"]; L = []
    if R["live"]:
        st = lambda w: "上" if R["close_above%d" % w] else "下"
        L.append("平均線（%s 今 %.2f・今の値で引けた場合）：20日線の%s（基準 %.2f・%+.1f%%）／50日線の%s（基準 %.2f・あと%+.1f%%）／200日線の%s（基準 %.2f・あと%+.1f%%）" % (
            name, p, st(20), R["next20"], (p / R["next20"] - 1) * 100, st(50), R["next50"], (R["next50"] / p - 1) * 100, st(200), R["next200"], (R["next200"] / p - 1) * 100))
    else:
        L.append("平均線（%s 終値 %.2f）：20日線 %.2f（%+.1f%%）・50日線 %.2f（%+.1f%%）・200日線 %.2f（%+.1f%%）" % (
            name, p, R["ma20"], R["gap20"] * 100, R["ma50"], R["gap50"] * 100, R["ma200"], R["gap200"] * 100))
        L.append("  次の終値で上に出る値：20日線 %.2f（%+.1f%%）・50日線 %.2f（%+.1f%%）・200日線 %.2f（%+.1f%%）" % (
            R["next20"], (R["next20"] / p - 1) * 100, R["next50"], (R["next50"] / p - 1) * 100, R["next200"], (R["next200"] / p - 1) * 100))
    stage = "20日線（第1関門）%s・50日線（本確認）%s・200日線 %s" % tuple("済" if R["above%d" % w] else "未" for w in (20, 50, 200))
    if R["days_to_cross_flat"]:
        cr = "横ばいでも%d日で%s" % (R["days_to_cross_flat"], "デッドクロス" if R["golden"] else "ゴールデンクロス")
    else:
        cr = "50日線は200日線の%s（60日以内の交差なし）" % ("上" if R["golden"] else "下")
    L.append("  段階（直近の終値）：%s／50日線は1日%+.2f%%（横ばいなら10日後 %.2f・20日後 %.2f）／%s／60日安値 %.2f（%s）" % (
        stage, R["slope50"] * 100, R["flat10_ma50"], R["flat20_ma50"], cr, R["low60"], R["low60_date"][5:]))
    return L


def ma_alerts(name, R):
    A, N = [], []
    if R["live"]:
        for w, lab in ((50, "50日線を回復（本確認）"), (200, "200日線を回復")):
            if R["close_above%d" % w] and not R["above%d" % w]:
                A.append("%sは今の値で引ければ%s" % (name, lab))
        if R["above20"] and not R["close_above20"]:
            N.append("%sは今の値で引けると20日線割れ（基準 %.2f）" % (name, R["next20"]))
        for w in (50, 200):
            g = R["next%d" % w] / R["price"] - 1
            if not R["above%d" % w] and 0 < g <= 0.02:
                N.append("%sの%d日線まで%+.1f%%" % (name, w, g * 100))
    else:
        for w, up, dn in ((50, "50日線を終値で回復した（本確認）", "50日線を終値で割った"), (200, "200日線を終値で回復した", "200日線を終値で割った"), (20, "20日線を終値で回復した", "20日線を終値で割った（第1関門を失った）")):
            if R["cross%d" % w] == "up":
                (N if w == 20 else A).append("%sが%s" % (name, up))
            elif R["cross%d" % w] == "down":
                A.append("%sが%s" % (name, dn))
        if R["cross_today"]:
            N.append("%sの50日線が200日線を%s（%s）" % (name, "上に抜けた" if R["cross_today"] == "golden" else "下に抜けた", "ゴールデンクロス" if R["cross_today"] == "golden" else "デッドクロス"))
        for w in (50, 200):
            g = R["next%d" % w] / R["price"] - 1
            if not R["above%d" % w] and 0 < g <= 0.03:
                N.append("%sの%d日線まで%+.1f%%（次の終値 %.2f 超で回復）" % (name, w, g * 100, R["next%d" % w]))
    return A, N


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
    # 平均線（SOXX・SOX）：前日までの終値で線を引き、今夜の値で引けた場合を判定する
    J["extra_lines"], J["extra_alerts"], J["extra_near"], J["ma"] = [], [], [], {}
    for sym, name, price in (("SOXX", "SOXX", J["q"].get("SOXX", {}).get("last")), ("^SOX", "SOX", est.get("sox", {}).get("value"))):
        if not price:
            continue
        try:
            r = daily(sym, "2y", today)
            R = ma_info([x[0] for x in r], [x[1] for x in r], [x[2] for x in r], price, True)
            J["ma"][name] = R; a, b = ma_alerts(name, R)
            J["extra_lines"] += ma_text(name, R) if name == "SOXX" else ma_text(name, R)[:1]
            J["extra_alerts"] += a if name == "SOXX" else []; J["extra_near"] += b if name == "SOXX" else []
        except Exception as e:
            J["errors"].append("ma_%s:%s" % (name, type(e).__name__))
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
    L += J["extra_lines"]
    if J["errors"]:
        L.append("取れなかったもの：" + "、".join(J["errors"]))
    open(os.path.join(HERE, "night_%s.txt" % slot), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


main()
