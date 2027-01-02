#!/usr/bin/env python3
"""
NIFTY 100 Fibonacci Golden Pocket (61.8% - 78.6%) Scanner (1H / 1D).

Detects equity setups where price is IN or NEAR the 61.8% - 78.6% Fibonacci retracement
zone of a clear swing impulse leg, combined with candlestick reversal patterns and
ready for Breakout (BO UP) or Breakdown (BD DOWN):
  - Bullish (UP): Swing Low -> Swing High leg; pullback into 61.8%-78.6% zone
                  + Bottom Hammer / Morning Star / Bull Engulfing / Inside Bar / BO ready
  - Bearish (DOWN): Swing High -> Swing Low leg; bounce into 61.8%-78.6% zone
                    + Top Hammer / Evening Star / Bear Engulfing / Inside Bar / BD ready

Outputs cleanly separated tiers:
  - Tier 1: Top 10 High-Probability UP & Top 10 High-Probability DOWN
  - Tier 2: Other UP Watchlist & Other DOWN Watchlist

Saves: fib_data.json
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
import pattern_scanner as pat

warnings.simplefilter("ignore")

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
OUT_JSON = BASE_DIR / "fib_data.json"


def _extract_df(raw: pd.DataFrame, ticker: str, is_daily: bool) -> pd.DataFrame:
    return pat._extract_df(raw, ticker, is_daily=is_daily)


def _find_best_fib_leg(
    df: pd.DataFrame,
    tf_label: str,
    is_daily: bool,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """
    Find latest meaningful Bullish (Low->High) and Bearish (High->Low) swing impulse
    legs where current price sits near/inside the 61.8%-78.6% retracement pocket.
    """
    is_15m = tf_label == "15m"
    look = df.tail(120 if (is_daily or is_15m) else 110).reset_index(drop=True)
    if len(look) < 30:
        return None, None

    highs = look["High"].to_numpy(dtype=float)
    lows = look["Low"].to_numpy(dtype=float)
    closes = look["Close"].to_numpy(dtype=float)
    price = float(closes[-1])
    min_imp_pct = 0.075 if is_daily else (0.012 if is_15m else 0.025)

    # Search recent major swing extremes (exclude last 2 bars so pullback exists)
    bull_leg: dict[str, Any] | None = None
    bear_leg: dict[str, Any] | None = None

    search_end = len(look) - 2
    for win in ((65, 35) if is_daily else ((70, 35) if is_15m else (60, 30))):
        start = max(0, search_end - win)
        seg_h = highs[start:search_end]
        seg_l = lows[start:search_end]
        if len(seg_h) < 12:
            continue

        hi_rel = int(np.argmax(seg_h))
        lo_rel = int(np.argmin(seg_l))
        hi_idx = start + hi_rel
        lo_idx = start + lo_rel
        hi_val = float(highs[hi_idx])
        lo_val = float(lows[lo_idx])
        span = hi_val - lo_val
        if lo_val <= 0 or span <= 0:
            continue

        # Bullish impulse: Low came BEFORE High, and price pulled back into 55%-84%
        if bull_leg is None and lo_idx < hi_idx and (span / lo_val) >= min_imp_pct:
            # Ensure price hasn't already broken down below the swing low
            if price > lo_val * 1.005:
                ret = (hi_val - price) / span
                if 0.55 <= ret <= 0.84:
                    fib618 = hi_val - 0.618 * span
                    fib786 = hi_val - 0.786 * span
                    fib382 = hi_val - 0.382 * span
                    status = "IN 61.8–78.6" if (0.618 <= ret <= 0.786) else "NEAR 61.8–78.6"
                    bull_leg = {
                        "tf": tf_label,
                        "direction": "UP",
                        "swing_low": round(lo_val, 2),
                        "swing_high": round(hi_val, 2),
                        "impulse_pct": round((span / lo_val) * 100.0, 1),
                        "ret_pct": round(ret * 100.0, 1),
                        "fib_618": round(fib618, 2),
                        "fib_786": round(fib786, 2),
                        "fib_382": round(fib382, 2),
                        "status": status,
                        "in_zone": 0.618 <= ret <= 0.786,
                    }

        # Bearish impulse: High came BEFORE Low, and price bounced into 55%-84%
        if bear_leg is None and hi_idx < lo_idx and (span / hi_val) >= min_imp_pct:
            if price < hi_val * 0.995:
                ret = (price - lo_val) / span
                if 0.55 <= ret <= 0.84:
                    fib618 = lo_val + 0.618 * span
                    fib786 = lo_val + 0.786 * span
                    fib382 = lo_val + 0.382 * span
                    status = "IN 61.8–78.6" if (0.618 <= ret <= 0.786) else "NEAR 61.8–78.6"
                    bear_leg = {
                        "tf": tf_label,
                        "direction": "DOWN",
                        "swing_low": round(lo_val, 2),
                        "swing_high": round(hi_val, 2),
                        "impulse_pct": round((span / hi_val) * 100.0, 1),
                        "ret_pct": round(ret * 100.0, 1),
                        "fib_618": round(fib618, 2),
                        "fib_786": round(fib786, 2),
                        "fib_382": round(fib382, 2),
                        "status": status,
                        "in_zone": 0.618 <= ret <= 0.786,
                    }

    return bull_leg, bear_leg


def _build_side_setup(
    symbol: str,
    sector: str,
    price: float,
    chg1d: float,
    rs20: float,
    rsi: float,
    up_dn_vol: float,
    df: pd.DataFrame,
    leg: dict[str, Any],
    candle_pats: list[dict[str, Any]],
    side: str,
    last_bar: str,
) -> dict[str, Any]:
    is_up = side == "UP"
    tf = leg["tf"]
    prev_h = float(df["High"].iloc[-2]) if len(df) >= 2 else price
    prev_l = float(df["Low"].iloc[-2]) if len(df) >= 2 else price
    cur_c = float(df["Close"].iloc[-1])
    cur_o = float(df["Open"].iloc[-1])

    bo_ready = (is_up and cur_c >= prev_h * 0.996 and cur_c >= cur_o) or (
        not is_up and cur_c <= prev_l * 1.004 and cur_c <= cur_o
    )
    near_trigger = (is_up and (prev_h - price) / max(1e-6, price) <= 0.015) or (
        not is_up and (price - prev_l) / max(1e-6, price) <= 0.015
    )

    score = 0
    # 1. Zone precision (+3 in pocket, +2 near pocket)
    score += 3 if leg["in_zone"] else 2
    # 2. Candlestick reversal confluence (+3 max)
    candle_pts = min(3, sum(p["pts"] for p in candle_pats))
    score += candle_pts
    # 3. BO/BD readiness (+2 ready, +1 near trigger)
    score += 2 if bo_ready else (1 if near_trigger else 0)
    # 4. Volume & RS confluence (+2 max)
    if is_up:
        score += 1 if up_dn_vol >= 1.10 else 0
        score += 1 if rs20 >= 0.0 else 0
    else:
        score += 1 if up_dn_vol <= 0.90 else 0
        score += 1 if rs20 <= 0.0 else 0
    score = min(10, score)

    # Risk / Reward anchored to Fib 78.6% invalidation (tighter intraday bands for 15m)
    min_risk_pct = 0.006 if tf == "15m" else 0.015
    max_risk_pct = 0.025 if tf == "15m" else 0.075
    if is_up:
        trigger = round(prev_h, 2)
        sl_anchor = min(leg["fib_786"] * (0.996 if tf == "15m" else 0.992), float(df["Low"].tail(3).min()) * 0.997)
        risk = max(price * min_risk_pct, min(price * max_risk_pct, price - sl_anchor))
        sl = round(price - risk, 2)
        tp1 = round(max(leg["fib_382"], price + 1.5 * risk), 2)
        tp2 = round(max(leg["swing_high"], price + 2.5 * risk), 2)
        rr = round((tp2 - price) / risk, 2)
        trig_lbl = f"BO above ₹{trigger:,.2f}"
    else:
        trigger = round(prev_l, 2)
        sl_anchor = max(leg["fib_786"] * (1.004 if tf == "15m" else 1.008), float(df["High"].tail(3).max()) * 1.003)
        risk = max(price * min_risk_pct, min(price * max_risk_pct, sl_anchor - price))
        sl = round(price + risk, 2)
        tp1 = round(min(leg["fib_382"], price - 1.5 * risk), 2)
        tp2 = round(min(leg["swing_low"], price - 2.5 * risk), 2)
        rr = round((price - tp2) / risk, 2)
        trig_lbl = f"BD below ₹{trigger:,.2f}"

    pat_names = [f"{p['tf']} {p['name']}" for p in candle_pats[:4]]
    reason_parts = [
        f"{tf} {leg['status']} ({leg['ret_pct']:.1f}% retrace of {leg['impulse_pct']:.1f}% move)",
        f"Fib61.8 ₹{leg['fib_618']:,.1f} / Fib78.6 ₹{leg['fib_786']:,.1f}",
    ]
    if pat_names:
        reason_parts.append("Candle: " + ", ".join(p["name"] for p in candle_pats[:2]))
    if bo_ready:
        reason_parts.append(f"READY {trig_lbl}")
    elif near_trigger:
        reason_parts.append(f"Near {trig_lbl}")

    return {
        "symbol": symbol,
        "sector": sector,
        "side": side,
        "tf": tf,
        "fib_label": f"{tf} FIB",
        "score": int(score),
        "price": round(price, 2),
        "chg1d": round(chg1d, 2),
        "rs20": round(rs20, 2),
        "rsi14": round(rsi, 1),
        "up_dn_vol": round(up_dn_vol, 2),
        "status": leg["status"],
        "in_zone": leg["in_zone"],
        "ret_pct": leg["ret_pct"],
        "fib_618": leg["fib_618"],
        "fib_786": leg["fib_786"],
        "fib_382": leg["fib_382"],
        "swing_low": leg["swing_low"],
        "swing_high": leg["swing_high"],
        "bo_ready": bo_ready,
        "trigger": trigger,
        "trigger_label": trig_lbl,
        "patterns": pat_names,
        "entry": round(price, 2),
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "rr": rr,
        "reason": " | ".join(reason_parts),
        "last_bar": last_bar,
    }


def _pick_top(items: list[dict[str, Any]], min_score: int, limit: int = 10) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    top: list[dict[str, Any]] = []
    used: set[str] = set()
    for r in items:
        if r["score"] >= min_score and r["symbol"] not in used and len(top) < limit:
            top.append(r)
            used.add(r["symbol"])
    top_keys = {(r["symbol"], r["tf"]) for r in top}
    rest = [r for r in items if (r["symbol"], r["tf"]) not in top_keys][:30]
    return top, rest


def run_fib_15m_scan(raw_15m: pd.DataFrame | None = None, nifty_ret20: float = 0.0) -> dict[str, Any]:
    """Scan NIFTY 100 on 15m timeframe for intraday Fibonacci 61.8%-78.6% Golden Pocket setups."""
    now = datetime.now(IST)
    tickers = ["^NSEI"] + [f"{s}.NS" for s, _ in n100.NIFTY_100]
    if raw_15m is None:
        raw_15m = yf.download(tickers, period="10d", interval="15m", group_by="ticker", auto_adjust=False, progress=False, threads=True)

    n15 = _extract_df(raw_15m, "^NSEI", is_daily=False)
    nifty_day_chg = 0.0
    if not n15.empty:
        nd = n15[n15.index.date == n15.index[-1].date()]
        if not nd.empty and float(nd["Open"].iloc[0]) > 0:
            nifty_day_chg = (float(nd["Close"].iloc[-1]) - float(nd["Open"].iloc[0])) / float(nd["Open"].iloc[0]) * 100.0

    up_15: list[dict[str, Any]] = []
    dn_15: list[dict[str, Any]] = []
    skipped: list[str] = []

    for sym, sec in n100.NIFTY_100:
        t = f"{sym}.NS"
        df15 = _extract_df(raw_15m, t, is_daily=False)
        if df15.empty or len(df15) < 35:
            skipped.append(sym)
            continue
        c15 = df15["Close"]
        price = float(c15.iloc[-1])
        today_bars = df15[df15.index.date == df15.index[-1].date()]
        o_today = float(today_bars["Open"].iloc[0]) if not today_bars.empty else float(c15.iloc[-2])
        chg_day = ((price - o_today) / o_today * 100.0) if o_today > 0 else 0.0
        rs_day = chg_day - nifty_day_chg if nifty_ret20 == 0.0 else (chg_day - nifty_day_chg)
        rsi = float(n100.compute_rsi(c15, 14).iloc[-1])
        last15 = df15.tail(15)
        up_v = float(last15.loc[last15["Close"] >= last15["Open"], "Volume"].sum())
        dn_v = float(last15.loc[last15["Close"] < last15["Open"], "Volume"].sum())
        up_dn = (up_v / dn_v) if dn_v > 0 else 2.0

        bull_leg, bear_leg = _find_best_fib_leg(df15, "15m", is_daily=False)
        cp_bull, cp_bear = pat.detect_candlesticks(df15, "15m")
        last_bar = df15.index[-1].strftime("%d-%b %H:%M IST")
        if bull_leg:
            up_15.append(_build_side_setup(sym, sec, price, chg_day, rs_day, rsi, up_dn, df15, bull_leg, cp_bull, "UP", last_bar))
        if bear_leg:
            dn_15.append(_build_side_setup(sym, sec, price, chg_day, rs_day, rsi, up_dn, df15, bear_leg, cp_bear, "DOWN", last_bar))

    up_sorted = sorted(up_15, key=lambda x: (x["score"], x["in_zone"], x["bo_ready"], len(x["patterns"]), x["rs20"]), reverse=True)
    dn_sorted = sorted(dn_15, key=lambda x: (x["score"], x["in_zone"], x["bo_ready"], len(x["patterns"]), -x["rs20"]), reverse=True)
    hp_up, ot_up = _pick_top(up_sorted, min_score=5, limit=10)
    hp_dn, ot_dn = _pick_top(dn_sorted, min_score=5, limit=10)
    return {
        "generated_at": now.strftime("%d-%b-%Y %H:%M IST"),
        "tf": "15m",
        "fib_label": "15m FIB",
        "nifty_day_chg": round(nifty_day_chg, 2),
        "analyzed": len(n100.NIFTY_100) - len(skipped),
        "skipped": skipped,
        "high_prob_up": hp_up,
        "high_prob_down": hp_dn,
        "other_up": ot_up,
        "other_down": ot_dn,
    }


def run_fib_scan(save_json: bool = True, include_15m: bool = True) -> dict[str, Any]:
    now = datetime.now(IST)
    tickers = ["^NSEI"] + [f"{s}.NS" for s, _ in n100.NIFTY_100]
    raw_d = yf.download(tickers, period="14mo", interval="1d", group_by="ticker", auto_adjust=False, progress=False, threads=True)
    raw_h = yf.download(tickers, period="45d", interval="60m", group_by="ticker", auto_adjust=False, progress=False, threads=True)

    ndf = _extract_df(raw_d, "^NSEI", is_daily=True)
    nifty_ret20 = 0.0
    nifty_price = 0.0
    if not ndf.empty and len(ndf) >= 21:
        nifty_price = float(ndf["Close"].iloc[-1])
        nifty_ret20 = (nifty_price - float(ndf["Close"].iloc[-21])) / float(ndf["Close"].iloc[-21]) * 100.0

    up_all: list[dict[str, Any]] = []
    dn_all: list[dict[str, Any]] = []
    skipped: list[str] = []

    for sym, sec in n100.NIFTY_100:
        t = f"{sym}.NS"
        dfd = _extract_df(raw_d, t, is_daily=True)
        dfh = _extract_df(raw_h, t, is_daily=False)
        if dfd.empty or len(dfd) < 60:
            skipped.append(sym)
            continue

        cd = dfd["Close"]
        price = float(cd.iloc[-1])
        prev_c = float(cd.iloc[-2])
        chg1d = (price - prev_c) / prev_c * 100.0
        ret20 = (price - float(cd.iloc[-21])) / float(cd.iloc[-21]) * 100.0
        rs20 = ret20 - nifty_ret20
        rsi = float(n100.compute_rsi(cd, 14).iloc[-1])
        last15 = dfd.tail(15)
        up_v = float(last15.loc[last15["Close"] >= last15["Open"], "Volume"].sum())
        dn_v = float(last15.loc[last15["Close"] < last15["Open"], "Volume"].sum())
        up_dn = (up_v / dn_v) if dn_v > 0 else 2.0

        # Daily Fib 61.8-78.6
        d_bull_leg, d_bear_leg = _find_best_fib_leg(dfd, "1D", is_daily=True)
        d_cp_bull, d_cp_bear = pat.detect_candlesticks(dfd, "1D")
        last_d = dfd.index[-1].strftime("%d-%b-%Y")
        if d_bull_leg:
            up_all.append(_build_side_setup(sym, sec, price, chg1d, rs20, rsi, up_dn, dfd, d_bull_leg, d_cp_bull, "UP", last_d))
        if d_bear_leg:
            dn_all.append(_build_side_setup(sym, sec, price, chg1d, rs20, rsi, up_dn, dfd, d_bear_leg, d_cp_bear, "DOWN", last_d))

        # Hourly Fib 61.8-78.6
        if not dfh.empty and len(dfh) >= 35:
            h_bull_leg, h_bear_leg = _find_best_fib_leg(dfh, "1H", is_daily=False)
            h_cp_bull, h_cp_bear = pat.detect_candlesticks(dfh, "1H")
            last_h = dfh.index[-1].strftime("%d-%b %H:%M IST")
            if h_bull_leg:
                up_all.append(_build_side_setup(sym, sec, price, chg1d, rs20, rsi, up_dn, dfh, h_bull_leg, h_cp_bull, "UP", last_h))
            if h_bear_leg:
                dn_all.append(_build_side_setup(sym, sec, price, chg1d, rs20, rsi, up_dn, dfh, h_bear_leg, h_cp_bear, "DOWN", last_h))

    # Rank: score -> in_zone -> bo_ready -> candle count -> RS
    up_sorted = sorted(up_all, key=lambda x: (x["score"], x["in_zone"], x["bo_ready"], len(x["patterns"]), x["rs20"]), reverse=True)
    dn_sorted = sorted(dn_all, key=lambda x: (x["score"], x["in_zone"], x["bo_ready"], len(x["patterns"]), -x["rs20"]), reverse=True)

    hp_up, other_up = _pick_top(up_sorted, min_score=5, limit=10)
    hp_dn, other_dn = _pick_top(dn_sorted, min_score=5, limit=10)

    fib_15m_data: dict[str, Any] = {}
    if include_15m:
        try:
            fib_15m_data = run_fib_15m_scan(nifty_ret20=nifty_ret20)
        except Exception:
            fib_15m_data = {}

    payload: dict[str, Any] = {
        "generated_at": now.strftime("%d-%b-%Y %H:%M IST"),
        "nifty": {"price": round(nifty_price, 2), "ret20": round(nifty_ret20, 2)},
        "analyzed": len(n100.NIFTY_100) - len(skipped),
        "skipped": skipped,
        "high_prob_up": hp_up,
        "high_prob_down": hp_dn,
        "other_up": other_up,
        "other_down": other_dn,
        "fib_15m": fib_15m_data,
    }
    if save_json:
        OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    p = run_fib_scan(save_json=True)
    print(f"=== FIB 61.8% - 78.6% GOLDEN POCKET SCAN (1H / 1D) — {p['generated_at']} ===")
    print(f"Analyzed: {p['analyzed']} | Skipped: {len(p['skipped'])} | NIFTY 20D: {p['nifty']['ret20']:+.2f}%")
    print(f"\nHIGH-PROBABILITY UP / BO ({len(p['high_prob_up'])}):")
    for i, r in enumerate(p["high_prob_up"], 1):
        print(f"  {i:2d}. {r['symbol']:11s} [{r['tf']}] {r['score']:2d}/10 | LTP {r['price']:9.2f} | Ret {r['ret_pct']:4.1f}% | {r['status']} | {', '.join(r['patterns'][:2]) or 'No candle'} | SL {r['sl']:9.2f} TP2 {r['tp2']:9.2f}")
    print(f"\nHIGH-PROBABILITY DOWN / BD ({len(p['high_prob_down'])}):")
    for i, r in enumerate(p["high_prob_down"], 1):
        print(f"  {i:2d}. {r['symbol']:11s} [{r['tf']}] {r['score']:2d}/10 | LTP {r['price']:9.2f} | Ret {r['ret_pct']:4.1f}% | {r['status']} | {', '.join(r['patterns'][:2]) or 'No candle'} | SL {r['sl']:9.2f} TP2 {r['tp2']:9.2f}")
    print(f"\nOther UP: {len(p['other_up'])} | Other DOWN: {len(p['other_down'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
