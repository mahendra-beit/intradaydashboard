#!/usr/bin/env python3
"""
NSE F&O 5m/15m Market Structure Scanner & Standalone HTML Dashboard Generator.

Scans NIFTY, BANKNIFTY, and a curated basket of liquid NSE F&O stocks using yfinance,
scores each symbol out of 10 for both Buy (Long) and Sell (Short) setups based on:
  1. 15m Market Structure (HH/HL or LH/LL + body-close BOS)
  2. Relative Strength / Weakness vs. NIFTY
  3. Location (15m Discount/Premium 50% zone, PDH/PDL, ORB) + Intraday VWAP
  4. 5m Liquidity Sweep + Displacement MSS
  5. Risk:Reward to nearest 15m swing target (or 2.5R fallback)

Outputs:
  - dashboard_data.json
  - nse_ms_dashboard.html
"""

from __future__ import annotations

import argparse
import html
import json
import math
import sys
import warnings
from datetime import datetime, time as dtime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

warnings.simplefilter("ignore")

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
JSON_OUT = BASE_DIR / "dashboard_data.json"
HTML_OUT = BASE_DIR / "nse_ms_dashboard.html"

# Curated liquid NSE index & F&O universe (Yahoo Finance tickers)
UNIVERSE: list[dict[str, str]] = [
    {"symbol": "NIFTY", "yf": "^NSEI", "sector": "Index", "tv": "NSE:NIFTY"},
    {"symbol": "BANKNIFTY", "yf": "^NSEBANK", "sector": "Index", "tv": "NSE:BANKNIFTY"},
    # Banks & Financials
    {"symbol": "HDFCBANK", "yf": "HDFCBANK.NS", "sector": "Banks", "tv": "NSE:HDFCBANK"},
    {"symbol": "ICICIBANK", "yf": "ICICIBANK.NS", "sector": "Banks", "tv": "NSE:ICICIBANK"},
    {"symbol": "SBIN", "yf": "SBIN.NS", "sector": "Banks", "tv": "NSE:SBIN"},
    {"symbol": "AXISBANK", "yf": "AXISBANK.NS", "sector": "Banks", "tv": "NSE:AXISBANK"},
    {"symbol": "KOTAKBANK", "yf": "KOTAKBANK.NS", "sector": "Banks", "tv": "NSE:KOTAKBANK"},
    {"symbol": "INDUSINDBK", "yf": "INDUSINDBK.NS", "sector": "Banks", "tv": "NSE:INDUSINDBK"},
    {"symbol": "BAJFINANCE", "yf": "BAJFINANCE.NS", "sector": "NBFC", "tv": "NSE:BAJFINANCE"},
    {"symbol": "BAJAJFINSV", "yf": "BAJAJFINSV.NS", "sector": "NBFC", "tv": "NSE:BAJAJFINSV"},
    # IT
    {"symbol": "INFY", "yf": "INFY.NS", "sector": "IT", "tv": "NSE:INFY"},
    {"symbol": "TCS", "yf": "TCS.NS", "sector": "IT", "tv": "NSE:TCS"},
    {"symbol": "HCLTECH", "yf": "HCLTECH.NS", "sector": "IT", "tv": "NSE:HCLTECH"},
    {"symbol": "TECHM", "yf": "TECHM.NS", "sector": "IT", "tv": "NSE:TECHM"},
    {"symbol": "WIPRO", "yf": "WIPRO.NS", "sector": "IT", "tv": "NSE:WIPRO"},
    # Energy / Telecom / Infra
    {"symbol": "RELIANCE", "yf": "RELIANCE.NS", "sector": "Energy", "tv": "NSE:RELIANCE"},
    {"symbol": "BHARTIARTL", "yf": "BHARTIARTL.NS", "sector": "Telecom", "tv": "NSE:BHARTIARTL"},
    {"symbol": "LT", "yf": "LT.NS", "sector": "Infra", "tv": "NSE:LT"},
    {"symbol": "NTPC", "yf": "NTPC.NS", "sector": "Power", "tv": "NSE:NTPC"},
    {"symbol": "POWERGRID", "yf": "POWERGRID.NS", "sector": "Power", "tv": "NSE:POWERGRID"},
    {"symbol": "ADANIENT", "yf": "ADANIENT.NS", "sector": "Infra", "tv": "NSE:ADANIENT"},
    {"symbol": "ADANIPORTS", "yf": "ADANIPORTS.NS", "sector": "Infra", "tv": "NSE:ADANIPORTS"},
    # Auto
    {"symbol": "M&M", "yf": "M&M.NS", "sector": "Auto", "tv": "NSE:M&M"},
    {"symbol": "MARUTI", "yf": "MARUTI.NS", "sector": "Auto", "tv": "NSE:MARUTI"},
    {"symbol": "BAJAJ-AUTO", "yf": "BAJAJ-AUTO.NS", "sector": "Auto", "tv": "NSE:BAJAJ-AUTO"},
    {"symbol": "EICHERMOT", "yf": "EICHERMOT.NS", "sector": "Auto", "tv": "NSE:EICHERMOT"},
    {"symbol": "HEROMOTOCO", "yf": "HEROMOTOCO.NS", "sector": "Auto", "tv": "NSE:HEROMOTOCO"},
    # Metals / Pharma / FMCG
    {"symbol": "TATASTEEL", "yf": "TATASTEEL.NS", "sector": "Metals", "tv": "NSE:TATASTEEL"},
    {"symbol": "HINDALCO", "yf": "HINDALCO.NS", "sector": "Metals", "tv": "NSE:HINDALCO"},
    {"symbol": "JSWSTEEL", "yf": "JSWSTEEL.NS", "sector": "Metals", "tv": "NSE:JSWSTEEL"},
    {"symbol": "SUNPHARMA", "yf": "SUNPHARMA.NS", "sector": "Pharma", "tv": "NSE:SUNPHARMA"},
    {"symbol": "CIPLA", "yf": "CIPLA.NS", "sector": "Pharma", "tv": "NSE:CIPLA"},
    {"symbol": "DRREDDY", "yf": "DRREDDY.NS", "sector": "Pharma", "tv": "NSE:DRREDDY"},
    {"symbol": "ITC", "yf": "ITC.NS", "sector": "FMCG", "tv": "NSE:ITC"},
    {"symbol": "HINDUNILVR", "yf": "HINDUNILVR.NS", "sector": "FMCG", "tv": "NSE:HINDUNILVR"},
    {"symbol": "TRENT", "yf": "TRENT.NS", "sector": "Retail", "tv": "NSE:TRENT"},
]


def _normalize_df(df: pd.DataFrame) -> pd.DataFrame:
    """Flatten MultiIndex columns, standardize names, convert index to IST."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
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
    if out.index.tz is None:
        out.index = out.index.tz_localize("UTC").tz_convert(IST)
    else:
        out.index = out.index.tz_convert(IST)
    # Keep NSE regular session bars (09:15 - 15:30 IST)
    times = out.index.time
    mask = [(t >= dtime(9, 15)) and (t <= dtime(15, 30)) for t in times]
    out = out.loc[mask]
    return out.sort_index()


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = df["Close"].shift(1)
    tr = pd.concat(
        [
            (df["High"] - df["Low"]).abs(),
            (df["High"] - prev_close).abs(),
            (df["Low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / period, min_periods=1, adjust=False).mean()


def compute_intraday_vwap(df: pd.DataFrame) -> pd.Series:
    typical = (df["High"] + df["Low"] + df["Close"]) / 3.0
    vol = df["Volume"].fillna(0.0).clip(lower=0.0)
    dates = df.index.date
    if vol.sum() <= 0:
        # Index spot has 0 volume on Yahoo Finance -> fallback to cumulative TWAP
        return typical.groupby(dates).expanding().mean().reset_index(level=0, drop=True)
    pv = (typical * vol).groupby(dates).cumsum()
    vv = vol.groupby(dates).cumsum().replace(0, np.nan)
    twap = typical.groupby(dates).expanding().mean().reset_index(level=0, drop=True)
    return (pv / vv).fillna(twap)


def confirmed_pivots(highs: np.ndarray, lows: np.ndarray, left: int, right: int) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    n = len(highs)
    ph_list: list[tuple[int, float]] = []
    pl_list: list[tuple[int, float]] = []
    for i in range(left, n - right):
        h_win = highs[i - left : i + right + 1]
        l_win = lows[i - left : i + right + 1]
        if highs[i] == np.max(h_win) and np.sum(h_win == highs[i]) == 1:
            ph_list.append((i, float(highs[i])))
        if lows[i] == np.min(l_win) and np.sum(l_win == lows[i]) == 1:
            pl_list.append((i, float(lows[i])))
    return ph_list, pl_list


def analyze_htf_structure(df15: pd.DataFrame, pivot_len: int = 3) -> dict[str, Any]:
    """Compute non-repainting 15m market structure on closed bars."""
    highs = df15["High"].to_numpy(dtype=float)
    lows = df15["Low"].to_numpy(dtype=float)
    closes = df15["Close"].to_numpy(dtype=float)
    n = len(df15)

    trend = 0
    last_sh: float | None = None
    last_sl: float | None = None
    prot_high: float | None = None
    prot_low: float | None = None
    leg_high: float | None = None
    leg_low: float | None = None
    last_bos = "None"

    ph_map = dict(confirmed_pivots(highs, lows, pivot_len, pivot_len)[0])
    pl_map = dict(confirmed_pivots(highs, lows, pivot_len, pivot_len)[1])

    for i in range(n):
        conf_idx = i - pivot_len
        if conf_idx in ph_map:
            last_sh = ph_map[conf_idx]
            if trend <= 0 and (prot_high is None or last_sh < prot_high):
                prot_high = last_sh
        if conf_idx in pl_map:
            last_sl = pl_map[conf_idx]
            if trend >= 0 and (prot_low is None or last_sl > prot_low):
                prot_low = last_sl

        if i > 0:
            if last_sh is not None and closes[i] > last_sh and closes[i - 1] <= last_sh:
                trend = 1
                prot_low = last_sl if last_sl is not None else float(lows[i])
                leg_low = prot_low
                leg_high = float(highs[i])
                last_bos = f"Bull BOS @ {last_sh:.2f}"
            elif last_sl is not None and closes[i] < last_sl and closes[i - 1] >= last_sl:
                trend = -1
                prot_high = last_sh if last_sh is not None else float(highs[i])
                leg_high = prot_high
                leg_low = float(lows[i])
                last_bos = f"Bear BOS @ {last_sl:.2f}"

        if trend == 1:
            leg_high = float(highs[i]) if leg_high is None else max(leg_high, float(highs[i]))
        elif trend == -1:
            leg_low = float(lows[i]) if leg_low is None else min(leg_low, float(lows[i]))

    if leg_high is None or leg_low is None or leg_high <= leg_low:
        recent = df15.tail(min(20, n))
        leg_high = float(recent["High"].max())
        leg_low = float(recent["Low"].min())

    eq = (leg_high + leg_low) * 0.5
    zone_pct = ((closes[-1] - leg_low) / (leg_high - leg_low) * 100.0) if leg_high > leg_low else 50.0

    # Derive fallback HH/HL/LH/LL bias if no fresh BOS fired yet
    if trend == 0 and len(ph_map) >= 2 and len(pl_map) >= 2:
        last_two_h = [ph_map[k] for k in sorted(ph_map)[-2:]]
        last_two_l = [pl_map[k] for k in sorted(pl_map)[-2:]]
        if last_two_h[1] > last_two_h[0] and last_two_l[1] > last_two_l[0]:
            trend = 1
            last_bos = "HH/HL Structure"
        elif last_two_h[1] < last_two_h[0] and last_two_l[1] < last_two_l[0]:
            trend = -1
            last_bos = "LH/LL Structure"

    return {
        "trend": trend,
        "bias": "BULLISH" if trend == 1 else "BEARISH" if trend == -1 else "RANGE",
        "last_sh": last_sh if last_sh is not None else leg_high,
        "last_sl": last_sl if last_sl is not None else leg_low,
        "prot_high": prot_high,
        "prot_low": prot_low,
        "leg_high": leg_high,
        "leg_low": leg_low,
        "eq": eq,
        "zone_pct": float(max(0.0, min(100.0, zone_pct))),
        "last_bos": last_bos,
    }


def analyze_symbol(
    meta: dict[str, str],
    df5: pd.DataFrame,
    df15: pd.DataFrame,
    nifty_day_pct: float,
) -> dict[str, Any] | None:
    if df5.empty or df15.empty or len(df5) < 25 or len(df15) < 15:
        return None

    atr5_s = compute_atr(df5, 14)
    vwap5_s = compute_intraday_vwap(df5)
    atr = float(atr5_s.iloc[-1])
    vwap = float(vwap5_s.iloc[-1])
    price = float(df5["Close"].iloc[-1])
    last_ts = df5.index[-1]

    if atr <= 0 or math.isnan(atr) or math.isnan(price):
        return None

    # Session levels (latest session vs previous session)
    dates = sorted(set(df5.index.date))
    today = dates[-1]
    df_today = df5[df5.index.date == today]
    day_open = float(df_today["Open"].iloc[0])
    day_high = float(df_today["High"].max())
    day_low = float(df_today["Low"].min())
    day_pct = ((price - day_open) / day_open * 100.0) if day_open > 0 else 0.0

    if len(dates) >= 2:
        prev_day = dates[-2]
        df_prev = df5[df5.index.date == prev_day]
        pdh = float(df_prev["High"].max())
        pdl = float(df_prev["Low"].min())
        prev_close = float(df_prev["Close"].iloc[-1])
        chg_pct = ((price - prev_close) / prev_close * 100.0) if prev_close > 0 else day_pct
    else:
        pdh = day_high
        pdl = day_low
        chg_pct = day_pct

    # Opening Range (first 3 bars of 5m = 09:15-09:30)
    orb = df_today.head(3)
    orb_high = float(orb["High"].max())
    orb_low = float(orb["Low"].min())

    htf = analyze_htf_structure(df15, pivot_len=3)

    # 5m pivots & recent sweep / displacement MSS detection (last 12 bars)
    h5 = df5["High"].to_numpy(dtype=float)
    l5 = df5["Low"].to_numpy(dtype=float)
    o5 = df5["Open"].to_numpy(dtype=float)
    c5 = df5["Close"].to_numpy(dtype=float)
    atr5_arr = atr5_s.to_numpy(dtype=float)
    ph5, pl5 = confirmed_pivots(h5, l5, 2, 2)

    recent_sh = ph5[-1][1] if ph5 else float(np.max(h5[-15:]))
    recent_sl = pl5[-1][1] if pl5 else float(np.min(l5[-15:]))

    lookback_start = max(2, len(df5) - 12)
    bull_sweep = False
    bear_sweep = False
    bull_sweep_low = day_low
    bear_sweep_high = day_high
    bull_mss = False
    bear_mss = False
    bull_fvg_mid: float | None = None
    bear_fvg_mid: float | None = None

    for i in range(lookback_start, len(df5)):
        # Sweeps against 5m swing, ORB, or PDH/PDL
        if (l5[i] < recent_sl and c5[i] > recent_sl) or (l5[i] < pdl and c5[i] > pdl) or (l5[i] < orb_low and c5[i] > orb_low):
            bull_sweep = True
            bull_sweep_low = min(bull_sweep_low, float(l5[i])) if bull_sweep_low else float(l5[i])
            if i == lookback_start or bull_sweep_low == day_low:
                bull_sweep_low = float(l5[i])

        if (h5[i] > recent_sh and c5[i] < recent_sh) or (h5[i] > pdh and c5[i] < pdh) or (h5[i] > orb_high and c5[i] < orb_high):
            bear_sweep = True
            bear_sweep_high = max(bear_sweep_high, float(h5[i])) if bear_sweep_high else float(h5[i])
            if i == lookback_start or bear_sweep_high == day_high:
                bear_sweep_high = float(h5[i])

        body = abs(c5[i] - o5[i])
        disp = body >= atr5_arr[i] * 0.95
        if c5[i] > o5[i] and disp and c5[i] > recent_sh * 0.9995:
            bull_mss = True
        if c5[i] < o5[i] and disp and c5[i] < recent_sl * 1.0005:
            bear_mss = True

        # FVG in recent 6 bars
        if i >= len(df5) - 6 and i >= 2:
            if l5[i] > h5[i - 2]:
                bull_fvg_mid = (float(l5[i]) + float(h5[i - 2])) * 0.5
            if h5[i] < l5[i - 2]:
                bear_fvg_mid = (float(h5[i]) + float(l5[i - 2])) * 0.5

    # Tighter sweep extreme for realistic SL
    recent_low = float(np.min(l5[-10:]))
    recent_high = float(np.max(h5[-10:]))
    if not bull_sweep:
        bull_sweep_low = recent_low
    if not bear_sweep:
        bear_sweep_high = recent_high

    rs_vs_nifty = day_pct - nifty_day_pct
    above_vwap = price >= vwap
    vwap_reclaim = (c5[-1] >= vwap) and (float(np.min(l5[-3:])) <= vwap)
    vwap_reject = (c5[-1] <= vwap) and (float(np.max(h5[-3:])) >= vwap)

    # Sparkline points (last 24 closed 5m bars)
    spark = [round(float(x), 2) for x in c5[-24:]]

    # ---- BUY SCORE (0..10) ----
    b_struct = 2 if htf["trend"] == 1 else (1 if htf["trend"] == 0 and price > htf["eq"] else 0)
    if meta["symbol"] == "NIFTY":
        b_rs = 1 if day_pct > 0.15 else 0
    else:
        b_rs = 2 if rs_vs_nifty >= 0.25 else (1 if rs_vs_nifty >= -0.05 else 0)
    in_disc = htf["zone_pct"] <= 55.0 or (price > orb_high and price <= orb_high + 1.5 * atr)
    b_loc = (1 if in_disc else 0) + (1 if (above_vwap or vwap_reclaim) else 0)
    b_trig = (1 if bull_sweep else 0) + (1 if bull_mss else 0)

    min_sl_dist = max(0.8 * atr, price * 0.0020)

    b_entry = bull_fvg_mid if (bull_fvg_mid is not None and bull_fvg_mid < price) else round((bull_sweep_low + price) * 0.5 if price > bull_sweep_low else price, 2)
    b_sl = bull_sweep_low - 0.15 * atr
    if b_entry - b_sl < min_sl_dist:
        b_sl = b_entry - min_sl_dist
    b_risk = max(0.05, b_entry - b_sl)
    b_tp1 = b_entry + 1.5 * b_risk
    b_tp2 = htf["last_sh"] if htf["last_sh"] > b_entry + 2.0 * b_risk else b_entry + 2.5 * b_risk
    b_rr = (b_tp2 - b_entry) / b_risk
    b_rr_pts = 2 if b_rr >= 2.0 else (1 if b_rr >= 1.5 else 0)
    buy_score = b_struct + b_rs + b_loc + b_trig + b_rr_pts

    # ---- SELL SCORE (0..10) ----
    s_struct = 2 if htf["trend"] == -1 else (1 if htf["trend"] == 0 and price < htf["eq"] else 0)
    if meta["symbol"] == "NIFTY":
        s_rs = 1 if day_pct < -0.15 else 0
    else:
        s_rs = 2 if rs_vs_nifty <= -0.25 else (1 if rs_vs_nifty <= 0.05 else 0)
    in_prem = htf["zone_pct"] >= 45.0 or (price < orb_low and price >= orb_low - 1.5 * atr)
    s_loc = (1 if in_prem else 0) + (1 if (not above_vwap or vwap_reject) else 0)
    s_trig = (1 if bear_sweep else 0) + (1 if bear_mss else 0)

    s_entry = bear_fvg_mid if (bear_fvg_mid is not None and bear_fvg_mid > price) else round((bear_sweep_high + price) * 0.5 if bear_sweep_high > price else price, 2)
    s_sl = bear_sweep_high + 0.15 * atr
    if s_sl - s_entry < min_sl_dist:
        s_sl = s_entry + min_sl_dist
    s_risk = max(0.05, s_sl - s_entry)
    s_tp1 = s_entry - 1.5 * s_risk
    s_tp2 = htf["last_sl"] if htf["last_sl"] < s_entry - 2.0 * s_risk else s_entry - 2.5 * s_risk
    s_rr = (s_entry - s_tp2) / s_risk
    s_rr_pts = 2 if s_rr >= 2.0 else (1 if s_rr >= 1.5 else 0)
    sell_score = s_struct + s_rs + s_loc + s_trig + s_rr_pts

    # Setup summary tags
    buy_tags: list[str] = []
    if b_struct == 2:
        buy_tags.append("15m HH/HL")
    if b_rs == 2:
        buy_tags.append("Strong RS")
    if above_vwap:
        buy_tags.append(">VWAP")
    if bull_sweep:
        buy_tags.append("5m Sweep")
    if bull_mss:
        buy_tags.append("Bull MSS")
    if bull_fvg_mid is not None:
        buy_tags.append("FVG")

    sell_tags: list[str] = []
    if s_struct == 2:
        sell_tags.append("15m LH/LL")
    if s_rs == 2:
        sell_tags.append("Weak RS")
    if not above_vwap:
        sell_tags.append("<VWAP")
    if bear_sweep:
        sell_tags.append("5m Sweep")
    if bear_mss:
        sell_tags.append("Bear MSS")
    if bear_fvg_mid is not None:
        sell_tags.append("FVG")

    return {
        "symbol": meta["symbol"],
        "sector": meta["sector"],
        "tv": meta["tv"],
        "price": round(price, 2),
        "chg_pct": round(chg_pct, 2),
        "day_pct": round(day_pct, 2),
        "rs_vs_nifty": round(rs_vs_nifty, 2),
        "vwap": round(vwap, 2),
        "above_vwap": above_vwap,
        "atr5": round(atr, 2),
        "pdh": round(pdh, 2),
        "pdl": round(pdl, 2),
        "orb_high": round(orb_high, 2),
        "orb_low": round(orb_low, 2),
        "htf_bias": htf["bias"],
        "htf_bos": htf["last_bos"],
        "htf_eq": round(htf["eq"], 2),
        "zone_pct": round(htf["zone_pct"], 1),
        "last_bar_ist": last_ts.strftime("%d-%b %H:%M IST"),
        "spark": spark,
        "buy": {
            "score": int(buy_score),
            "breakdown": {"struct": b_struct, "rs": b_rs, "loc": b_loc, "trig": b_trig, "rr": b_rr_pts},
            "entry": round(b_entry, 2),
            "sl": round(b_sl, 2),
            "tp1": round(b_tp1, 2),
            "tp2": round(b_tp2, 2),
            "rr": round(b_rr, 2),
            "tags": buy_tags,
        },
        "sell": {
            "score": int(sell_score),
            "breakdown": {"struct": s_struct, "rs": s_rs, "loc": s_loc, "trig": s_trig, "rr": s_rr_pts},
            "entry": round(s_entry, 2),
            "sl": round(s_sl, 2),
            "tp1": round(s_tp1, 2),
            "tp2": round(s_tp2, 2),
            "rr": round(s_rr, 2),
            "tags": sell_tags,
        },
    }


def market_status_ist(now: datetime) -> str:
    if now.weekday() >= 5:
        return "WEEKEND — Last Session Data"
    t = now.time()
    if t < dtime(9, 0):
        return "PRE-MARKET — Last Session Setup"
    if dtime(9, 0) <= t < dtime(9, 15):
        return "PRE-OPEN (09:00–09:15 IST)"
    if dtime(9, 15) <= t < dtime(9, 30):
        return "OPENING RANGE (Observe Only)"
    if dtime(9, 30) <= t <= dtime(11, 30):
        return "PRIME MORNING WINDOW (Live)"
    if dtime(11, 30) < t < dtime(13, 15):
        return "MID-DAY CHOP FILTER (Caution)"
    if dtime(13, 15) <= t <= dtime(14, 45):
        return "PRIME AFTERNOON WINDOW (Live)"
    if dtime(14, 45) < t <= dtime(15, 30):
        return "CLOSING WINDOW (Square-Off Soon)"
    return "AFTER HOURS — Next Day Watchlist"


def fetch_live_data(universe: list[dict[str, str]]) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], list[str]]:
    import yfinance as yf

    tickers = [u["yf"] for u in universe]
    data5_raw = yf.download(tickers, period="5d", interval="5m", group_by="ticker", auto_adjust=False, progress=False, threads=True)
    data15_raw = yf.download(tickers, period="10d", interval="15m", group_by="ticker", auto_adjust=False, progress=False, threads=True)

    d5_map: dict[str, pd.DataFrame] = {}
    d15_map: dict[str, pd.DataFrame] = {}
    skipped: list[str] = []

    def extract(raw: pd.DataFrame, ticker: str) -> pd.DataFrame:
        if raw is None or raw.empty:
            return pd.DataFrame()
        if isinstance(raw.columns, pd.MultiIndex):
            if ticker in raw.columns.get_level_values(0):
                return _normalize_df(raw[ticker])
            if ticker in raw.columns.get_level_values(1):
                return _normalize_df(raw.xs(ticker, axis=1, level=1))
            return pd.DataFrame()
        return _normalize_df(raw)

    for u in universe:
        sym = u["symbol"]
        t = u["yf"]
        df5 = extract(data5_raw, t)
        df15 = extract(data15_raw, t)
        if df5.empty or df15.empty:
            skipped.append(sym)
        else:
            d5_map[sym] = df5
            d15_map[sym] = df15

    return d5_map, d15_map, skipped


def generate_synthetic_data(universe: list[dict[str, str]]) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], list[str]]:
    """Offline self-test synthetic data generator."""
    rng = np.random.default_rng(42)
    idx5 = pd.date_range("2026-12-22 09:15", periods=75, freq="5min", tz=IST)
    idx5_prev = pd.date_range("2026-12-21 09:15", periods=75, freq="5min", tz=IST)
    full5 = idx5_prev.append(idx5)
    idx15 = pd.date_range("2026-12-22 09:15", periods=25, freq="15min", tz=IST)
    idx15_prev = pd.date_range("2026-12-21 09:15", periods=25, freq="15min", tz=IST)
    full15 = idx15_prev.append(idx15)

    d5_map: dict[str, pd.DataFrame] = {}
    d15_map: dict[str, pd.DataFrame] = {}
    for k, u in enumerate(universe[:14]):
        drift = 0.0005 if k % 2 == 0 else -0.0005
        base = 24000.0 if u["symbol"] == "NIFTY" else (52000.0 if u["symbol"] == "BANKNIFTY" else 1000.0 + k * 120)
        rets5 = drift + rng.normal(0, 0.0022, len(full5))
        close5 = base * np.cumprod(1 + rets5)
        open5 = np.r_[base, close5[:-1]]
        high5 = np.maximum(open5, close5) * (1 + rng.uniform(0.0002, 0.002, len(full5)))
        low5 = np.minimum(open5, close5) * (1 - rng.uniform(0.0002, 0.002, len(full5)))
        vol5 = rng.integers(5000, 120000, len(full5)).astype(float)
        d5_map[u["symbol"]] = pd.DataFrame({"Open": open5, "High": high5, "Low": low5, "Close": close5, "Volume": vol5}, index=full5)

        df15 = d5_map[u["symbol"]].resample("15min").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()
        d15_map[u["symbol"]] = df15.reindex(full15).dropna()

    return d5_map, d15_map, []


def render_sparkline_svg(points: list[float], is_positive: bool) -> str:
    if len(points) < 2:
        return ""
    w, h = 110, 30
    mn, mx = min(points), max(points)
    span = (mx - mn) if mx > mn else 1.0
    coords = []
    for i, p in enumerate(points):
        x = (i / (len(points) - 1)) * (w - 4) + 2
        y = h - 3 - ((p - mn) / span) * (h - 6)
        coords.append(f"{x:.1f},{y:.1f}")
    color = "#22c55e" if is_positive else "#ef4444"
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}"><polyline fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round" points="{" ".join(coords)}"/></svg>'


def render_cards_html(items: list[dict[str, Any]], side: str) -> str:
    if not items:
        return '<div class="empty-msg">No qualifying setups found.</div>'
    is_buy = side == "buy"
    accent = "#22c55e" if is_buy else "#ef4444"
    side_label = "BUY" if is_buy else "SELL"
    rows = []
    for rank, item in enumerate(items, 1):
        s = item[side]
        sc = s["score"]
        bd = s["breakdown"]
        tags_html = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in s["tags"])
        spark = render_sparkline_svg(item["spark"], item["chg_pct"] >= 0)
        chg_cls = "pos" if item["chg_pct"] >= 0 else "neg"
        rs_cls = "pos" if item["rs_vs_nifty"] >= 0 else "neg"
        badge_cls = "high" if sc >= 7 else ("mid" if sc >= 5 else "low")
        rows.append(
            f"""
            <article class="setup-card {side}">
              <div class="card-top">
                <div class="rank-sym">
                  <span class="rank">#{rank}</span>
                  <div>
                    <div class="sym-row">
                      <span class="sym">{html.escape(item['symbol'])}</span>
                      <span class="sector">{html.escape(item['sector'])}</span>
                    </div>
                    <div class="sub-row">
                      <span class="ltp">₹{item['price']:,.2f}</span>
                      <span class="{chg_cls}">{item['chg_pct']:+.2f}%</span>
                      <span class="rs {rs_cls}">RS {item['rs_vs_nifty']:+.2f}%</span>
                    </div>
                  </div>
                </div>
                <div class="score-wrap">
                  <div class="score-badge {badge_cls}">{sc}<span>/10</span></div>
                  <div class="side-pill" style="color:{accent}">{side_label}</div>
                </div>
              </div>

              <div class="mid-row">
                <div class="tags">{tags_html or '<span class="tag muted">Watchlist</span>'}</div>
                <div class="spark">{spark}</div>
              </div>

              <div class="levels-grid">
                <div><label>Entry Zone</label><strong>₹{s['entry']:,.2f}</strong></div>
                <div><label>Stop-Loss</label><strong class="sl-txt">₹{s['sl']:,.2f}</strong></div>
                <div><label>TP1 (1.5R)</label><strong class="tp-txt">₹{s['tp1']:,.2f}</strong></div>
                <div><label>TP2 / Target</label><strong class="tp-txt">₹{s['tp2']:,.2f}</strong></div>
                <div><label>R:R</label><strong>1:{s['rr']:.2f}</strong></div>
              </div>

              <div class="card-foot">
                <div class="bd">
                  15m:{bd['struct']}/2 · RS:{bd['rs']}/2 · Loc:{bd['loc']}/2 · 5m:{bd['trig']}/2 · RR:{bd['rr']}/2
                </div>
                <div class="foot-actions">
                  <span class="bos-info">{html.escape(item['htf_bias'])} · Zone {item['zone_pct']:.0f}%</span>
                  <button class="copy-btn" onclick="copyTv('{html.escape(item['tv'])}', this)">Copy TV</button>
                </div>
              </div>
            </article>
            """
        )
    return "\n".join(rows)


def render_dashboard_html(payload: dict[str, Any]) -> str:
    buy_html = render_cards_html(payload["top_5_buy"], "buy")
    sell_html = render_cards_html(payload["top_5_sell"], "sell")
    nifty = payload.get("nifty_summary") or {}
    bn = payload.get("banknifty_summary") or {}
    skipped = payload.get("skipped_symbols") or []
    source_label = payload.get("data_source", "yfinance (5m / 15m)")
    data_json_safe = json.dumps(payload["all_stocks"]).replace("</", "<\\/")

    def idx_pill(name: str, obj: dict[str, Any]) -> str:
        if not obj:
            return f'<div class="idx-pill"><span class="idx-name">{name}</span><span class="muted">N/A</span></div>'
        cls = "pos" if obj["chg_pct"] >= 0 else "neg"
        bcls = "bull" if obj["htf_bias"] == "BULLISH" else ("bear" if obj["htf_bias"] == "BEARISH" else "rng")
        vdiff = float(obj["price"]) - float(obj["vwap"])
        if vdiff >= 0:
            vwap_html = f'<span class="pos">▲ Above VWAP ₹{obj["vwap"]:,.2f} (+{vdiff:,.2f})</span>'
        else:
            vwap_html = f'<span class="neg">▼ Below VWAP ₹{obj["vwap"]:,.2f} ({vdiff:,.2f})</span>'
        return (
            f'<div class="idx-pill">'
            f'<span class="idx-name">{name}</span>'
            f'<span class="idx-px">₹{obj["price"]:,.2f}</span>'
            f'<span class="{cls}">{obj["chg_pct"]:+.2f}%</span>'
            f'<span class="bias-chip {bcls}">15m {obj["htf_bias"]}</span>'
            f'{vwap_html}'
            f'</div>'
        )

    skipped_note = f"Skipped (no data): {', '.join(skipped)}" if skipped else "All symbols loaded cleanly"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>NSE 5m/15m Market Structure Dashboard</title>
<style>
  :root {{
    --bg: #0b1020;
    --panel: #121931;
    --card: #161f3b;
    --border: #263259;
    --text: #e5ecf6;
    --muted: #8ea0c0;
    --green: #22c55e;
    --red: #ef4444;
    --amber: #f59e0b;
    --blue: #38bdf8;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
    background: var(--bg);
    color: var(--text);
    padding: 16px;
    line-height: 1.45;
    overflow-x: hidden;
  }}
  .container {{ max-width: 1480px; width: 100%; margin: 0 auto; }}
  header {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start;
    gap: 12px; background: var(--panel); border: 1px solid var(--border);
    border-radius: 14px; padding: 16px 18px; margin-bottom: 14px;
  }}
  h1 {{ font-size: 1.3rem; font-weight: 700; letter-spacing: 0.2px; }}
  .subtitle {{ font-size: 0.82rem; color: var(--muted); margin-top: 3px; }}
  .header-right {{ display: flex; flex-direction: column; align-items: flex-start; gap: 7px; max-width: 100%; }}
  @media (min-width: 1120px) {{
    .header-right {{ align-items: flex-end; }}
  }}
  .status-pill {{
    background: rgba(56, 189, 248, 0.14); color: var(--blue); border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 999px; padding: 4px 12px; font-size: 0.78rem; font-weight: 600;
  }}
  .idx-bar {{ display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 18px; }}
  .idx-pill {{
    display: flex; flex-wrap: wrap; align-items: center; gap: 10px;
    background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
    padding: 10px 16px; font-size: 0.9rem;
  }}
  .idx-name {{ font-weight: 700; color: #fff; }}
  .idx-px {{ font-weight: 600; }}
  .bias-chip {{
    font-size: 0.72rem; font-weight: 700; padding: 2px 8px; border-radius: 6px;
  }}
  .bias-chip.bull {{ background: rgba(34,197,94,0.16); color: var(--green); }}
  .bias-chip.bear {{ background: rgba(239,68,68,0.16); color: var(--red); }}
  .bias-chip.rng  {{ background: rgba(245,158,11,0.16); color: var(--amber); }}
  .pos {{ color: var(--green); font-weight: 600; }}
  .neg {{ color: var(--red); font-weight: 600; }}
  .muted {{ color: var(--muted); font-size: 0.8rem; }}

  .dual-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 440px), 1fr));
    gap: 16px; margin-bottom: 22px;
  }}
  .col-panel {{
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 14px; padding: 14px; min-width: 0; overflow: hidden;
  }}
  .col-head {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    gap: 6px; padding-bottom: 10px; margin-bottom: 12px; border-bottom: 1px solid var(--border);
  }}
  .col-head h2 {{ font-size: 1.02rem; font-weight: 700; }}
  .col-head.buy h2 {{ color: var(--green); }}
  .col-head.sell h2 {{ color: var(--red); }}

  .setup-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 12px;
    padding: 12px 13px; margin-bottom: 12px; min-width: 0; overflow: hidden;
    transition: border-color 0.15s;
  }}
  .setup-card.buy {{ border-left: 4px solid var(--green); }}
  .setup-card.sell {{ border-left: 4px solid var(--red); }}
  .setup-card:last-child {{ margin-bottom: 0; }}
  .card-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }}
  .rank-sym {{ display: flex; align-items: center; gap: 10px; }}
  .rank {{ font-size: 0.9rem; font-weight: 800; color: var(--muted); min-width: 24px; }}
  .sym-row {{ display: flex; align-items: center; gap: 8px; }}
  .sym {{ font-size: 1.05rem; font-weight: 700; color: #fff; }}
  .sector {{
    font-size: 0.7rem; color: var(--muted); background: rgba(255,255,255,0.06);
    padding: 1px 7px; border-radius: 5px;
  }}
  .sub-row {{ display: flex; gap: 10px; font-size: 0.82rem; margin-top: 2px; }}
  .ltp {{ font-weight: 600; color: var(--text); }}
  .score-wrap {{ text-align: right; }}
  .score-badge {{
    font-size: 1.15rem; font-weight: 800; padding: 3px 10px; border-radius: 8px; display: inline-block;
  }}
  .score-badge span {{ font-size: 0.72rem; font-weight: 600; opacity: 0.75; }}
  .score-badge.high {{ background: rgba(34,197,94,0.18); color: var(--green); }}
  .score-badge.mid  {{ background: rgba(245,158,11,0.18); color: var(--amber); }}
  .score-badge.low  {{ background: rgba(148,163,184,0.16); color: var(--muted); }}
  .side-pill {{ font-size: 0.7rem; font-weight: 800; letter-spacing: 0.6px; margin-top: 2px; }}

  .mid-row {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px;
    margin: 9px 0 9px;
  }}
  .spark {{ flex-shrink: 0; max-width: 100%; }}
  .tags {{ display: flex; flex-wrap: wrap; gap: 5px; }}
  .tag {{
    font-size: 0.7rem; font-weight: 600; padding: 2px 7px; border-radius: 5px;
    background: rgba(56,189,248,0.12); color: #9ad8f8; border: 1px solid rgba(56,189,248,0.22);
  }}
  .tag.muted {{ color: var(--muted); background: rgba(255,255,255,0.05); border-color: transparent; }}

  .levels-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(92px, 1fr)); gap: 8px;
    background: rgba(11,16,32,0.55); border-radius: 8px; padding: 8px 10px;
  }}
  .levels-grid label {{ display: block; font-size: 0.68rem; color: var(--muted); margin-bottom: 1px; }}
  .levels-grid strong {{ font-size: 0.84rem; font-weight: 700; }}
  .sl-txt {{ color: #fca5a5; }}
  .tp-txt {{ color: #86efac; }}

  .card-foot {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    gap: 8px; margin-top: 9px; font-size: 0.74rem; color: var(--muted);
  }}
  .foot-actions {{ display: flex; align-items: center; gap: 8px; }}
  .copy-btn {{
    background: rgba(255,255,255,0.08); color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 2px 8px; font-size: 0.72rem; cursor: pointer;
  }}
  .copy-btn:hover {{ background: rgba(56,189,248,0.22); border-color: var(--blue); }}

  .table-panel {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 16px;
  }}
  .table-controls {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    gap: 10px; margin-bottom: 12px;
  }}
  .table-controls input, .table-controls select {{
    background: var(--bg); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 6px 10px; font-size: 0.85rem;
  }}
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.83rem; }}
  th, td {{ padding: 8px 10px; text-align: left; border-bottom: 1px solid rgba(38,50,89,0.7); white-space: nowrap; }}
  th {{ color: var(--muted); font-size: 0.74rem; text-transform: uppercase; cursor: pointer; }}
  th:hover {{ color: #fff; }}
  tr:hover td {{ background: rgba(255,255,255,0.03); }}

  footer {{
    margin-top: 16px; font-size: 0.76rem; color: var(--muted);
    display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px;
  }}
  @media (max-width: 680px) {{
    .dual-grid {{ grid-template-columns: 1fr; }}
    .levels-grid {{ grid-template-columns: repeat(2, 1fr); }}
  }}
</style>
</head>
<body>
<div class="container">
  <header>
    <div>
      <h1>NSE 5m / 15m Market Structure Dashboard</h1>
      <div class="subtitle">
        NIFTY, BANKNIFTY &amp; Liquid F&amp;O Watchlist · Updated {html.escape(payload['generated_at'])} · Source: {html.escape(source_label)}
      </div>
    </div>
    <div class="header-right">
      <div class="status-pill">{html.escape(payload['market_status'])}</div>
      <div class="muted">Re-run <code>run_scanner.bat</code> after 09:30 IST to refresh live intraday sweeps &amp; MSS</div>
    </div>
  </header>

  <section class="idx-bar">
    {idx_pill("NIFTY 50", nifty)}
    {idx_pill("BANKNIFTY", bn)}
    <div class="idx-pill"><span class="idx-name">Universe</span><span>{len(payload['all_stocks'])} symbols</span><span class="muted">Scores ≥ 7/10 = High Probability</span></div>
  </section>

  <section class="dual-grid">
    <div class="col-panel">
      <div class="col-head buy">
        <h2>▲ Top 5 High-Probability BUY Setups</h2>
        <span class="muted">15m Bull + Discount + Sweep/MSS</span>
      </div>
      {buy_html}
    </div>
    <div class="col-panel">
      <div class="col-head sell">
        <h2>▼ Top 5 High-Probability SELL Setups</h2>
        <span class="muted">15m Bear + Premium + Sweep/MSS</span>
      </div>
      {sell_html}
    </div>
  </section>

  <section class="table-panel">
    <div class="table-controls">
      <h3>Full F&amp;O Market Structure Scanner ({len(payload['all_stocks'])})</h3>
      <div style="display:flex; gap:8px; flex-wrap:wrap;">
        <input id="searchBox" type="text" placeholder="Search symbol or sector..." oninput="renderTable()" />
        <select id="biasFilter" onchange="renderTable()">
          <option value="ALL">All 15m Bias</option>
          <option value="BULLISH">15m Bullish</option>
          <option value="BEARISH">15m Bearish</option>
          <option value="RANGE">15m Range</option>
        </select>
        <select id="sortBy" onchange="renderTable()">
          <option value="buy">Sort: Buy Score</option>
          <option value="sell">Sort: Sell Score</option>
          <option value="rs_desc">Sort: Strongest RS</option>
          <option value="rs_asc">Sort: Weakest RS</option>
          <option value="chg_desc">Sort: % Change High</option>
        </select>
      </div>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Symbol</th>
            <th>Sector</th>
            <th>Price</th>
            <th>% Chg</th>
            <th>RS vs NIFTY</th>
            <th>15m Bias</th>
            <th>Zone %</th>
            <th>VWAP</th>
            <th>PDH / PDL</th>
            <th>Buy /10</th>
            <th>Sell /10</th>
            <th>Last Bar</th>
          </tr>
        </thead>
        <tbody id="fullBody"></tbody>
      </table>
    </div>
  </section>

  <footer>
    <div>{html.escape(skipped_note)}</div>
    <div>Educational &amp; tracking dashboard only — not SEBI investment advice. Verify execution price on TradingView/broker chart.</div>
  </footer>
</div>

<script>
  const ALL_ROWS = {data_json_safe};

  function copyTv(sym, btn) {{
    navigator.clipboard?.writeText(sym);
    const old = btn.textContent;
    btn.textContent = "Copied!";
    setTimeout(() => btn.textContent = old, 1200);
  }}

  function renderTable() {{
    const q = document.getElementById("searchBox").value.trim().toLowerCase();
    const bf = document.getElementById("biasFilter").value;
    const sb = document.getElementById("sortBy").value;

    let rows = ALL_ROWS.filter(r => {{
      const okQ = !q || r.symbol.toLowerCase().includes(q) || r.sector.toLowerCase().includes(q);
      const okB = bf === "ALL" || r.htf_bias === bf;
      return okQ && okB;
    }});

    rows.sort((a, b) => {{
      if (sb === "buy") return b.buy.score - a.buy.score || b.rs_vs_nifty - a.rs_vs_nifty;
      if (sb === "sell") return b.sell.score - a.sell.score || a.rs_vs_nifty - b.rs_vs_nifty;
      if (sb === "rs_desc") return b.rs_vs_nifty - a.rs_vs_nifty;
      if (sb === "rs_asc") return a.rs_vs_nifty - b.rs_vs_nifty;
      if (sb === "chg_desc") return b.chg_pct - a.chg_pct;
      return 0;
    }});

    const tb = document.getElementById("fullBody");
    tb.innerHTML = rows.map(r => {{
      const cCls = r.chg_pct >= 0 ? "pos" : "neg";
      const rsCls = r.rs_vs_nifty >= 0 ? "pos" : "neg";
      const bCls = r.htf_bias === "BULLISH" ? "bull" : (r.htf_bias === "BEARISH" ? "bear" : "rng");
      const vDiff = r.price - r.vwap;
      const vTxt = vDiff >= 0
        ? `<span class="pos">₹${{r.vwap.toLocaleString('en-IN')}} ▲ (+${{vDiff.toFixed(2)}})</span>`
        : `<span class="neg">₹${{r.vwap.toLocaleString('en-IN')}} ▼ (${{vDiff.toFixed(2)}})</span>`;
      return `<tr>
        <td><strong>${{r.symbol}}</strong></td>
        <td class="muted">${{r.sector}}</td>
        <td>₹${{r.price.toLocaleString('en-IN')}}</td>
        <td class="${{cCls}}">${{r.chg_pct >= 0 ? '+' : ''}}${{r.chg_pct.toFixed(2)}}%</td>
        <td class="${{rsCls}}">${{r.rs_vs_nifty >= 0 ? '+' : ''}}${{r.rs_vs_nifty.toFixed(2)}}%</td>
        <td><span class="bias-chip ${{bCls}}">${{r.htf_bias}}</span></td>
        <td>${{r.zone_pct.toFixed(0)}}%</td>
        <td>${{vTxt}}</td>
        <td class="muted">₹${{r.pdh.toLocaleString('en-IN')}} / ₹${{r.pdl.toLocaleString('en-IN')}}</td>
        <td><strong class="${{r.buy.score >= 7 ? 'pos' : ''}}">${{r.buy.score}}/10</strong></td>
        <td><strong class="${{r.sell.score >= 7 ? 'neg' : ''}}">${{r.sell.score}}/10</strong></td>
        <td class="muted">${{r.last_bar_ist}}</td>
      </tr>`;
    }}).join("");
  }}
  renderTable();
</script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="NSE 5m/15m Market Structure Scanner")
    parser.add_argument("--demo", action="store_true", help="Run offline self-test with synthetic OHLCV data")
    parser.add_argument(
        "--source",
        choices=["auto", "fyers", "yfinance"],
        default="auto",
        help="Data source: auto (Fyers if logged in today, else yfinance), fyers, or yfinance",
    )
    args = parser.parse_args()

    now = datetime.now(IST)
    if args.demo:
        d5_map, d15_map, skipped = generate_synthetic_data(UNIVERSE)
        data_source = "Synthetic Demo (Offline Test)"
    else:
        use_fyers = False
        try:
            import fyers_provider as fp
            if args.source == "fyers":
                use_fyers = True
            elif args.source == "auto":
                if not fp.is_token_valid() and fp.is_totp_configured():
                    fp.auto_login_totp()
                if fp.is_token_valid():
                    use_fyers = True
        except Exception:
            if args.source == "fyers":
                raise

        if use_fyers:
            import fyers_provider as fp
            d5_map, d15_map, skipped = fp.fetch_fyers_data(UNIVERSE)
            data_source = "FYERS API v3 (Exact NSE 5m/15m)"
        else:
            d5_map, d15_map, skipped = fetch_live_data(UNIVERSE)
            data_source = "yfinance (5m / 15m NSE)"

    # Compute NIFTY intraday % move first for relative strength
    nifty_day_pct = 0.0
    if "NIFTY" in d5_map and not d5_map["NIFTY"].empty:
        ndf = d5_map["NIFTY"]
        today = ndf.index[-1].date()
        ntoday = ndf[ndf.index.date == today]
        if not ntoday.empty:
            n_open = float(ntoday["Open"].iloc[0])
            n_close = float(ntoday["Close"].iloc[-1])
            if n_open > 0:
                nifty_day_pct = (n_close - n_open) / n_open * 100.0

    results: list[dict[str, Any]] = []
    for u in UNIVERSE:
        sym = u["symbol"]
        if sym not in d5_map or sym not in d15_map:
            continue
        res = analyze_symbol(u, d5_map[sym], d15_map[sym], nifty_day_pct)
        if res is not None:
            results.append(res)

    if not results:
        print("ERROR: No symbols could be analyzed (check network or data source).", file=sys.stderr)
        return 1

    # Rank Top 5 Buy and Top 5 Sell (prefer distinct bias alignment, tiebreak by RS & R:R)
    buy_sorted = sorted(
        results,
        key=lambda x: (x["buy"]["score"], x["buy"]["breakdown"]["struct"], x["rs_vs_nifty"], x["buy"]["rr"]),
        reverse=True,
    )
    sell_sorted = sorted(
        results,
        key=lambda x: (x["sell"]["score"], x["sell"]["breakdown"]["struct"], -x["rs_vs_nifty"], x["sell"]["rr"]),
        reverse=True,
    )

    top_5_buy = buy_sorted[:5]
    top_5_sell = sell_sorted[:5]

    nifty_sum = next((r for r in results if r["symbol"] == "NIFTY"), None)
    bn_sum = next((r for r in results if r["symbol"] == "BANKNIFTY"), None)

    payload: dict[str, Any] = {
        "generated_at": now.strftime("%d-%b-%Y %H:%M IST"),
        "market_status": market_status_ist(now),
        "data_source": data_source,
        "nifty_summary": nifty_sum,
        "banknifty_summary": bn_sum,
        "top_5_buy": top_5_buy,
        "top_5_sell": top_5_sell,
        "all_stocks": results,
        "skipped_symbols": skipped,
    }

    JSON_OUT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    HTML_OUT.write_text(render_dashboard_html(payload), encoding="utf-8")

    # Console summary
    print(f"=== NSE 5m/15m Market Structure Scan ({payload['generated_at']}) ===")
    print(f"Status: {payload['market_status']} | Source: {data_source} | Analyzed: {len(results)}")
    print("\nTOP 5 BUY:")
    for i, r in enumerate(top_5_buy, 1):
        b = r["buy"]
        print(f"  {i}. {r['symbol']:11s} Score {b['score']:2d}/10 | LTP {r['price']:9.2f} | E {b['entry']:9.2f} SL {b['sl']:9.2f} TP1 {b['tp1']:9.2f} TP2 {b['tp2']:9.2f} | 1:{b['rr']:.2f}")
    print("\nTOP 5 SELL:")
    for i, r in enumerate(top_5_sell, 1):
        s = r["sell"]
        print(f"  {i}. {r['symbol']:11s} Score {s['score']:2d}/10 | LTP {r['price']:9.2f} | E {s['entry']:9.2f} SL {s['sl']:9.2f} TP1 {s['tp1']:9.2f} TP2 {s['tp2']:9.2f} | 1:{s['rr']:.2f}")
    if skipped:
        print(f"\nSkipped: {', '.join(skipped)}")
    print(f"\nDashboard written to: {HTML_OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
