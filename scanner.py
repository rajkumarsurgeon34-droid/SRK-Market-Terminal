#!/usr/bin/env python3
"""
SRK Market Terminal - scanner engine
Dr. M. Rajkumar · ShazVerse Technologies

Reads the symbol lists in symbols.json, downloads daily / weekly / monthly
candles from Yahoo Finance (via yfinance) and writes one file, data/scan.json,
that the SRK Market Terminal app reads.

Daily engine   : EMA 20/50/200, RSI 14 (Wilder), MACD 12-26-9, ATR 14,
                 Supertrend 10x3, volume vs 20-day average, 52-week range,
                 a 0-8 trend score and setup tags.
Trend engine   : EMA 10 on weekly and monthly candles, fresh crossovers,
                 and the "weekly cross inside a monthly uptrend" setup.

Usage:
    python scanner.py            # live scan (needs internet access to Yahoo)
    python scanner.py --demo     # synthetic data, for testing the app offline

Signals are mechanical indicator readings for study - not investment advice.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
SYMBOLS_FILE = os.path.join(ROOT, "symbols.json")
OUT_FILE = os.path.join(ROOT, "data", "scan.json")
IST = timezone(timedelta(hours=5, minutes=30))
SPARK_LEN = 90  # daily closes kept for the chart in the app


# ------------------------------------------------------------------ indicators
def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rma(x: np.ndarray, n: int) -> np.ndarray:
    """Wilder's moving average seeded with a simple average (same as TradingView ta.rma)."""
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    out[n - 1] = np.mean(x[:n])
    for i in range(n, len(x)):
        out[i] = (out[i - 1] * (n - 1) + x[i]) / n
    return out


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Wilder's RSI."""
    d = close.diff().to_numpy()[1:]
    up, dn = rma(np.clip(d, 0, None), n), rma(np.clip(-d, 0, None), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(dn == 0, 100.0, 100 - 100 / (1 + up / dn))
    out = np.where(np.isnan(up), np.nan, out)
    return pd.Series(np.r_[np.nan, out], index=close.index)


def macd(close: pd.Series, fast=12, slow=26, sig=9):
    line = close.ewm(span=fast, adjust=False).mean() - close.ewm(span=slow, adjust=False).mean()
    signal = line.ewm(span=sig, adjust=False).mean()
    return line, signal, line - signal


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def supertrend(df: pd.DataFrame, n: int = 10, mult: float = 3.0):
    """Returns (line, direction) where direction is +1 (up) / -1 (down)."""
    a = atr(df, n)
    hl2 = (df["High"] + df["Low"]) / 2
    ub, lb = (hl2 + mult * a).to_numpy(), (hl2 - mult * a).to_numpy()
    c = df["Close"].to_numpy()
    fu, fl = ub.copy(), lb.copy()
    d = np.ones(len(c))
    line = np.full(len(c), np.nan)
    for i in range(1, len(c)):
        if np.isnan(ub[i]):
            continue
        fu[i] = ub[i] if (np.isnan(fu[i - 1]) or ub[i] < fu[i - 1] or c[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = lb[i] if (np.isnan(fl[i - 1]) or lb[i] > fl[i - 1] or c[i - 1] < fl[i - 1]) else fl[i - 1]
        if d[i - 1] == 1:
            d[i] = -1 if c[i] < fl[i] else 1
        else:
            d[i] = 1 if c[i] > fu[i] else -1
        line[i] = fl[i] if d[i] == 1 else fu[i]
    return pd.Series(line, index=df.index), pd.Series(d, index=df.index)


def r(x, nd=2):
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(x) or math.isinf(x)) else round(x, nd)


def nd_for(price: float) -> int:
    return 4 if price and abs(price) < 10 else 2


# ------------------------------------------------------------- daily analysis
def analyse_daily(df: pd.DataFrame) -> dict | None:
    df = df.dropna(subset=["Close"]).copy()
    if len(df) < 60:
        return None
    c = df["Close"]
    e20, e50, e200 = ema(c, 20), ema(c, 50), ema(c, 200)
    rs = rsi(c)
    ml, ms, mh = macd(c)
    a = atr(df)
    st_line, st_dir = supertrend(df)
    vol = df["Volume"].fillna(0) if "Volume" in df else pd.Series(0, index=df.index)
    vavg = vol.rolling(20).mean()

    last, prev = c.iloc[-1], c.iloc[-2]
    nd = nd_for(last)
    yr = df.iloc[-252:]
    hi52, lo52 = float(yr["High"].max()), float(yr["Low"].min())

    score = 0
    checks = {
        "above_ema20": bool(last > e20.iloc[-1]),
        "ema20_gt_ema50": bool(e20.iloc[-1] > e50.iloc[-1]),
        "above_ema200": bool(not math.isnan(e200.iloc[-1]) and last > e200.iloc[-1]),
        "macd_hist_pos": bool(mh.iloc[-1] > 0),
        "macd_hist_rising": bool(mh.iloc[-1] > mh.iloc[-2]),
        "rsi_healthy": bool(50 <= rs.iloc[-1] <= 70),
        "supertrend_up": bool(st_dir.iloc[-1] == 1),
        "near_52w_high": bool(last >= 0.95 * hi52),
    }
    score = sum(checks.values())
    if rs.iloc[-1] > 78:
        score -= 1  # stretched
    score = max(0, min(8, score))
    signal = "BULLISH" if score >= 6 else "BEARISH" if score <= 2 else "NEUTRAL"

    tags = []
    if ml.iloc[-1] > ms.iloc[-1] and ml.iloc[-2] <= ms.iloc[-2]:
        tags.append("macd_bull_cross")
    if ml.iloc[-1] < ms.iloc[-1] and ml.iloc[-2] >= ms.iloc[-2]:
        tags.append("macd_bear_cross")
    if last > e20.iloc[-1] and prev <= e20.iloc[-2]:
        tags.append("ema20_reclaim")
    if last < e20.iloc[-1] and prev >= e20.iloc[-2]:
        tags.append("ema20_break")
    if st_dir.iloc[-1] == 1 and st_dir.iloc[-2] == -1:
        tags.append("supertrend_flip_up")
    if st_dir.iloc[-1] == -1 and st_dir.iloc[-2] == 1:
        tags.append("supertrend_flip_down")
    prior_hi = float(df["High"].iloc[-253:-1].max()) if len(df) > 2 else hi52
    if last > prior_hi:
        tags.append("high_52w")
    if rs.iloc[-1] < 30:
        tags.append("oversold")
    if rs.iloc[-1] > 70:
        tags.append("overbought")
    vr = float(vol.iloc[-1] / vavg.iloc[-1]) if vavg.iloc[-1] and vavg.iloc[-1] > 0 else None
    if vr and vr >= 2:
        tags.append("volume_surge")
    if not math.isnan(e200.iloc[-1]) and not math.isnan(e50.iloc[-2]):
        if e50.iloc[-1] > e200.iloc[-1] and e50.iloc[-2] <= e200.iloc[-2]:
            tags.append("golden_cross")
        if e50.iloc[-1] < e200.iloc[-1] and e50.iloc[-2] >= e200.iloc[-2]:
            tags.append("death_cross")

    sp = df.iloc[-SPARK_LEN:]
    return {
        "date": str(df.index[-1].date()),
        "price": r(last, nd),
        "change": r(last - prev, nd),
        "change_pct": r((last / prev - 1) * 100, 2),
        "open": r(df["Open"].iloc[-1], nd),
        "high": r(df["High"].iloc[-1], nd),
        "low": r(df["Low"].iloc[-1], nd),
        "ema20": r(e20.iloc[-1], nd),
        "ema50": r(e50.iloc[-1], nd),
        "ema200": r(e200.iloc[-1], nd),
        "dist_ema20_pct": r((last / e20.iloc[-1] - 1) * 100, 2),
        "rsi14": r(rs.iloc[-1], 1),
        "macd": r(ml.iloc[-1], 4), "macd_signal": r(ms.iloc[-1], 4), "macd_hist": r(mh.iloc[-1], 4),
        "atr14": r(a.iloc[-1], nd),
        "atr_pct": r(a.iloc[-1] / last * 100, 2),
        "supertrend": r(st_line.iloc[-1], nd),
        "supertrend_dir": int(st_dir.iloc[-1]),
        "volume": int(vol.iloc[-1]) if vol.iloc[-1] else 0,
        "vol_ratio": r(vr, 2),
        "high_52w": r(hi52, nd), "low_52w": r(lo52, nd),
        "from_high_52w_pct": r((last / hi52 - 1) * 100, 2),
        "ret_1w_pct": r((last / c.iloc[-6] - 1) * 100, 2) if len(c) > 6 else None,
        "ret_1m_pct": r((last / c.iloc[-22] - 1) * 100, 2) if len(c) > 22 else None,
        "ret_3m_pct": r((last / c.iloc[-64] - 1) * 100, 2) if len(c) > 64 else None,
        "score": int(score),
        "checks": checks,
        "signal": signal,
        "tags": tags,
        "spark": [r(x, nd) for x in sp["Close"]],
        "spark_ema20": [r(x, nd) for x in e20.iloc[-SPARK_LEN:]],
    }


# ------------------------------------------------- weekly / monthly analysis
def ema10_state(df: pd.DataFrame) -> dict | None:
    df = df.dropna(subset=["Close"])
    if len(df) < 12:
        return None
    c = df["Close"]
    e = ema(c, 10)
    cur_above, prev_above = c.iloc[-1] > e.iloc[-1], c.iloc[-2] > e.iloc[-2]
    # bars since the last crossover
    above = (c > e).to_numpy()
    since = 0
    for i in range(len(above) - 1, 0, -1):
        if above[i] != above[i - 1]:
            break
        since += 1
    nd = nd_for(c.iloc[-1])
    return {
        "close": r(c.iloc[-1], nd),
        "ema10": r(e.iloc[-1], nd),
        "dist_pct": r((c.iloc[-1] / e.iloc[-1] - 1) * 100, 2),
        "above": bool(cur_above),
        "cross_up": bool(cur_above and not prev_above),
        "cross_down": bool(prev_above and not cur_above),
        "bars_since_cross": since,
        "bar_date": str(df.index[-1].date()),
    }


def analyse_htf(wk: pd.DataFrame, mo: pd.DataFrame) -> dict | None:
    w, m = ema10_state(wk), ema10_state(mo)
    if not w or not m:
        return None
    if w["cross_up"] and m["above"]:
        setup = "PRIME_LONG"       # fresh weekly cross up inside a monthly uptrend
    elif w["cross_down"] and not m["above"]:
        setup = "PRIME_SHORT"
    elif w["above"] and m["above"]:
        setup = "UPTREND"
    elif not w["above"] and not m["above"]:
        setup = "DOWNTREND"
    else:
        setup = "MIXED"
    return {"weekly": w, "monthly": m, "setup": setup}


# --------------------------------------------------------------- data fetch
def load_symbols():
    with open(SYMBOLS_FILE, encoding="utf-8") as f:
        return json.load(f)


def fetch_live(tickers: list[str]):
    import yfinance as yf

    def dl(period, interval):
        out = {}
        for i in range(0, len(tickers), 40):
            chunk = tickers[i:i + 40]
            for attempt in range(3):
                try:
                    raw = yf.download(chunk, period=period, interval=interval, group_by="ticker",
                                      auto_adjust=True, threads=True, progress=False)
                    break
                except Exception as e:  # network hiccup - retry
                    print(f"  retry {attempt + 1} ({interval}): {e}", file=sys.stderr)
                    time.sleep(3)
            else:
                continue
            for t in chunk:
                try:
                    df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
                    df = df.dropna(how="all")
                    if not df.empty:
                        out[t] = df
                except KeyError:
                    pass
        return out

    print("Downloading daily candles ...")
    d = dl("2y", "1d")
    print("Downloading weekly candles ...")
    w = dl("5y", "1wk")
    print("Downloading monthly candles ...")
    m = dl("10y", "1mo")
    return d, w, m


def fake_series(seed: int, n: int, freq: str, start_price: float):
    rng = np.random.default_rng(seed)
    drift = rng.normal(0.0004, 0.0008)
    vol = rng.uniform(0.008, 0.025) * (2.2 if freq == "W" else 4.5 if freq == "ME" else 1)
    rets = rng.normal(drift, vol, n)
    close = start_price * np.exp(np.cumsum(rets))
    end = pd.Timestamp("2026-12-16")
    idx = pd.bdate_range(end=end, periods=n) if freq == "B" else pd.date_range(end=end, periods=n, freq=freq)
    hi = close * (1 + np.abs(rng.normal(0, vol / 2, n)))
    lo = close * (1 - np.abs(rng.normal(0, vol / 2, n)))
    op = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, vol / 4, n))
    v = rng.lognormal(14, 0.5, n)
    v[-1] *= rng.choice([1, 1, 1, 2.6])
    return pd.DataFrame({"Open": op, "High": np.maximum.reduce([hi, op, close]),
                         "Low": np.minimum.reduce([lo, op, close]), "Close": close, "Volume": v}, index=idx)


def fetch_demo(tickers: list[str]):
    d, w, m = {}, {}, {}
    for i, t in enumerate(tickers):
        p = float(np.random.default_rng(i + 999).uniform(80, 4000))
        d[t] = fake_series(i, 500, "B", p)
        w[t] = fake_series(i + 5000, 260, "W", p)
        m[t] = fake_series(i + 9000, 120, "ME", p)
    return d, w, m


# --------------------------------------------------------------------- main
def run(demo: bool):
    cfg = load_symbols()
    groups = cfg["groups"]
    tickers = sorted({it[0] for g in groups.values() for it in g["items"]})
    print(f"SRK Market Terminal scanner - {len(tickers)} symbols ({'DEMO' if demo else 'live'})")
    t0 = time.time()
    d, w, m = fetch_demo(tickers) if demo else fetch_live(tickers)

    out_groups, failed, counts = {}, [], {"BULLISH": 0, "NEUTRAL": 0, "BEARISH": 0}
    for key, g in groups.items():
        rows = []
        for yf_sym, disp, name in g["items"]:
            try:
                daily = analyse_daily(d[yf_sym]) if yf_sym in d else None
            except Exception as e:
                print(f"  daily fail {yf_sym}: {e}", file=sys.stderr)
                daily = None
            try:
                htf = analyse_htf(w[yf_sym], m[yf_sym]) if (yf_sym in w and yf_sym in m) else None
            except Exception as e:
                print(f"  htf fail {yf_sym}: {e}", file=sys.stderr)
                htf = None
            if not daily and not htf:
                failed.append(yf_sym)
                continue
            if daily:
                counts[daily["signal"]] += 1
            rows.append({"symbol": disp, "yf": yf_sym, "name": name, "daily": daily, "htf": htf})
        out_groups[key] = {"label": g["label"], "items": rows}

    now = datetime.now(IST)
    payload = {
        "app": "SRK Market Terminal",
        "owner": "Dr. M. Rajkumar · ShazVerse Technologies",
        "demo": demo,
        "generated_at": now.isoformat(timespec="seconds"),
        "generated_at_ist": now.strftime("%d %b %Y, %I:%M %p IST"),
        "symbols_scanned": len(tickers),
        "symbols_failed": failed,
        "breadth": counts,
        "ticker_strip": cfg.get("ticker_strip", []),
        "groups": out_groups,
    }
    if not demo and len(failed) > 0.5 * len(tickers):
        sys.exit(f"{len(failed)} of {len(tickers)} symbols failed - keeping the previous data file.")
    os.makedirs(os.path.dirname(OUT_FILE), exist_ok=True)
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    print(f"Done in {time.time() - t0:.1f}s - {sum(len(g['items']) for g in out_groups.values())} ok, "
          f"{len(failed)} failed {failed if failed else ''}")
    print(f"Breadth: {counts}  ->  {OUT_FILE}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="use synthetic data (offline test)")
    run(ap.parse_args().demo)
