#!/usr/bin/env python3
"""
1H Commodity Scanner — Gold, Silver, Crude Oil, Natural Gas.

Checks 1H (60m) timeframe for:
  1. MACD (12, 26, 9) Bullish / Bearish Divergence paired with 1H BO / BD
  2. Chart patterns (Double Bottom/Top, Flag-Pole) & Candlesticks
     (Bottom/Top Hammer, Morning/Evening Star, Bull/Bear Engulfing, Inside Bar)

Data: Free Yahoo Finance global futures benchmarks (GC=F, SI=F, CL=F, NG=F),
      mapped to TradingView futures symbols for quick charting alongside MCX.

Saves: commodity_data.json
"""

from __future__ import annotations

import json
import math
import warnings
from datetime import datetime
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
OUT_JSON = BASE_DIR / "commodity_data.json"

COMMODITIES: list[dict[str, str]] = [
    {"name": "Gold", "symbol": "GOLD", "yf": "GC=F", "tv": "COMEX:GC1!", "unit": "$/oz", "mcx_hint": "MCX:GOLD1!"},
    {"name": "Silver", "symbol": "SILVER", "yf": "SI=F", "tv": "COMEX:SI1!", "unit": "$/oz", "mcx_hint": "MCX:SILVER1!"},
    {"name": "Crude Oil", "symbol": "CRUDE", "yf": "CL=F", "tv": "NYMEX:CL1!", "unit": "$/bbl", "mcx_hint": "MCX:CRUDEOIL1!"},
    {"name": "Natural Gas", "symbol": "NG", "yf": "NG=F", "tv": "NYMEX:NG1!", "unit": "$/MMBtu", "mcx_hint": "MCX:NATURALGAS1!"},
]


def _extract_df(raw: pd.DataFrame, ticker: str) -> pd.DataFrame:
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
    if out.index.tz is None:
        out.index = out.index.tz_localize("UTC").tz_convert(IST)
    else:
        out.index = out.index.tz_convert(IST)
    return out.sort_index()


def compute_macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[pd.Series, pd.Series, pd.Series]:
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd = ema_fast - ema_slow
    sig = macd.ewm(span=signal, adjust=False).mean()
    hist = macd - sig
    return macd, sig, hist


def detect_macd_divergence(df: pd.DataFrame, macd: pd.Series, hist: pd.Series) -> dict[str, Any]:
    """Check latest 2 confirmed 1H swing lows/highs for regular MACD divergence."""
    look = df.tail(85).reset_index(drop=True)
    m_arr = macd.tail(85).to_numpy(dtype=float)
    h_arr = hist.tail(85).to_numpy(dtype=float)
    highs = look["High"].to_numpy(dtype=float)
    lows = look["Low"].to_numpy(dtype=float)

    ph, pl = pat._pivots(highs, lows, left=3, right=3)
    n = len(look)

    bull_div = False
    bull_note = ""
    if len(pl) >= 2:
        (i1, l1), (i2, l2) = pl[-2], pl[-1]
        if (i2 - i1) >= 5 and (n - 1 - i2) <= 22:
            m1, m2 = m_arr[i1], m_arr[i2]
            hi1, hi2 = h_arr[i1], h_arr[i2]
            # Price made lower/equal low (within 0.35%) while MACD or histogram made higher low
            price_ll = l2 <= l1 * 1.0035
            mom_hl = (m2 > m1) or (hi2 > hi1 and m2 >= m1 * 0.98)
            if price_ll and mom_hl:
                bull_div = True
                bull_note = f"1H Bullish MACD Div (Price {l1:.2f}→{l2:.2f}, MACD {m1:.3f}→{m2:.3f})"

    bear_div = False
    bear_note = ""
    if len(ph) >= 2:
        (i1, h1), (i2, h2) = ph[-2], ph[-1]
        if (i2 - i1) >= 5 and (n - 1 - i2) <= 22:
            m1, m2 = m_arr[i1], m_arr[i2]
            hi1, hi2 = h_arr[i1], h_arr[i2]
            price_hh = h2 >= h1 * 0.9965
            mom_lh = (m2 < m1) or (hi2 < hi1 and m2 <= m1 * 1.02)
            if price_hh and mom_lh:
                bear_div = True
                bear_note = f"1H Bearish MACD Div (Price {h1:.2f}→{h2:.2f}, MACD {m1:.3f}→{m2:.3f})"

    # Also detect fresh MACD crossover in last 3 bars
    macd_cross_up = bool(m_arr[-1] > (m_arr[-1] - h_arr[-1]) and any(h_arr[k] <= 0 for k in (-2, -3)))
    macd_cross_dn = bool(m_arr[-1] < (m_arr[-1] - h_arr[-1]) and any(h_arr[k] >= 0 for k in (-2, -3)))

    return {
        "bull_div": bull_div,
        "bull_note": bull_note,
        "bear_div": bear_div,
        "bear_note": bear_note,
        "cross_up": macd_cross_up,
        "cross_dn": macd_cross_dn,
    }


def analyze_commodity(meta: dict[str, str], df: pd.DataFrame) -> dict[str, Any] | None:
    if df.empty or len(df) < 50:
        return None

    close = df["Close"]
    price = float(close.iloc[-1])
    prev_1h = float(close.iloc[-2])
    chg_1h = (price - prev_1h) / max(1e-6, prev_1h) * 100.0
    prev_24 = float(close.iloc[-24]) if len(close) >= 24 else float(close.iloc[0])
    chg_24h = (price - prev_24) / max(1e-6, prev_24) * 100.0

    ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
    rsi14 = float(n100.compute_rsi(close, 14).iloc[-1])
    atr14 = float(n100.compute_atr(df, 14).iloc[-1])
    macd_s, sig_s, hist_s = compute_macd(close)
    macd_v = float(macd_s.iloc[-1])
    sig_v = float(sig_s.iloc[-1])
    hist_v = float(hist_s.iloc[-1])

    div = detect_macd_divergence(df, macd_s, hist_s)

    # 1H 20-bar Breakout / Breakdown status (prior 20 bars excluding latest 2)
    h20 = float(df["High"].iloc[-22:-2].max())
    l20 = float(df["Low"].iloc[-22:-2].min())
    d_h20 = (price - h20) / max(1e-6, h20) * 100.0
    d_l20 = (price - l20) / max(1e-6, l20) * 100.0

    bo_status = "RANGE"
    if price > h20:
        bo_status = "FRESH BO↑"
    elif -1.5 <= d_h20 <= 0:
        bo_status = "NEAR BO↑"
    elif price < l20:
        bo_status = "FRESH BD↓"
    elif 0 <= d_l20 <= 1.5:
        bo_status = "NEAR BD↓"

    # Reuse exact candlestick & chart pattern detectors on 1H
    cp_bull, cp_bear = pat.detect_candlesticks(df, "1H")
    gp_bull, gp_bear, _ = pat.detect_chart_patterns(df, "1H", is_daily=False)
    bull_pats = gp_bull + cp_bull
    bear_pats = gp_bear + cp_bear

    # Directional scoring
    up_score = 0
    up_score += 3 if div["bull_div"] else 0
    up_score += 2 if bo_status == "FRESH BO↑" else (1 if bo_status == "NEAR BO↑" else 0)
    up_score += 1 if div["cross_up"] else 0
    up_score += min(3, sum(p["pts"] for p in bull_pats))
    up_score += 1 if price > ema20 else 0
    up_score = min(10, up_score)

    dn_score = 0
    dn_score += 3 if div["bear_div"] else 0
    dn_score += 2 if bo_status == "FRESH BD↓" else (1 if bo_status == "NEAR BD↓" else 0)
    dn_score += 1 if div["cross_dn"] else 0
    dn_score += min(3, sum(p["pts"] for p in bear_pats))
    dn_score += 1 if price < ema20 else 0
    dn_score = min(10, dn_score)

    if up_score > dn_score and up_score >= 3:
        bias = "BULLISH"
        side = "buy"
        score = up_score
    elif dn_score > up_score and dn_score >= 3:
        bias = "BEARISH"
        side = "sell"
        score = dn_score
    else:
        bias = "NEUTRAL"
        side = "buy" if up_score >= dn_score else "sell"
        score = max(up_score, dn_score)

    risk = max(atr14 * 1.4, price * 0.006)
    if side == "buy":
        sl = price - risk
        tp1 = price + 1.5 * risk
        tp2 = price + 2.5 * risk
    else:
        sl = price + risk
        tp1 = price - 1.5 * risk
        tp2 = price - 2.5 * risk

    # Format decimals nicely (NG needs 3 decimals, Gold/Silver/Crude 2)
    dec = 3 if meta["symbol"] == "NG" else 2

    reasons: list[str] = []
    if div["bull_div"]:
        reasons.append(div["bull_note"])
    if div["bear_div"]:
        reasons.append(div["bear_note"])
    if bo_status != "RANGE":
        ref_lvl = h20 if "BO" in bo_status else l20
        reasons.append(f"1H {bo_status} (ref {ref_lvl:.{dec}f})")
    if div["cross_up"]:
        reasons.append("Fresh MACD Bull Cross")
    elif div["cross_dn"]:
        reasons.append("Fresh MACD Bear Cross")
    active_pats = bull_pats if side == "buy" else bear_pats
    for p in active_pats[:2]:
        reasons.append(p["note"].replace("₹", ""))
    if not reasons:
        reasons.append(f"Price vs EMA20 ({ema20:.{dec}f}) · Waiting for MACD Div or 20H BO/BD")

    div_label = (
        "Bullish Div" if (div["bull_div"] and not div["bear_div"])
        else "Bearish Div" if (div["bear_div"] and not div["bull_div"])
        else "Both Div" if (div["bull_div"] and div["bear_div"])
        else "None"
    )

    all_pat_names = [f"{p['name']} ({'↑' if side_p=='B' else '↓'})" for side_p, plist in (("B", bull_pats), ("S", bear_pats)) for p in plist]

    spark = [round(float(x), dec) for x in close.tail(30)]
    return {
        "name": meta["name"],
        "symbol": meta["symbol"],
        "yf": meta["yf"],
        "tv": meta["tv"],
        "mcx_hint": meta["mcx_hint"],
        "unit": meta["unit"],
        "decimals": dec,
        "price": round(price, dec),
        "chg_1h": round(chg_1h, 2),
        "chg_24h": round(chg_24h, 2),
        "ema20": round(ema20, dec),
        "ema50": round(ema50, dec),
        "rsi14": round(rsi14, 1),
        "macd": round(macd_v, 4),
        "macd_signal": round(sig_v, 4),
        "macd_hist": round(hist_v, 4),
        "div_label": div_label,
        "bull_div": div["bull_div"],
        "bear_div": div["bear_div"],
        "cross_up": div["cross_up"],
        "cross_dn": div["cross_dn"],
        "bo_status": bo_status,
        "h20": round(h20, dec),
        "l20": round(l20, dec),
        "patterns": all_pat_names[:6],
        "bull_patterns": [p["name"] for p in bull_pats],
        "bear_patterns": [p["name"] for p in bear_pats],
        "bias": bias,
        "side": side,
        "score": int(score),
        "up_score": int(up_score),
        "dn_score": int(dn_score),
        "entry": round(price, dec),
        "sl": round(sl, dec),
        "tp1": round(tp1, dec),
        "tp2": round(tp2, dec),
        "rr": 2.5,
        "reason": " | ".join(reasons),
        "last_bar_ist": df.index[-1].strftime("%d-%b %H:%M IST"),
        "spark": spark,
    }


def run_commodity_scan(save_json: bool = True) -> dict[str, Any]:
    now = datetime.now(IST)
    tickers = [c["yf"] for c in COMMODITIES]
    raw = yf.download(tickers, period="60d", interval="60m", group_by="ticker", auto_adjust=False, progress=False, threads=True)

    items: list[dict[str, Any]] = []
    skipped: list[str] = []
    for meta in COMMODITIES:
        df = _extract_df(raw, meta["yf"])
        res = analyze_commodity(meta, df)
        if res is None:
            skipped.append(meta["name"])
        else:
            items.append(res)

    payload: dict[str, Any] = {
        "generated_at": now.strftime("%d-%b-%Y %H:%M:%S IST"),
        "timeframe": "1H",
        "data_source": "yfinance (COMEX / NYMEX 1H Futures)",
        "items": items,
        "skipped": skipped,
    }
    if save_json:
        OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    p = run_commodity_scan(save_json=True)
    print(f"=== COMMODITY 1H SCAN (MACD Div + BO/BD + Patterns) — {p['generated_at']} ===")
    for r in p["items"]:
        dec = r["decimals"]
        print(
            f"  {r['name']:12s} ({r['yf']}) | {r['price']:.{dec}f} {r['unit']:7s} | 24H {r['chg_24h']:+5.2f}% | "
            f"Bias {r['bias']:7s} ({r['score']}/10) | Div: {r['div_label']:11s} | {r['bo_status']:9s} | "
            f"RSI {r['rsi14']:4.1f} | Pats: {', '.join(r['patterns']) or 'None'}"
        )
        print(f"     Reason: {r['reason']}")
        print(f"     Plan: Entry {r['entry']:.{dec}f} | SL {r['sl']:.{dec}f} | TP1 {r['tp1']:.{dec}f} | TP2 {r['tp2']:.{dec}f} (1:2.50)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
