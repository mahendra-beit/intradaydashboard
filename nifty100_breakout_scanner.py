#!/usr/bin/env python3
"""
NIFTY 100 (NIFTY 50 + NIFTY Next 50) Monthly / Positional Breakout & Pre-Move Scanner.

Detects institutional price reactions BEFORE and JUST AFTER major 15-30+ day / rollover moves:
  1. Bottom -> Top Accumulation / Reversal (early long off base with higher low + volume shift)
  2. Near Breakout / Tight Coil (VCP / ATR contraction within 0-3.5% of 60D/52W High)
  3. Recent Breakout (fresh 1-5 day close above 60D High, not overextended, volume backed)
  4. Top -> Bottom Distribution / Reversal (lower high / failed high sweep + selling volume)
  5. Near Breakdown / Recent Breakdown (tight coil near 60D Low or fresh 1-5 day break below)

Saves:
  - nifty100_breakout_data.json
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

warnings.simplefilter("ignore")

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
OUT_JSON = BASE_DIR / "nifty100_breakout_data.json"

# NIFTY 50 + NIFTY Next 50 liquid NSE tickers (Yahoo Finance .NS format)
NIFTY_100: list[tuple[str, str]] = [
    # NIFTY 50 core
    ("ADANIENT", "Infra"), ("ADANIPORTS", "Infra"), ("APOLLOHOSP", "Pharma"), ("ASIANPAINT", "Consumer"),
    ("AXISBANK", "Banks"), ("BAJAJ-AUTO", "Auto"), ("BAJFINANCE", "NBFC"), ("BAJAJFINSV", "NBFC"),
    ("BEL", "Defence"), ("BHARTIARTL", "Telecom"), ("BPCL", "Energy"), ("BRITANNIA", "FMCG"),
    ("CIPLA", "Pharma"), ("COALINDIA", "Metals"), ("DRREDDY", "Pharma"), ("EICHERMOT", "Auto"),
    ("GRASIM", "Cement"), ("HCLTECH", "IT"), ("HDFCBANK", "Banks"), ("HDFCLIFE", "Insurance"),
    ("HEROMOTOCO", "Auto"), ("HINDALCO", "Metals"), ("HINDUNILVR", "FMCG"), ("ICICIBANK", "Banks"),
    ("INDUSINDBK", "Banks"), ("INFY", "IT"), ("ITC", "FMCG"), ("JSWSTEEL", "Metals"),
    ("KOTAKBANK", "Banks"), ("LT", "Infra"), ("M&M", "Auto"), ("MARUTI", "Auto"),
    ("NESTLEIND", "FMCG"), ("NTPC", "Power"), ("ONGC", "Energy"), ("POWERGRID", "Power"),
    ("RELIANCE", "Energy"), ("SBILIFE", "Insurance"), ("SBIN", "Banks"), ("SHRIRAMFIN", "NBFC"),
    ("SUNPHARMA", "Pharma"), ("TATACONSUM", "FMCG"), ("TATASTEEL", "Metals"), ("TCS", "IT"),
    ("TECHM", "IT"), ("TITAN", "Consumer"), ("TRENT", "Retail"), ("ULTRACEMCO", "Cement"),
    ("WIPRO", "IT"), ("ETERNAL", "Internet"),
    # NIFTY Next 50 / liquid large-mid leaders
    ("ABB", "Capital"), ("ADANIENSOL", "Power"), ("ADANIGREEN", "Power"), ("ADANIPOWER", "Power"),
    ("ATGL", "Energy"), ("AMBUJACEM", "Cement"), ("BAJAJHLDNG", "NBFC"), ("BANKBARODA", "Banks"),
    ("BOSCHLTD", "Auto"), ("CANBK", "Banks"), ("CGPOWER", "Capital"), ("CHOLAFIN", "NBFC"),
    ("COLPAL", "FMCG"), ("DABUR", "FMCG"), ("DIVISLAB", "Pharma"), ("DLF", "Realty"),
    ("DMART", "Retail"), ("GAIL", "Energy"), ("GODREJCP", "FMCG"), ("HAL", "Defence"),
    ("HAVELLS", "Consumer"), ("HYUNDAI", "Auto"), ("ICICIGI", "Insurance"), ("ICICIPRULI", "Insurance"),
    ("INDHOTEL", "Hotels"), ("INDIGO", "Aviation"), ("IOC", "Energy"), ("IRCTC", "Travel"),
    ("IRFC", "NBFC"), ("JINDALSTEL", "Metals"), ("JIOFIN", "NBFC"), ("JSWENERGY", "Power"),
    ("LICI", "Insurance"), ("LODHA", "Realty"), ("LTIM", "IT"), ("MAZDOCK", "Defence"),
    ("MOTHERSON", "Auto"), ("NAUKRI", "Internet"), ("PFC", "NBFC"), ("PIDILITIND", "Chemicals"),
    ("PNB", "Banks"), ("RECLTD", "NBFC"), ("SHREECEM", "Cement"), ("SIEMENS", "Capital"),
    ("TATAPOWER", "Power"), ("TORNTPHARM", "Pharma"), ("TVSMOTOR", "Auto"), ("UNITDSPR", "FMCG"),
    ("VBL", "FMCG"), ("VEDL", "Metals"), ("ZYDUSLIFE", "Pharma"), ("MAXHEALTH", "Healthcare"),
    ("PERSISTENT", "IT"), ("COFORGE", "IT"), ("CUMMINSIND", "Capital"), ("POLYCAB", "Capital"),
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
    out.index = pd.to_datetime(out.index).tz_localize(None)
    return out.sort_index()


def compute_atr(df: pd.DataFrame, period: int) -> pd.Series:
    pc = df["Close"].shift(1)
    tr = pd.concat(
        [(df["High"] - df["Low"]).abs(), (df["High"] - pc).abs(), (df["Low"] - pc).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / period, min_periods=1, adjust=False).mean()


def compute_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)


def analyze_stock(symbol: str, sector: str, df: pd.DataFrame, nifty_ret20: float, nifty_ret60: float) -> dict[str, Any] | None:
    if df is None or len(df) < 120:
        return None

    c = df["Close"]
    h = df["High"]
    l = df["Low"]
    o = df["Open"]
    v = df["Volume"].fillna(0.0)

    price = float(c.iloc[-1])
    if price <= 0 or math.isnan(price):
        return None
    prev_c = float(c.iloc[-2])
    chg1d = (price - prev_c) / prev_c * 100.0
    ret20 = (price - float(c.iloc[-21])) / float(c.iloc[-21]) * 100.0
    ret60 = (price - float(c.iloc[-61])) / float(c.iloc[-61]) * 100.0
    rs20 = ret20 - nifty_ret20
    rs60 = ret60 - nifty_ret60

    ema20 = float(c.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(c.ewm(span=50, adjust=False).mean().iloc[-1])
    ema200 = float(c.ewm(span=200, adjust=False).mean().iloc[-1]) if len(c) >= 180 else float(c.mean())
    rsi = float(compute_rsi(c, 14).iloc[-1])

    atr10 = float(compute_atr(df, 10).iloc[-1])
    atr50 = float(compute_atr(df, 50).iloc[-1])
    atr_ratio = (atr10 / atr50) if atr50 > 0 else 1.0  # < 0.85 => tight coil / squeeze!

    # Reference highs/lows (prior 60D excluding latest 5D to detect fresh breakouts cleanly)
    h60_prior = float(h.iloc[-66:-6].max()) if len(h) >= 66 else float(h.iloc[-60:-1].max())
    l60_prior = float(l.iloc[-66:-6].min()) if len(l) >= 66 else float(l.iloc[-60:-1].min())
    h60_cur = float(h.iloc[-60:-1].max())
    l60_cur = float(l.iloc[-60:-1].min())
    h20 = float(h.iloc[-21:-1].max())
    l20 = float(l.iloc[-21:-1].min())
    wk52_h = float(h.tail(252).max())
    wk52_l = float(l.tail(252).min())

    dist_60h_pct = (price - h60_cur) / h60_cur * 100.0
    dist_60l_pct = (price - l60_cur) / l60_cur * 100.0
    dist_52h_pct = (price - wk52_h) / wk52_h * 100.0
    dist_52l_pct = (price - wk52_l) / wk52_l * 100.0
    range20_pct = (h20 - l20) / l20 * 100.0 if l20 > 0 else 99.0

    # Volume reaction metrics (smart money footprint BEFORE the move)
    vol20 = float(v.iloc[-25:-5].mean()) if len(v) >= 25 else float(v.tail(20).mean())
    vol5 = float(v.tail(5).mean())
    vol1 = float(v.iloc[-1])
    rvol5 = (vol5 / vol20) if vol20 > 0 else 1.0
    rvol1 = (vol1 / vol20) if vol20 > 0 else 1.0

    last15 = df.tail(15)
    up_vol = float(last15.loc[last15["Close"] >= last15["Open"], "Volume"].sum())
    dn_vol = float(last15.loc[last15["Close"] < last15["Open"], "Volume"].sum())
    up_dn_ratio = (up_vol / dn_vol) if dn_vol > 0 else 2.0

    # Detect recent 60D breakout / breakdown in last 5 sessions
    recent5_c = c.tail(5).to_numpy(dtype=float)
    fresh_bo_up = bool(price > h60_prior and c.iloc[-6] <= h60_prior and dist_60h_pct >= -1.0 and (price - h60_prior) / h60_prior * 100.0 <= 6.5)
    fresh_bo_dn = bool(price < l60_prior and c.iloc[-6] >= l60_prior and dist_60l_pct <= 1.0 and (l60_prior - price) / l60_prior * 100.0 <= 6.5)

    bo_up_days = next((5 - i for i, val in enumerate(recent5_c) if val > h60_prior), None) if fresh_bo_up else None
    bo_dn_days = next((5 - i for i, val in enumerate(recent5_c) if val < l60_prior), None) if fresh_bo_dn else None

    # Early Bottom -> Top (base + higher low + EMA20 reclaim + accumulation)
    low_prev30 = float(l.iloc[-60:-25].min())
    low_rec25 = float(l.iloc[-25:].min())
    higher_low = low_rec25 > low_prev30 * 1.01
    reclaim_ema20 = price > ema20 and float(c.iloc[-6:-1].min()) <= ema20 * 1.01
    bottom_to_top = (
        dist_52h_pct <= -12.0
        and dist_52l_pct <= 28.0
        and higher_low
        and reclaim_ema20
        and price > float(h.iloc[-11:-1].max()) * 0.985
    )

    # Early Top -> Bottom (near high + lower high + EMA20 lost + distribution)
    high_prev30 = float(h.iloc[-60:-25].max())
    high_rec25 = float(h.iloc[-25:].max())
    lower_high = high_rec25 < high_prev30 * 0.99
    lost_ema20 = price < ema20 and float(c.iloc[-6:-1].max()) >= ema20 * 0.99
    top_to_bottom = (
        dist_52h_pct >= -18.0
        and lower_high
        and lost_ema20
        and price < float(l.iloc[-11:-1].min()) * 1.015
    )

    # Tight coil near breakout/breakdown (pre-move reaction!)
    is_tight_coil = (atr_ratio <= 0.92) or (range20_pct <= 10.5)
    near_bo_up = (-3.8 <= dist_60h_pct <= 0.5) and is_tight_coil and price >= ema20 * 0.99
    near_bo_dn = (-0.5 <= dist_60l_pct <= 3.8) and is_tight_coil and price <= ema20 * 1.01

    # Compute Swing Scores for each bucket
    tags_long: list[str] = []
    tags_short: list[str] = []
    if atr_ratio <= 0.85:
        tags_long.append(f"ATR Coil {atr_ratio:.2f}")
        tags_short.append(f"ATR Coil {atr_ratio:.2f}")
    if up_dn_ratio >= 1.30:
        tags_long.append(f"Accum Vol {up_dn_ratio:.2f}x")
    if up_dn_ratio <= 0.78:
        tags_short.append(f"Distrib Vol {up_dn_ratio:.2f}x")
    if rvol5 >= 1.20 or rvol1 >= 1.40:
        t = f"RVOL {max(rvol5, rvol1):.2f}x"
        tags_long.append(t)
        tags_short.append(t)
    if higher_low:
        tags_long.append("Higher Low")
    if lower_high:
        tags_short.append("Lower High")
    if price > ema20 > ema50:
        tags_long.append("EMA20>50")
    if price < ema20 < ema50:
        tags_short.append("EMA20<50")
    if rs20 >= 2.5:
        tags_long.append(f"RS20 {rs20:+.1f}%")
    if rs20 <= -2.5:
        tags_short.append(f"RS20 {rs20:+.1f}%")

    # Long trade plan (15-30 day carry)
    l_sl_raw = min(l20, ema50 * 0.985) if price > ema50 else low_rec25 * 0.99
    l_risk = max(price * 0.03, min(price * 0.08, price - l_sl_raw))
    l_sl = round(price - l_risk, 2)
    l_tp1 = round(price + 1.5 * l_risk, 2)
    l_tp2 = round(max(wk52_h, price + 2.5 * l_risk) if dist_52h_pct < -10 else price + 2.5 * l_risk, 2)
    l_rr = round((l_tp2 - price) / l_risk, 2)

    # Short trade plan (15-30 day futures carry)
    s_sl_raw = max(h20, ema50 * 1.015) if price < ema50 else high_rec25 * 1.01
    s_risk = max(price * 0.03, min(price * 0.08, s_sl_raw - price))
    s_sl = round(price + s_risk, 2)
    s_tp1 = round(price - 1.5 * s_risk, 2)
    s_tp2 = round(min(wk52_l, price - 2.5 * s_risk) if dist_52l_pct > 10 else price - 2.5 * s_risk, 2)
    s_rr = round((price - s_tp2) / s_risk, 2)

    # Conviction scoring per setup bucket (0..10)
    def score_common_bull() -> int:
        sc = 0
        sc += 2 if atr_ratio <= 0.85 else (1 if atr_ratio <= 0.98 else 0)
        sc += 2 if up_dn_ratio >= 1.35 else (1 if up_dn_ratio >= 1.10 else 0)
        sc += 2 if rs20 >= 3.0 else (1 if rs20 >= 0.0 else 0)
        sc += 1 if (rvol5 >= 1.15 or rvol1 >= 1.35) else 0
        sc += 1 if rsi >= 48 and rsi <= 72 else 0
        return sc

    def score_common_bear() -> int:
        sc = 0
        sc += 2 if atr_ratio <= 0.85 else (1 if atr_ratio <= 0.98 else 0)
        sc += 2 if up_dn_ratio <= 0.72 else (1 if up_dn_ratio <= 0.92 else 0)
        sc += 2 if rs20 <= -3.0 else (1 if rs20 <= 0.0 else 0)
        sc += 1 if (rvol5 >= 1.15 or rvol1 >= 1.35) else 0
        sc += 1 if rsi >= 28 and rsi <= 52 else 0
        return sc

    bo_up_score = min(10, score_common_bull() + (2 if fresh_bo_up else (1 if near_bo_up else 0)))
    bo_dn_score = min(10, score_common_bear() + (2 if fresh_bo_dn else (1 if near_bo_dn else 0)))
    b2t_score = min(10, score_common_bull() + (2 if bottom_to_top else 0))
    t2b_score = min(10, score_common_bear() + (2 if top_to_bottom else 0))

    return {
        "symbol": symbol,
        "sector": sector,
        "price": round(price, 2),
        "chg1d": round(chg1d, 2),
        "ret20": round(ret20, 2),
        "ret60": round(ret60, 2),
        "rs20": round(rs20, 2),
        "rs60": round(rs60, 2),
        "ema20": round(ema20, 2),
        "ema50": round(ema50, 2),
        "ema200": round(ema200, 2),
        "rsi14": round(rsi, 1),
        "atr_ratio": round(atr_ratio, 2),
        "range20_pct": round(range20_pct, 1),
        "rvol5": round(rvol5, 2),
        "rvol1": round(rvol1, 2),
        "up_dn_vol": round(up_dn_ratio, 2),
        "dist_60h_pct": round(dist_60h_pct, 2),
        "dist_60l_pct": round(dist_60l_pct, 2),
        "dist_52h_pct": round(dist_52h_pct, 1),
        "dist_52l_pct": round(dist_52l_pct, 1),
        "h60_prior": round(h60_prior, 2),
        "l60_prior": round(l60_prior, 2),
        "wk52_h": round(wk52_h, 2),
        "wk52_l": round(wk52_l, 2),
        "flags": {
            "fresh_bo_up": fresh_bo_up,
            "bo_up_days": bo_up_days,
            "near_bo_up": near_bo_up,
            "bottom_to_top": bottom_to_top,
            "fresh_bo_dn": fresh_bo_dn,
            "bo_dn_days": bo_dn_days,
            "near_bo_dn": near_bo_dn,
            "top_to_bottom": top_to_bottom,
        },
        "scores": {
            "bo_up": bo_up_score,
            "b2t": b2t_score,
            "bo_dn": bo_dn_score,
            "t2b": t2b_score,
        },
        "long_plan": {"entry": round(price, 2), "sl": l_sl, "tp1": l_tp1, "tp2": l_tp2, "rr": l_rr},
        "short_plan": {"entry": round(price, 2), "sl": s_sl, "tp1": s_tp1, "tp2": s_tp2, "rr": s_rr},
        "tags_long": tags_long,
        "tags_short": tags_short,
        "last_date": df.index[-1].strftime("%d-%b-%Y"),
    }


def run_nifty100_scan(save_json: bool = True) -> dict[str, Any]:
    now = datetime.now(IST)
    tickers = ["^NSEI"] + [f"{s}.NS" for s, _ in NIFTY_100]
    raw = yf.download(tickers, period="14mo", interval="1d", group_by="ticker", auto_adjust=False, progress=False, threads=True)

    ndf = _extract_df(raw, "^NSEI")
    nifty_ret20 = 0.0
    nifty_ret60 = 0.0
    nifty_price = 0.0
    if not ndf.empty and len(ndf) >= 61:
        nc = ndf["Close"]
        nifty_price = float(nc.iloc[-1])
        nifty_ret20 = (nifty_price - float(nc.iloc[-21])) / float(nc.iloc[-21]) * 100.0
        nifty_ret60 = (nifty_price - float(nc.iloc[-61])) / float(nc.iloc[-61]) * 100.0

    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    for sym, sec in NIFTY_100:
        df = _extract_df(raw, f"{sym}.NS")
        res = analyze_stock(sym, sec, df, nifty_ret20, nifty_ret60)
        if res is None:
            skipped.append(sym)
        else:
            rows.append(res)

    recent_bo_up = sorted([r for r in rows if r["flags"]["fresh_bo_up"]], key=lambda x: (x["scores"]["bo_up"], x["up_dn_vol"], x["rs20"]), reverse=True)[:8]
    near_bo_up = sorted([r for r in rows if r["flags"]["near_bo_up"] and not r["flags"]["fresh_bo_up"]], key=lambda x: (x["scores"]["bo_up"], -x["atr_ratio"], x["up_dn_vol"]), reverse=True)[:8]
    bottom_to_top = sorted([r for r in rows if r["flags"]["bottom_to_top"]], key=lambda x: (x["scores"]["b2t"], x["up_dn_vol"], x["rs20"]), reverse=True)[:8]
    top_to_bottom = sorted([r for r in rows if r["flags"]["top_to_bottom"]], key=lambda x: (x["scores"]["t2b"], -x["up_dn_vol"], -x["rs20"]), reverse=True)[:8]
    recent_bo_dn = sorted([r for r in rows if r["flags"]["fresh_bo_dn"]], key=lambda x: (x["scores"]["bo_dn"], -x["up_dn_vol"], -x["rs20"]), reverse=True)[:8]
    near_bo_dn = sorted([r for r in rows if r["flags"]["near_bo_dn"] and not r["flags"]["fresh_bo_dn"]], key=lambda x: (x["scores"]["bo_dn"], -x["atr_ratio"], -x["up_dn_vol"]), reverse=True)[:8]

    payload: dict[str, Any] = {
        "generated_at": now.strftime("%d-%b-%Y %H:%M IST"),
        "nifty": {"price": round(nifty_price, 2), "ret20": round(nifty_ret20, 2), "ret60": round(nifty_ret60, 2)},
        "analyzed": len(rows),
        "skipped": skipped,
        "recent_breakout_up": recent_bo_up,
        "near_breakout_up": near_bo_up,
        "bottom_to_top": bottom_to_top,
        "top_to_bottom": top_to_bottom,
        "recent_breakdown_dn": recent_bo_dn,
        "near_breakdown_dn": near_bo_dn,
        "all_stocks": rows,
    }
    if save_json:
        OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    payload = run_nifty100_scan(save_json=True)
    nifty_price = payload["nifty"]["price"]
    nifty_ret20 = payload["nifty"]["ret20"]
    nifty_ret60 = payload["nifty"]["ret60"]
    rows = payload["all_stocks"]
    skipped = payload["skipped"]
    recent_bo_up = payload["recent_breakout_up"]
    near_bo_up = payload["near_breakout_up"]
    bottom_to_top = payload["bottom_to_top"]
    top_to_bottom = payload["top_to_bottom"]
    recent_bo_dn = payload["recent_breakdown_dn"]
    near_bo_dn = payload["near_breakdown_dn"]

    def dump(title: str, items: list[dict[str, Any]], plan_key: str, score_key: str) -> None:
        print(f"\n=== {title} ({len(items)}) ===")
        for i, r in enumerate(items[:6], 1):
            p = r[plan_key]
            print(
                f"  {i}. {r['symbol']:11s} ({r['sector']:9s}) Sc {r['scores'][score_key]:2d}/10 | "
                f"LTP {r['price']:9.2f} | 60H {r['dist_60h_pct']:+5.1f}% 60L {r['dist_60l_pct']:+5.1f}% | "
                f"ATRr {r['atr_ratio']:.2f} Up/Dn {r['up_dn_vol']:.2f}x RS20 {r['rs20']:+5.1f}% | "
                f"SL {p['sl']:9.2f} TP1 {p['tp1']:9.2f} TP2 {p['tp2']:9.2f} 1:{p['rr']:.2f} | Last {r['last_date']}"
            )

    print(f"NIFTY 100 SCAN ({payload['generated_at']}) | Analyzed: {len(rows)} | Skipped: {len(skipped)}")
    print(f"NIFTY Benchmark: {nifty_price:.2f} | 20D: {nifty_ret20:+.2f}% | 60D: {nifty_ret60:+.2f}%")
    dump("RECENT 60D BREAKOUT (FRESH LONG CARRY)", recent_bo_up, "long_plan", "bo_up")
    dump("NEAR BREAKOUT / TIGHT COIL (PRE-MOVE LONG)", near_bo_up, "long_plan", "bo_up")
    dump("BOTTOM -> TOP REVERSAL (ACCUMULATION LONG)", bottom_to_top, "long_plan", "b2t")
    dump("TOP -> BOTTOM REVERSAL (DISTRIBUTION SHORT)", top_to_bottom, "short_plan", "t2b")
    dump("RECENT 60D BREAKDOWN (FRESH SHORT CARRY)", recent_bo_dn, "short_plan", "bo_dn")
    dump("NEAR BREAKDOWN / TIGHT COIL (PRE-MOVE SHORT)", near_bo_dn, "short_plan", "bo_dn")
    if skipped:
        print(f"\nSkipped tickers: {', '.join(skipped)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
