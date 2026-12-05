"""定番の検証を毎朝作り直す。lab_out/standing.json と standing.md を書く。"""
import datetime
import json
import os
import sys

from lab import events, ind, lev, report, study
from lab.data import Bar, load

START = "1994-01-01"
HORIZ = (1, 2, 6, 22)              # 前日終値から：当日・翌日・5日目・21日目
HNAME = ("d0", "d1", "d5", "d21")
TICKERS = ("MU", "NVDA", "AVGO")
INDEX = {"SOX": "^SOX", "NDX": "^NDX"}
ETF = {"SOXL": "SOX", "TQQQ": "NDX"}
SYMS = ("SOX", "NDX", "SOXL", "TQQQ")


def _clean(bars):
    """分割・分配で動かないよう調整後終値に合わせ、欠けた足を除く。"""
    out = []
    for b in bars:
        if not (b.close and b.high and b.low):
            continue
        k = b.adjclose / b.close
        out.append(Bar(b.date, (b.open or b.close) * k, b.high * k, b.low * k, b.adjclose, b.adjclose, b.volume))
    return out


def _synth_bars(base):
    return [Bar(d, v, v, v, v, v, 0) for d, v in lev.synthetic(base)]


def _sign(x):
    return 0 if x is None else (1 if x > 0 else (-1 if x < 0 else 0))


# ---- イベント ----

def _event_row(bars, d, timing):
    r = events.reaction_index(bars, d, timing)
    if r is None or r < 1:
        return None
    row = study.outcomes(bars, [r - 1], horizons=HORIZ)[0]
    return [row["fwd%d" % h] for h in HORIZ]


def _measure(dates, real, synth):
    """銘柄ごとに、上場後の日は本物・前の日は作り値で測る。(summary 群, 作り値の件数)。"""
    cols = [[] for _ in HORIZ]
    n_synth = 0
    first = real[0].date if real else None
    for d, timing in dates:
        use_real = synth is None or (first is not None and d >= first)
        vals = _event_row(real if use_real else synth, d, timing)
        if vals is None:
            continue
        n_synth += 0 if use_real else 1
        for c, v in zip(cols, vals):
            c.append(v)
    return {n: study.summary(c) for n, c in zip(HNAME, cols)}, n_synth


def _baseline(real, synth=None):
    """普段：全営業日を「反応日の前日終値」とみなした d0/d1/d5/d21。イベントと同じ系列で測る。

    SOXL・TQQQ は _measure と同じ分け方：上場前の日から始まる窓は作り値、上場後の日からは本物。
    """
    if synth is None:
        stats = study.baseline(real, horizons=HORIZ)
    else:
        first = real[0].date if real else None
        pre = [i for i, b in enumerate(synth) if first is None or b.date < first]
        rows = study.outcomes(synth, pre, horizons=HORIZ) + study.outcomes(real, range(len(real)), horizons=HORIZ)
        stats = {h: study.summary([r["fwd%d" % h] for r in rows]) for h in HORIZ}
    return {n: stats[h] for n, h in zip(HNAME, HORIZ)}


def _event_block(dates, bars, extra=None):
    out, synth_n = {}, {}
    for sym in SYMS:
        if sym in INDEX:
            out[sym], synth_n[sym] = _measure(dates, bars[sym], None)
        else:
            out[sym], synth_n[sym] = _measure(dates, bars[sym], bars[sym + "_synth"])
    if extra:
        out[extra[0]], synth_n[extra[0]] = _measure(dates, extra[1], None)
    return out, synth_n


# ---- 今の相場の形 ----

def _med_sign(rows, key, base):
    s = study.summary([r[key] for r in rows])
    return _sign(None if s["median"] is None or base["median"] is None else s["median"] - base["median"])


def _checks_text(checks):
    """checks: [(名前, signs か None)]。総合の判定、確認の内訳、いくつの確認が当てはまったか。"""
    used = [s for _, s in checks if s is not None]
    allv = study.verdict([x for s in used for x in s])
    parts = ["%s%s" % (n, "該当なし" if s is None else ("同じ向き" if study.verdict(s) == "崩れない" else "向きが違う"))
             for n, s in checks]
    return "%s（%s）（%dつのうち%d）" % (allv, "／".join(parts), len(checks), len(used))


def _band_state(sym, bars, name, series, today_val, base, band=0.03):
    n = len(bars)

    def pick(b):
        return study.select(n, lambda i: series[i] is not None and abs(series[i] - today_val) <= b,
                            start=0, gap=20)

    def rows_for(b):
        return study.outcomes(bars, pick(b), horizons=(21, 63))

    rows = rows_for(band)
    shift = [_med_sign(rows_for(b), "fwd21", base[21]) for b in (band, band - 0.01, band + 0.01)]
    bef, aft = study.split(rows)
    era = [_med_sign(bef, "fwd21", base[21]), _med_sign(aft, "fwd21", base[21])]
    exc = [_med_sign(study.exclude(rows), "fwd21", base[21])]
    return rows, [("ずらし", shift), ("時代", era), ("除外", exc)]


def _find_episodes(bars, drop=0.30, bounce=0.15, win=15):
    """Task 6 の条件に合う局面を全部 [(a, lo, lost)]：深い安値から戻して20日線の上で引けた日 a、安値の日 lo、
    最初の押しで20日線を割ったか。126日の窓がまだ閉じていない直近の局面も含む。"""
    C = [b.close for b in bars]
    H = [b.high for b in bars]
    L = [b.low for b in bars]
    S20 = ind.sma(C, 20)
    N = len(bars)

    def lo_of(i):
        return min(range(i - 9, i + 1), key=lambda k: L[k])

    def sig(i):
        lo = lo_of(i)
        return (lo >= 252 and L[lo] == min(L[lo - 59:lo + 1])
                and L[lo] <= (1 - drop) * max(H[lo - 251:lo + 1])
                and C[i] >= (1 + bounce) * L[lo])

    eps = []
    for i in study.select(N - 1, sig, start=260, gap=39):
        lo = lo_of(i)
        a = next((k for k in range(i, min(N - 1, i + win)) if C[k] > S20[k]), None)
        if a is None:
            continue
        pk = max(range(a, min(N, a + 6)), key=lambda k: C[k])
        lost = next((k for k in range(pk + 1, min(N, pk + 11)) if C[k] < S20[k]), None) is not None
        eps.append((a, lo, lost))
    return eps


def _episode_rows(bars, eps):
    """126日の窓が全部データの中にある局面だけ測る（Ruling 28）。行に lost（20日線割れ）と broke（126日以内の安値割れ）。"""
    L = [b.low for b in bars]
    eps = [e for e in eps if e[0] + 126 <= len(bars) - 1]
    rows = study.outcomes(bars, [e[0] for e in eps], horizons=(21, 63))
    for r, (a, lo, lost) in zip(rows, eps):
        r["lost"] = lost
        r["broke"] = any(L[k] < L[lo] for k in range(a + 1, a + 127))
    return rows


def _episodes(bars, drop=0.30, bounce=0.15, win=15):
    return _episode_rows(bars, _find_episodes(bars, drop, bounce, win))


def _lost_stats(rows):
    out = {}
    for flag in (True, False):
        g = [r for r in rows if r["lost"] == flag]
        b = [r["broke"] for r in g if r["broke"] is not None]
        out[flag] = {"n": len(g), "broke": sum(b), "nb": len(b), "ratio": sum(b) / len(b) if b else None}
    t, f = out[True]["ratio"], out[False]["ratio"]
    out["diff"] = None if t is None or f is None else t - f
    return out


def _groups(rows):
    """20日線を割った組（lost）と割らなかった組（held）：回数・126日以内の安値割れの回数・63日後の中央値・数の表示。"""
    out = {}
    for key, flag in (("lost", True), ("held", False)):
        g = [r for r in rows if r["lost"] == flag]
        out[key] = {"n": len(g), "broke": sum(1 for r in g if r["broke"]),
                    "median63": study.summary([r["fwd63"] for r in g])["median"], "label": study.label_n(len(g))}
    return out


def _test20_state(sym, bars, base):
    found = _find_episodes(bars)
    rows = _episode_rows(bars, found)
    shifts = [dict(), dict(drop=0.25), dict(drop=0.35), dict(bounce=0.12), dict(bounce=0.18),
              dict(win=10), dict(win=20)]
    shift = [_sign(_lost_stats(_episodes(bars, **kw))["diff"]) for kw in shifts]
    bef, aft = study.split(rows)
    era = [_sign(_lost_stats(bef)["diff"]), _sign(_lost_stats(aft)["diff"])]
    exc = [_sign(_lost_stats(study.exclude(rows))["diff"])]
    live = any(a + 126 > len(bars) - 1 for a, _, _ in found)     # 126日の窓がまだ閉じていない局面がある
    return rows, len(found), live, _groups(rows), [("ずらし", shift), ("時代", era), ("除外", exc)]


DEAD_SHIFTS = ((40, 200), (60, 200), (50, 150), (50, 250))   # ずらし：移動平均の日数を変える（Ruling 39）


def _dead_rows(bars, fast=50, slow=200):
    """fast日線が slow日線を下に抜けてから20営業日以内の場面（連続は20営業日空けて1回）と、今がその中か。"""
    C = [b.close for b in bars]
    dead = ind.cross(ind.sma(C, fast), ind.sma(C, slow))
    recent = [0]
    for x in dead:
        recent.append(recent[-1] + (x == "dead"))   # recent[i+1] = 0..i の死十字の数

    def cond(i):
        return recent[i + 1] - recent[max(0, i - 19)] > 0

    idx = study.select(len(bars), cond, start=0, gap=20)
    return study.outcomes(bars, idx, horizons=(21, 63)), cond(len(bars) - 1)


def _dead_state(bars, base):
    """ずらしは 50/200 と DEAD_SHIFTS の全部が、普段に対して同じ向き（Ruling 29）なら同じ向き。"""
    rows, now = _dead_rows(bars)
    shift = [_med_sign(rows, "fwd21", base[21])] + [
        _med_sign(_dead_rows(bars, fast, slow)[0], "fwd21", base[21]) for fast, slow in DEAD_SHIFTS]
    bef, aft = study.split(rows)
    era = [_med_sign(bef, "fwd21", base[21]), _med_sign(aft, "fwd21", base[21])]
    exc = [_med_sign(study.exclude(rows), "fwd21", base[21])]
    return rows, now, [("ずらし", shift), ("時代", era), ("除外", exc)]


def _entry(name, cond_text, rows, base, checks, n_episodes=None):
    """n・label は21日後が測れた場面の数、n63・label63 は63日後。n_episodes は条件に合った場面の全部。"""
    s21 = study.summary([r["fwd21"] for r in rows])
    s63 = study.summary([r["fwd63"] for r in rows])
    return {"name": name, "condition": cond_text, "n": s21["n"],
            "fwd21": s21, "fwd63": s63,
            "base21": base[21], "base63": base[63],
            "robust": _checks_text(checks), "label": study.label_n(s21["n"]),
            "n63": s63["n"], "label63": study.label_n(s63["n"]),
            "n_episodes": len(rows) if n_episodes is None else n_episodes}


def _states(label, bars, today):
    base = study.baseline(bars, horizons=(21, 63))
    C = [b.close for b in bars]
    H = [b.high for b in bars]
    entries = []
    for w in (50, 200):
        ma = ind.sma(C, w)
        dist = [None if m is None else c / m - 1 for c, m in zip(C, ma)]
        now = dist[-1]
        if now is None:
            continue
        rows, checks = _band_state(label, bars, w, dist, now, base)
        name = "%s_%d日線からの離れ" % (label, w)
        entries.append(_entry(name, "%d日線からの離れが今（%+.1f%%）の±3ポイント以内。連続は20営業日空けて1回" % (w, now * 100),
                              rows, base, checks))
    dd = ind.drawdown(C, H, 252)
    rows, checks = _band_state(label, bars, "dd", dd, dd[-1], base)
    entries.append(_entry("%s_252日高値からの下げ" % label,
                          "252日高値からの下げが今（%+.1f%%）の±3ポイント以内。連続は20営業日空けて1回" % (dd[-1] * 100),
                          rows, base, checks))
    rows, n_found, live, groups, checks = _test20_state(label, bars, base)
    entries.append(_entry("%s_20日線の最初の試し" % label,
                          "252日高値-30%%以上の60日安値から+15%%戻し、15日以内に20日線の上で引けた局面（今：%s。126日の窓の途中の局面があれば該当）。"
                          "126日の窓が最後の足までに収まる局面だけ数える。山から10日以内の20日線割れで分ける。合図から40日空け"
                          % ("該当" if live else "非該当"), rows, base, checks, n_episodes=n_found))
    entries[-1]["groups"] = groups
    rows, now_flag, checks = _dead_state(bars, base)
    entries.append(_entry("%s_デッドクロス直後" % label,
                          "50日線が200日線を下に抜けてから20営業日以内（今：%s）。連続は20営業日空けて1回"
                          % ("該当" if now_flag else "非該当"), rows, base, checks))
    return entries


# ---- 組み立て ----

def _why(source, e, data_root):
    """取得できなかった理由（手元のデータの置き場所は書かない）。"""
    msg = str(e)
    for path in (os.path.abspath(data_root), data_root):     # 絶対パスを先に。空の文字列は置き換えない
        if path:
            msg = msg.replace(path, "<data>")
    return "取得できず（%s: %s: %s）" % (source, type(e).__name__, msg[:300])


def _load_all(data_root, refresh):
    """(足, 取得できなかった決算の銘柄 {銘柄: 理由})。

    START より前の足は捨てる（PC の保存は1990年からの銘柄もある。Actions の新しい保存と同じ数字にする）。
    決算の銘柄は取れなくても止めない。^SOX・^NDX・SOXL・TQQQ が取れなければ止まる。
    """
    cut = datetime.date.fromisoformat(START)
    raw, unavailable = {}, {}
    for sym in list(INDEX.values()) + list(ETF) + list(TICKERS):
        try:
            bars = load(sym, start=START, refresh=refresh, root=data_root)
        except Exception as e:
            if sym not in TICKERS:
                raise
            unavailable[sym] = _why("Yahoo", e, data_root)
            continue
        bars = _clean([b for b in bars if b.date >= cut])
        if sym in TICKERS and not bars:
            unavailable[sym] = "取得できず（Yahoo: 足が無い）"
            continue
        raw[sym] = bars
    return raw, unavailable


def _last_day(bars):
    return bars[-1].date.isoformat() if bars else None


def run_all(data_root, out_dir, today, *, refresh=True):
    raw, unavailable = _load_all(data_root, refresh)
    bars = {}
    for k, s in INDEX.items():
        bars[k] = raw[s]
    for etf, k in ETF.items():
        bars[etf] = raw[etf]
        bars[etf + "_synth"] = _synth_bars(raw[INDEX[k]])
    kinds = dict(events.fomc_meetings(data_root))
    ev, synth_counts = {}, {}
    for kind in ("hike", "hold", "cut"):
        dates = [(d, "DURING") for d, k in kinds.items() if k == kind]
        ev["FOMC_" + kind], synth_counts["FOMC_" + kind] = _event_block(dates, bars)
    last_earnings = {t: None for t in TICKERS}
    for t in TICKERS:
        if t in unavailable:
            continue
        try:
            dates = events.earnings_dates(t, root=data_root, refresh=refresh)
        except Exception as e:          # SEC に届かず、保存も無い：この銘柄だけ取得できず
            unavailable[t] = _why("SEC", e, data_root)
            continue
        last_earnings[t] = dates[-1][0].isoformat() if dates else None
        ev["earnings_" + t], synth_counts["earnings_" + t] = _event_block(dates, bars, (t, raw[t]))
    unavailable = {t: unavailable[t] for t in TICKERS if t in unavailable}
    have = [t for t in TICKERS if t not in unavailable]
    data_through = {sym: _last_day(bars[sym]) for sym in SYMS}
    data_through.update({t: _last_day(raw.get(t, [])) for t in TICKERS})
    baseline = {sym: _baseline(bars[sym], bars.get(sym + "_synth")) for sym in SYMS}
    baseline.update({t: _baseline(raw[t]) for t in have})
    state = []
    for label in ("SOX", "NDX"):
        state += _states(label, bars[label], today)
    result = {"asof": today.isoformat(),
              "generated_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "data_through": data_through, "last_earnings": last_earnings, "unavailable": unavailable,
              "events": ev, "synthetic": synth_counts, "baseline": baseline, "state": state}
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "standing.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    with open(os.path.join(out_dir, "standing.md"), "w", encoding="utf-8", newline="") as f:
        f.write(_markdown(result))
    return result


# ---- Markdown ----

def _pct(x):
    return "—" if x is None else "%+.1f%%" % (x * 100)


def _cell(s):
    if s["n"] == 0:
        return "—（n=0）"
    t = "%s／上げ%.0f%%／n=%d" % (_pct(s["median"]), s["pct_up"] * 100, s["n"])
    return t + ("（%s）" % s["label"] if s["label"] else "")


def _paren(label):
    return "（%s）" % label if label else ""


def _counts(s):
    return "21日 n=%d%s／63日 n=%d%s（場面 %d）" % (s["n"], _paren(s["label"]), s["n63"], _paren(s["label63"]),
                                               s["n_episodes"])


def _group_line(s):
    g, h = s["groups"]["lost"], s["groups"]["held"]
    return ("- %s：20日線を割った %d回%s：126日以内に安値割れ %d回・63日後の中央値 %s。割らなかった %d回%s：安値割れ %d回・63日後の中央値 %s。"
            "この行の「崩れないか」は、安値割れの割合の差（割った組−割らなかった組）の向きを見ている。"
            % (s["name"], g["n"], _paren(g["label"]), g["broke"], _pct(g["median63"]),
               h["n"], _paren(h["label"]), h["broke"], _pct(h["median63"])))


def _dates_text(days):
    return "／".join("%s %s" % (k, "—" if v is None else v) for k, v in days.items())


def _markdown(res):
    """standing.json と同じ中身（res）だけから書く。"""
    L = ["# 定番の検証（毎朝自動）", "",
         "基準日 %s。作成 %s（UTC）。" % (res["asof"], res["generated_utc"]),
         "データの最後の日：%s。" % _dates_text(res["data_through"]),
         "最後の決算発表（SEC 8-K 2.02）：%s。" % _dates_text(res["last_earnings"]), "",
         "イベントの成績は、反応日の前日終値からの累計（d0=当日、d1=翌日まで、d5=5営業日目、d21=21営業日目）。"
         "表は中央値／上げた割合／回数。10回未満は「数が少ない」、5回未満は「参考にとどめる」。"
         "「普段」は同じ銘柄の全営業日を起点にした同じ日数の成績（イベントと同じ系列）。", ""]
    for kind, block in res["events"].items():
        L += ["## %s" % kind, ""]
        rows = []
        for sym, hs in block.items():
            sn = res["synthetic"][kind].get(sym, 0)
            rows.append([sym + ("（うち作り値 %d回）" % sn if sn else "")] + [_cell(hs[h]) for h in HNAME])
            rows.append([sym + " 普段"] + [_cell(res["baseline"][sym][h]) for h in HNAME])
        L.append(report.table(["銘柄", "d0", "d1", "d5", "d21"], rows))
    for t, why in res["unavailable"].items():
        L += ["## earnings_%s" % t, "", "%s。この表だけ出していない（ほかの表は出している）。" % why, ""]
    L += ["## earnings_TSM", "", "日付表が無いので未掲載（TSMCは8-K 2.02でなく6-Kを出し、lab/cik.csv にも無い。日付は推測しない）。", "",
          "## 注記", "",
          "- 作り値：SOXL・TQQQが上場する前の日は、^SOX・^NDXから3倍の作り値で測った。作り値の回数は各表の銘柄欄に書いた。",
          "- FOMCは発表日。会合表の「pending」（未実施）の会合は含めない。", "",
          "## 今の相場の形", "",
          "回数は、21日後・63日後の成績が測れた場面の数。「場面」は条件に合った場面の全部（直近の、まだ測れないものを含む）。", ""]
    rows = [[s["name"], s["condition"], _counts(s),
             _pct(s["fwd21"]["median"]), _pct(s["base21"]["median"]), _pct(s["fwd63"]["median"]),
             _pct(s["base63"]["median"]), s["robust"]] for s in res["state"]]
    L.append(report.table(["名前", "条件", "回数", "21日後 中央値", "普段", "63日後 中央値", "普段", "崩れないか"], rows))
    L += [_group_line(s) for s in res["state"] if "groups" in s]
    L.append("")
    return "\n".join(L)


def main():
    jst = datetime.timezone(datetime.timedelta(hours=9))
    today = datetime.datetime.now(jst).date()
    run_all(os.environ.get("LAB_DATA", ".lab_data"), "lab_out", today)


if __name__ == "__main__":
    main()
