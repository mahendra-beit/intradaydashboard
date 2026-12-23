#!/usr/bin/env python3
"""
NIFTY 100 Price-Action & Chart Pattern Scanner (1D / 1H Timeframe).

Detects objective candlestick & chart patterns across NIFTY 50 + NIFTY Next 50:
  Candlesticks: Bottom Hammer, Top Hammer (Shooting Star), Morning Star, Evening Star,
                Bullish Engulfing, Bearish Engulfing, Inside Bar Coil
  Chart Patterns: Double Bottom (DB Bottom), Double Top (DB Top),
                  Bull Flag & Pole, Bear Flag & Pole,
                  Near/Recent 60D Breakout (BO) & Breakdown (BD)

Outputs cleanly separated tiers (NO single mixed dump table):
  - Tier 1: High-Probability Top 10 UP & Top 10 DOWN (Score >= 6 or BO/BD confluence)
  - Tier 2: Other UP Possibilities & Other DOWN Possibilities (forming / lower score)

Saves: pattern_data.json
"""

from __future__ import annotations

import json
import math
import warnings
from datetime import datetime, time as dtime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf

import nifty100_breakout_scanner as n100

warnings.simplefilter("ignore")

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
OUT_JSON = BASE_DIR / "pattern_data.json"


def _extract_df(raw: pd.DataFrame, ticker: str, is_daily: bool) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame()
    if isinstance(raw.columns, pd.MultiIndex):
        if ticker in raw.columns.get_level_values(0):
            out = raw[ticker].copy()
        elif ticker in raw.columns.get_level_values(1):
            out = raw.xs(ticker, axis=1, level=1).copy()
        else:
            return pd.DataFrame()
    else:
        out = raw.copy()
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = [c[0] for c in out.columns]
    out = out.rename(columns={c: str(c).capitalize() for c in out.columns})
    req = ["Open", "High", "Low", "Close"]
    if not all(c in out.columns for c in req):
        return pd.DataFrame()
    if "Volume" not in out.columns:
        out["Volume"] = 0.0
    out = out[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=req)
    if out.empty:
        return pd.DataFrame()
    if is_daily:
        out.index = pd.to_datetime(out.index).tz_localize(None)
    else:
        if out.index.tz is None:
            out.index = out.index.tz_localize("UTC").tz_convert(IST)
        else:
            out.index = out.index.tz_convert(IST)
        times = out.index.time
        out = out.loc[[(t >= dtime(9, 15)) and (t <= dtime(15, 30)) for t in times]]
    return out.sort_index()


def _pivots(highs: np.ndarray, lows: np.ndarray, left: int = 3, right: int = 3) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    n = len(highs)
    ph: list[tuple[int, float]] = []
    pl: list[tuple[int, float]] = []
    for i in range(left, n - right):
        hw = highs[i - left : i + right + 1]
        lw = lows[i - left : i + right + 1]
        if highs[i] == np.max(hw) and np.sum(hw == highs[i]) == 1:
            ph.append((i, float(highs[i])))
        if lows[i] == np.min(lw) and np.sum(lw == lows[i]) == 1:
            pl.append((i, float(lows[i])))
    return ph, pl


def detect_candlesticks(df: pd.DataFrame, tf_label: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Detect textbook single- and multi-bar candlestick patterns on the last 2 closed bars."""
    bull: list[dict[str, Any]] = []
    bear: list[dict[str, Any]] = []
    if len(df) < 20:
        return bull, bear

    recent = df.tail(18)
    r_high = float(recent["High"].max())
    r_low = float(recent["Low"].min())
    r_span = max(1e-6, r_high - r_low)

    # Check latest bar (-1) and previous bar (-2) for fresh triggers
    for offset in (-1, -2):
        age = "Latest" if offset == -1 else "Prev bar"
        o1, h1, l1, c1 = [float(df[k].iloc[offset]) for k in ("Open", "High", "Low", "Close")]
        rng = h1 - l1
        if rng <= 0:
            continue
        body = abs(c1 - o1)
        upper_wick = h1 - max(o1, c1)
        lower_wick = min(o1, c1) - l1
        pos_in_rng = (c1 - r_low) / r_span  # 0=bottom, 1=top

        # Bottom Hammer (at/near range low)
        if lower_wick >= 2.0 * max(body, rng * 0.08) and upper_wick <= 0.65 * max(body, rng * 0.12) and pos_in_rng <= 0.48:
            bull.append({"name": "Bottom Hammer", "tf": tf_label, "pts": 2 if offset == -1 else 1, "note": f"{tf_label} lower-wick rejection near base ({age})"})

        # Top Hammer / Shooting Star (at/near range high)
        if upper_wick >= 2.0 * max(body, rng * 0.08) and lower_wick <= 0.65 * max(body, rng * 0.12) and pos_in_rng >= 0.52:
            bear.append({"name": "Top Hammer", "tf": tf_label, "pts": 2 if offset == -1 else 1, "note": f"{tf_label} upper-wick rejection near high ({age})"})

        # Engulfing (compare with preceding bar)
        if abs(offset) + 1 <= len(df):
            o0, h0, l0, c0 = [float(df[k].iloc[offset - 1]) for k in ("Open", "High", "Low", "Close")]
            if c0 < o0 and c1 > o1 and c1 >= o0 and o1 <= c0 and body > abs(c0 - o0) * 1.05:
                bull.append({"name": "Bull Engulfing", "tf": tf_label, "pts": 2 if offset == -1 else 1, "note": f"{tf_label} strong green candle engulfed prior red ({age})"})
            if c0 > o0 and c1 < o1 and c1 <= o0 and o1 >= c0 and body > abs(c0 - o0) * 1.05:
                bear.append({"name": "Bear Engulfing", "tf": tf_label, "pts": 2 if offset == -1 else 1, "note": f"{tf_label} strong red candle engulfed prior green ({age})"})

            # Inside bar coil on latest bar
            if offset == -1 and h1 < h0 and l1 > l0:
                if pos_in_rng >= 0.55:
                    bull.append({"name": "Inside Bar Coil", "tf": tf_label, "pts": 1, "note": f"{tf_label} tight inside-bar coil near upper range"})
                elif pos_in_rng <= 0.45:
                    bear.append({"name": "Inside Bar Coil", "tf": tf_label, "pts": 1, "note": f"{tf_label} tight inside-bar coil near lower range"})

    # 3-bar Morning Star / Evening Star (on latest 3 bars: -3, -2, -1)
    if len(df) >= 20:
        o3, h3, l3, c3 = [float(df[k].iloc[-3]) for k in ("Open", "High", "Low", "Close")]
        o2, h2, l2, c2 = [float(df[k].iloc[-2]) for k in ("Open", "High", "Low", "Close")]
        o1, h1, l1, c1 = [float(df[k].iloc[-1]) for k in ("Open", "High", "Low", "Close")]
        b3 = abs(c3 - o3)
        b2 = abs(c2 - o2)
        b1 = abs(c1 - o1)
        pos3 = (c3 - r_low) / r_span
        mid3 = (o3 + c3) * 0.5

        if c3 < o3 and b3 > 0 and b2 <= 0.45 * b3 and c1 > o1 and c1 >= mid3 and b1 >= 0.55 * b3 and pos3 <= 0.50:
            bull.append({"name": "Morning Star", "tf": tf_label, "pts": 3, "note": f"{tf_label} 3-bar bullish reversal closed above bar-1 midpoint"})
        if c3 > o3 and b3 > 0 and b2 <= 0.45 * b3 and c1 < o1 and c1 <= mid3 and b1 >= 0.55 * b3 and pos3 >= 0.50:
            bear.append({"name": "Evening Star", "tf": tf_label, "pts": 3, "note": f"{tf_label} 3-bar bearish reversal closed below bar-1 midpoint"})

    # Deduplicate by pattern name keeping highest pts
    def dedup(lst: list[dict[str, Any]]) -> list[dict[str, Any]]:
        best: dict[str, dict[str, Any]] = {}
        for p in lst:
            k = p["name"]
            if k not in best or p["pts"] > best[k]["pts"]:
                best[k] = p
        return list(best.values())

    return dedup(bull), dedup(bear)


def detect_chart_patterns(df: pd.DataFrame, tf_label: str, is_daily: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Detect Double Bottom, Double Top, Bull Flag-Pole, Bear Flag-Pole & Near BO/BD."""
    bull: list[dict[str, Any]] = []
    bear: list[dict[str, Any]] = []
    extra: dict[str, Any] = {}
    look = df.tail(90 if is_daily else 80).reset_index(drop=True)
    if len(look) < 35:
        return bull, bear, extra

    highs = look["High"].to_numpy(dtype=float)
    lows = look["Low"].to_numpy(dtype=float)
    closes = look["Close"].to_numpy(dtype=float)
    price = float(closes[-1])

    p_len = 3 if is_daily else 2
    ph, pl = _pivots(highs, lows, p_len, p_len)
    tol = 0.025 if is_daily else 0.012
    min_neck_pct = 0.04 if is_daily else 0.018
    min_gap = 6 if is_daily else 5

    # Double Bottom (DB Bottom)
    if len(pl) >= 2:
        (i1, l1), (i2, l2) = pl[-2], pl[-1]
        if (i2 - i1) >= min_gap and (len(look) - 1 - i2) <= (18 if is_daily else 16):
            diff_pct = abs(l2 - l1) / max(1e-6, min(l1, l2))
            neck = float(np.max(highs[i1 : i2 + 1]))
            base = min(l1, l2)
            neck_depth = (neck - base) / base if base > 0 else 0.0
            if diff_pct <= tol and neck_depth >= min_neck_pct and price >= base * 0.99:
                dist_neck = (price - neck) / neck * 100.0
                if dist_neck > 0 and dist_neck <= 5.5:
                    bull.append({"name": "DB Bottom BO", "tf": tf_label, "pts": 3, "note": f"{tf_label} Double Bottom neckline ₹{neck:,.1f} broken (+{dist_neck:.1f}%)"})
                    extra["db_bot_neck"] = neck
                elif -3.8 <= dist_neck <= 0:
                    bull.append({"name": "DB Bottom (Near BO)", "tf": tf_label, "pts": 3, "note": f"{tf_label} Double Bottom coiling {abs(dist_neck):.1f}% below neckline ₹{neck:,.1f}"})
                    extra["db_bot_neck"] = neck
                elif price <= base * 1.08:
                    bull.append({"name": "DB Bottom (Forming)", "tf": tf_label, "pts": 2, "note": f"{tf_label} Double Bottom bouncing off base ₹{base:,.1f} (neck ₹{neck:,.1f})"})
                    extra["db_bot_neck"] = neck

    # Double Top (DB Top)
    if len(ph) >= 2:
        (i1, h1), (i2, h2) = ph[-2], ph[-1]
        if (i2 - i1) >= min_gap and (len(look) - 1 - i2) <= (18 if is_daily else 16):
            diff_pct = abs(h2 - h1) / max(1e-6, max(h1, h2))
            neck = float(np.min(lows[i1 : i2 + 1]))
            top = max(h1, h2)
            neck_depth = (top - neck) / top if top > 0 else 0.0
            if diff_pct <= tol and neck_depth >= min_neck_pct and price <= top * 1.01:
                dist_neck = (price - neck) / neck * 100.0
                if dist_neck < 0 and dist_neck >= -5.5:
                    bear.append({"name": "DB Top BD", "tf": tf_label, "pts": 3, "note": f"{tf_label} Double Top neckline ₹{neck:,.1f} broken ({dist_neck:.1f}%)"})
                    extra["db_top_neck"] = neck
                elif 0 <= dist_neck <= 3.8:
                    bear.append({"name": "DB Top (Near BD)", "tf": tf_label, "pts": 3, "note": f"{tf_label} Double Top testing {dist_neck:.1f}% above neckline ₹{neck:,.1f}"})
                    extra["db_top_neck"] = neck
                elif price >= top * 0.92:
                    bear.append({"name": "DB Top (Forming)", "tf": tf_label, "pts": 2, "note": f"{tf_label} Double Top rejecting ₹{top:,.1f} (neck ₹{neck:,.1f})"})
                    extra["db_top_neck"] = neck

    # Bull Flag & Pole / Bear Flag & Pole
    pole_len = 10 if is_daily else 8
    flag_len = 7 if is_daily else 6
    min_pole = 0.075 if is_daily else 0.032
    if len(look) >= pole_len + flag_len + 2:
        pole_slice = look.iloc[-(pole_len + flag_len) : -flag_len]
        flag_slice = look.iloc[-flag_len:]
        p_low = float(pole_slice["Low"].min())
        p_high = float(pole_slice["High"].max())
        p_start = float(pole_slice["Close"].iloc[0])
        p_end = float(pole_slice["Close"].iloc[-1])
        f_high = float(flag_slice["High"].max())
        f_low = float(flag_slice["Low"].min())
        pole_up = (p_end - p_start) / max(1e-6, p_start)
        pole_dn = (p_start - p_end) / max(1e-6, p_start)
        flag_rng = (f_high - f_low) / max(1e-6, f_low)

        if pole_up >= min_pole and (p_end - f_low) <= 0.50 * (p_end - p_low) and flag_rng <= pole_up * 0.75:
            status = "BO" if price >= f_high * 0.995 else "Near BO"
            bull.append({"name": f"Flag-Pole Bull ({status})", "tf": tf_label, "pts": 3, "note": f"{tf_label} +{pole_up*100:.1f}% pole + tight flag (trig ₹{f_high:,.1f})"})
        if pole_dn >= min_pole and (f_high - p_end) <= 0.50 * (p_high - p_end) and flag_rng <= pole_dn * 0.75:
            status = "BD" if price <= f_low * 1.005 else "Near BD"
            bear.append({"name": f"Flag-Pole Bear ({status})", "tf": tf_label, "pts": 3, "note": f"{tf_label} -{pole_dn*100:.1f}% pole + tight flag (trig ₹{f_low:,.1f})"})

    # 60D/range Near BO or Fresh BO (Daily focus)
    if is_daily and len(df) >= 66:
        h60_prior = float(df["High"].iloc[-66:-6].max())
        l60_prior = float(df["Low"].iloc[-66:-6].min())
        h60 = float(df["High"].iloc[-60:-1].max())
        l60 = float(df["Low"].iloc[-60:-1].min())
        d60h = (price - h60) / h60 * 100.0
        d60l = (price - l60) / l60 * 100.0
        if price > h60_prior and float(df["Close"].iloc[-6]) <= h60_prior and (price - h60_prior) / h60_prior * 100.0 <= 6.5:
            bull.append({"name": "60D Breakout", "tf": "1D", "pts": 2, "note": f"1D fresh close above 60D high ₹{h60_prior:,.1f}"})
        elif -3.8 <= d60h <= 0.5:
            bull.append({"name": "Near 60D BO", "tf": "1D", "pts": 2, "note": f"1D {abs(d60h):.1f}% below 60D high ₹{h60:,.1f}"})

        if price < l60_prior and float(df["Close"].iloc[-6]) >= l60_prior and (l60_prior - price) / l60_prior * 100.0 <= 6.5:
            bear.append({"name": "60D Breakdown", "tf": "1D", "pts": 2, "note": f"1D fresh close below 60D low ₹{l60_prior:,.1f}"})
        elif -0.5 <= d60l <= 3.8:
            bear.append({"name": "Near 60D BD", "tf": "1D", "pts": 2, "note": f"1D {abs(d60l):.1f}% above 60D low ₹{l60:,.1f}"})

    return bull, bear, extra


def analyze_symbol_patterns(symbol: str, sector: str, df_d: pd.DataFrame, df_h: pd.DataFrame, nifty_ret20: float) -> dict[str, Any] | None:
    if df_d.empty or df_h.empty or len(df_d) < 60 or len(df_h) < 25:
        return None

    c_d = df_d["Close"]
    price = float(c_d.iloc[-1])
    prev_c = float(c_d.iloc[-2])
    chg1d = (price - prev_c) / prev_c * 100.0
    ret20 = (price - float(c_d.iloc[-21])) / float(c_d.iloc[-21]) * 100.0
    rs20 = ret20 - nifty_ret20
    ema20 = float(c_d.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(c_d.ewm(span=50, adjust=False).mean().iloc[-1])
    rsi = float(n100.compute_rsi(c_d, 14).iloc[-1])
    atr_d = float(n100.compute_atr(df_d, 14).iloc[-1])
    if atr_d <= 0 or math.isnan(price):
        return None

    # 15D Up/Down Volume ratio
    last15 = df_d.tail(15)
    up_v = float(last15.loc[last15["Close"] >= last15["Open"], "Volume"].sum())
    dn_v = float(last15.loc[last15["Close"] < last15["Open"], "Volume"].sum())
    up_dn = (up_v / dn_v) if dn_v > 0 else 2.0

    # Collect patterns from 1D and 1H
    cd_bull, cd_bear = detect_candlesticks(df_d, "1D")
    ch_bull, ch_bear = detect_candlesticks(df_h, "1H")
    gd_bull, gd_bear, _ = detect_chart_patterns(df_d, "1D", is_daily=True)
    gh_bull, gh_bear, _ = detect_chart_patterns(df_h, "1H", is_daily=False)

    all_bull = gd_bull + cd_bull + gh_bull + ch_bull
    all_bear = gd_bear + cd_bear + gh_bear + ch_bear

    # Score UP (0..10)
    up_raw = sum(p["pts"] for p in all_bull)
    up_bonus = (1 if up_dn >= 1.25 else 0) + (1 if rs20 >= 1.5 else 0) + (1 if price > ema20 else 0)
    up_score = min(10, up_raw + up_bonus) if all_bull else 0

    # Score DOWN (0..10)
    dn_raw = sum(p["pts"] for p in all_bear)
    dn_bonus = (1 if up_dn <= 0.80 else 0) + (1 if rs20 <= -1.5 else 0) + (1 if price < ema20 else 0)
    dn_score = min(10, dn_raw + dn_bonus) if all_bear else 0

    # Trade plans (swing carry SL 2.5% - 7%)
    l20 = float(df_d["Low"].tail(20).min())
    h20 = float(df_d["High"].tail(20).max())
    wk52_h = float(df_d["High"].tail(252).max())
    wk52_l = float(df_d["Low"].tail(252).min())

    l_risk = max(price * 0.025, min(price * 0.07, price - min(l20, ema50 * 0.99)))
    l_sl = round(price - l_risk, 2)
    l_tp1 = round(price + 1.5 * l_risk, 2)
    l_tp2 = round(max(wk52_h, price + 2.5 * l_risk) if price < wk52_h * 0.92 else price + 2.5 * l_risk, 2)
    l_rr = round((l_tp2 - price) / l_risk, 2)

    s_risk = max(price * 0.025, min(price * 0.07, max(h20, ema50 * 1.01) - price))
    s_sl = round(price + s_risk, 2)
    s_tp1 = round(price - 1.5 * s_risk, 2)
    s_tp2 = round(min(wk52_l, price - 2.5 * s_risk) if price > wk52_l * 1.08 else price - 2.5 * s_risk, 2)
    s_rr = round((price - s_tp2) / s_risk, 2)

    def make_reason(pats: list[dict[str, Any]], is_up: bool) -> str:
        notes = [p["note"] for p in pats[:3]]
        if is_up and up_dn >= 1.25:
            notes.append(f"Accum Vol {up_dn:.2f}×")
        elif not is_up and up_dn <= 0.80:
            notes.append(f"Distrib Vol {up_dn:.2f}×")
        if is_up and rs20 >= 2.0:
            notes.append(f"RS20 {rs20:+.1f}%")
        elif not is_up and rs20 <= -2.0:
            notes.append(f"RS20 {rs20:+.1f}%")
        return " | ".join(notes) if notes else "Watchlist"

    def pat_labels(pats: list[dict[str, Any]]) -> list[str]:
        return [f"{p['tf']} {p['name']}" for p in pats[:5]]

    base = {
        "symbol": symbol,
        "sector": sector,
        "price": round(price, 2),
        "chg1d": round(chg1d, 2),
        "rs20": round(rs20, 2),
        "rsi14": round(rsi, 1),
        "up_dn_vol": round(up_dn, 2),
        "ema20": round(ema20, 2),
        "ema50": round(ema50, 2),
        "last_date": df_d.index[-1].strftime("%d-%b-%Y"),
    }

    return {
        **base,
        "up": {
            "score": int(up_score),
            "patterns": pat_labels(all_bull),
            "pattern_count": len(all_bull),
            "reason": make_reason(all_bull, True),
            "entry": round(price, 2),
            "sl": l_sl,
            "tp1": l_tp1,
            "tp2": l_tp2,
            "rr": l_rr,
        },
        "down": {
            "score": int(dn_score),
            "patterns": pat_labels(all_bear),
            "pattern_count": len(all_bear),
            "reason": make_reason(all_bear, False),
            "entry": round(price, 2),
            "sl": s_sl,
            "tp1": s_tp1,
            "tp2": s_tp2,
            "rr": s_rr,
        },
    }


def run_pattern_scan(save_json: bool = True) -> dict[str, Any]:
    now = datetime.now(IST)
    tickers = ["^NSEI"] + [f"{s}.NS" for s, _ in n100.NIFTY_100]
    raw_d = yf.download(tickers, period="14mo", interval="1d", group_by="ticker", auto_adjust=False, progress=False, threads=True)
    raw_h = yf.download(tickers, period="30d", interval="60m", group_by="ticker", auto_adjust=False, progress=False, threads=True)

    ndf = _extract_df(raw_d, "^NSEI", is_daily=True)
    nifty_ret20 = 0.0
    nifty_price = 0.0
    if not ndf.empty and len(ndf) >= 21:
        nifty_price = float(ndf["Close"].iloc[-1])
        nifty_ret20 = (nifty_price - float(ndf["Close"].iloc[-21])) / float(ndf["Close"].iloc[-21]) * 100.0

    up_candidates: list[dict[str, Any]] = []
    dn_candidates: list[dict[str, Any]] = []
    skipped: list[str] = []

    for sym, sec in n100.NIFTY_100:
        t = f"{sym}.NS"
        dfd = _extract_df(raw_d, t, is_daily=True)
        dfh = _extract_df(raw_h, t, is_daily=False)
        res = analyze_symbol_patterns(sym, sec, dfd, dfh, nifty_ret20)
        if res is None:
            skipped.append(sym)
            continue
        # Assign stock to its dominant directional side when both trigger weakly
        us, ds = res["up"]["score"], res["down"]["score"]
        if res["up"]["pattern_count"] > 0 and us >= ds:
            up_candidates.append(res)
        if res["down"]["pattern_count"] > 0 and ds >= us:
            dn_candidates.append(res)

    up_sorted = sorted(up_candidates, key=lambda x: (x["up"]["score"], x["up"]["pattern_count"], x["up_dn_vol"], x["rs20"]), reverse=True)
    dn_sorted = sorted(dn_candidates, key=lambda x: (x["down"]["score"], x["down"]["pattern_count"], -x["up_dn_vol"], -x["rs20"]), reverse=True)

    # Tier 1: High-Probability Top 10 UP & Top 10 DOWN (score >= 6 prioritized)
    hp_up = [r for r in up_sorted if r["up"]["score"] >= 6][:10]
    hp_dn = [r for r in dn_sorted if r["down"]["score"] >= 6][:10]
    hp_up_syms = {r["symbol"] for r in hp_up}
    hp_dn_syms = {r["symbol"] for r in hp_dn}

    # Tier 2: Other Possibilities (separate UP & DOWN tables)
    other_up = [r for r in up_sorted if r["symbol"] not in hp_up_syms and r["up"]["score"] >= 2][:25]
    other_dn = [r for r in dn_sorted if r["symbol"] not in hp_dn_syms and r["down"]["score"] >= 2][:25]

    payload: dict[str, Any] = {
        "generated_at": now.strftime("%d-%b-%Y %H:%M IST"),
        "nifty": {"price": round(nifty_price, 2), "ret20": round(nifty_ret20, 2)},
        "analyzed": len(n100.NIFTY_100) - len(skipped),
        "skipped": skipped,
        "high_prob_up": hp_up,
        "high_prob_down": hp_dn,
        "other_up": other_up,
        "other_down": other_dn,
    }
    if save_json:
        OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    p = run_pattern_scan(save_json=True)
    print(f"=== NIFTY 100 PRICE ACTION & PATTERNS (1D / 1H) — {p['generated_at']} ===")
    print(f"Analyzed: {p['analyzed']} | Skipped: {len(p['skipped'])} | NIFTY 20D: {p['nifty']['ret20']:+.2f}%")
    print(f"\nHIGH-PROBABILITY UP ({len(p['high_prob_up'])}):")
    for i, r in enumerate(p["high_prob_up"], 1):
        u = r["up"]
        print(f"  {i:2d}. {r['symbol']:11s} {u['score']:2d}/10 | LTP {r['price']:9.2f} | {', '.join(u['patterns'][:3])} | {u['reason']}")
    print(f"\nHIGH-PROBABILITY DOWN ({len(p['high_prob_down'])}):")
    for i, r in enumerate(p["high_prob_down"], 1):
        d = r["down"]
        print(f"  {i:2d}. {r['symbol']:11s} {d['score']:2d}/10 | LTP {r['price']:9.2f} | {', '.join(d['patterns'][:3])} | {d['reason']}")
    print(f"\nOther UP Possibilities: {len(p['other_up'])} | Other DOWN Possibilities: {len(p['other_down'])}")
    if p["skipped"]:
        print("Skipped:", ", ".join(p["skipped"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
