#!/usr/bin/env python3
"""
NIFTY 100 Weekly / Monthly Breakout & Breakdown Scanner (Multi-Month Carry).

Detects big-picture institutional breakouts & breakdowns across NIFTY 50 + Next 50:
  - Weekly (1W): Fresh/Near 26W & 52W High Breakout or Low Breakdown + Weekly EMA20/EMA50
  - Monthly (1M): Fresh/Near 6M, 12M & 24M High/Low + Multi-Year ATH Breakout/Near ATH
  - Pre-move compression (tight 4-week range), Weekly/Monthly RVOL, and Weekly RSI(14)

Output cleanly split (no single mixed table):
  - Tier 1: High-Probability Top 10 UP (BO) & Top 10 DOWN (BD)
  - Tier 2: Other UP Possibilities & Other DOWN Possibilities

Saves: htf_bo_data.json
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

warnings.simplefilter("ignore")

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
OUT_JSON = BASE_DIR / "htf_bo_data.json"


def _extract(raw: pd.DataFrame, ticker: str) -> pd.DataFrame:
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


def analyze_htf_bo(symbol: str, sector: str, df_w: pd.DataFrame, df_m: pd.DataFrame, nifty_ret3m: float) -> dict[str, Any] | None:
    if df_w.empty or df_m.empty or len(df_w) < 35 or len(df_m) < 15:
        return None

    cw = df_w["Close"]
    hw = df_w["High"]
    lw = df_w["Low"]
    vw = df_w["Volume"].fillna(0.0)

    cm = df_m["Close"]
    hm = df_m["High"]
    lm = df_m["Low"]
    vm = df_m["Volume"].fillna(0.0)

    price = float(cw.iloc[-1])
    if price <= 0 or math.isnan(price):
        return None
    prev_w = float(cw.iloc[-2]) if len(cw) >= 2 else price
    chg_w = (price - prev_w) / prev_w * 100.0
    ret3m = (price - float(cw.iloc[-13])) / float(cw.iloc[-13]) * 100.0 if len(cw) >= 13 else 0.0
    rs3m = ret3m - nifty_ret3m

    ema20w = float(cw.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50w = float(cw.ewm(span=50, adjust=False).mean().iloc[-1]) if len(cw) >= 50 else float(cw.mean())
    rsi_w = float(n100.compute_rsi(cw, 14).iloc[-1])

    # Weekly reference highs/lows (prior window excluding last 2 weeks)
    w26_h = float(hw.iloc[-28:-2].max()) if len(hw) >= 28 else float(hw.iloc[:-1].max())
    w26_l = float(lw.iloc[-28:-2].min()) if len(lw) >= 28 else float(lw.iloc[:-1].min())
    w52_h = float(hw.iloc[-54:-2].max()) if len(hw) >= 54 else float(hw.iloc[:-1].max())
    w52_l = float(lw.iloc[-54:-2].min()) if len(lw) >= 54 else float(lw.iloc[:-1].min())

    # Monthly reference highs/lows (prior window excluding current month)
    m6_h = float(hm.iloc[-7:-1].max()) if len(hm) >= 7 else float(hm.iloc[:-1].max())
    m6_l = float(lm.iloc[-7:-1].min()) if len(lm) >= 7 else float(lm.iloc[:-1].min())
    m12_h = float(hm.iloc[-13:-1].max()) if len(hm) >= 13 else float(hm.iloc[:-1].max())
    m12_l = float(lm.iloc[-13:-1].min()) if len(lm) >= 13 else float(lm.iloc[:-1].min())
    ath = float(hm.iloc[:-1].max())

    # Tight 4-week range coil
    w4_rng = (float(hw.tail(4).max()) - float(lw.tail(4).min())) / max(1e-6, float(lw.tail(4).min())) * 100.0
    tight_w = w4_rng <= 10.0

    # Weekly & Monthly relative volume
    w_vol_avg = float(vw.iloc[-14:-2].mean()) if len(vw) >= 14 else float(vw.tail(10).mean())
    w_rvol = (float(vw.tail(2).mean()) / w_vol_avg) if w_vol_avg > 0 else 1.0
    m_vol_avg = float(vm.iloc[-13:-1].mean()) if len(vm) >= 13 else float(vm.tail(10).mean())
    m_rvol = (float(vm.iloc[-1]) / m_vol_avg) if m_vol_avg > 0 else 1.0

    def pct_from(level: float) -> float:
        return (price - level) / max(1e-6, level) * 100.0

    d_w26h, d_w26l = pct_from(w26_h), pct_from(w26_l)
    d_w52h, d_w52l = pct_from(w52_h), pct_from(w52_l)
    d_m6h, d_m6l = pct_from(m6_h), pct_from(m6_l)
    d_m12h, d_m12l = pct_from(m12_h), pct_from(m12_l)
    d_ath = pct_from(ath)

    up_tags: list[str] = []
    up_notes: list[str] = []
    up_pts = 0

    if 0 < d_ath <= 12.0:
        up_tags.append("ATH BO"); up_notes.append(f"Fresh ATH breakout above ₹{ath:,.1f} (+{d_ath:.1f}%)"); up_pts += 3
    elif -5.0 <= d_ath <= 0:
        up_tags.append("Near ATH"); up_notes.append(f"{abs(d_ath):.1f}% below ATH ₹{ath:,.1f}"); up_pts += 2

    if 0 < d_m12h <= 10.0:
        up_tags.append("12M BO"); up_notes.append(f"Monthly 12M BO above ₹{m12_h:,.1f}"); up_pts += 3
    elif -5.0 <= d_m12h <= 0:
        up_tags.append("Near 12M BO"); up_notes.append(f"{abs(d_m12h):.1f}% below 12M high ₹{m12_h:,.1f}"); up_pts += 2
    elif 0 < d_m6h <= 8.0:
        up_tags.append("6M BO"); up_notes.append(f"Monthly 6M BO above ₹{m6_h:,.1f}"); up_pts += 2
    elif -4.5 <= d_m6h <= 0:
        up_tags.append("Near 6M BO"); up_notes.append(f"{abs(d_m6h):.1f}% below 6M high ₹{m6_h:,.1f}"); up_pts += 1

    if 0 < d_w52h <= 8.0:
        up_tags.append("52W BO"); up_notes.append(f"Weekly 52W BO above ₹{w52_h:,.1f}"); up_pts += 2
    elif -4.0 <= d_w52h <= 0:
        up_tags.append("Near 52W BO"); up_notes.append(f"{abs(d_w52h):.1f}% below 52W high ₹{w52_h:,.1f}"); up_pts += 2
    elif 0 < d_w26h <= 7.0:
        up_tags.append("26W BO"); up_notes.append(f"Weekly 26W BO above ₹{w26_h:,.1f}"); up_pts += 2
    elif -3.8 <= d_w26h <= 0:
        up_tags.append("Near 26W BO"); up_notes.append(f"{abs(d_w26h):.1f}% below 26W high ₹{w26_h:,.1f}"); up_pts += 1

    dn_tags: list[str] = []
    dn_notes: list[str] = []
    dn_pts = 0

    if -10.0 <= d_m12l < 0:
        dn_tags.append("12M BD"); dn_notes.append(f"Monthly 12M BD below ₹{m12_l:,.1f} ({d_m12l:.1f}%)"); dn_pts += 3
    elif 0 <= d_m12l <= 5.0:
        dn_tags.append("Near 12M BD"); dn_notes.append(f"{abs(d_m12l):.1f}% above 12M low ₹{m12_l:,.1f}"); dn_pts += 2
    elif -8.0 <= d_m6l < 0:
        dn_tags.append("6M BD"); dn_notes.append(f"Monthly 6M BD below ₹{m6_l:,.1f} ({d_m6l:.1f}%)"); dn_pts += 2
    elif 0 <= d_m6l <= 4.5:
        dn_tags.append("Near 6M BD"); dn_notes.append(f"{abs(d_m6l):.1f}% above 6M low ₹{m6_l:,.1f}"); dn_pts += 1

    if -8.0 <= d_w52l < 0:
        dn_tags.append("52W BD"); dn_notes.append(f"Weekly 52W BD below ₹{w52_l:,.1f}"); dn_pts += 2
    elif 0 <= d_w52l <= 4.0:
        dn_tags.append("Near 52W BD"); dn_notes.append(f"{abs(d_w52l):.1f}% above 52W low ₹{w52_l:,.1f}"); dn_pts += 2
    elif -7.0 <= d_w26l < 0:
        dn_tags.append("26W BD"); dn_notes.append(f"Weekly 26W BD below ₹{w26_l:,.1f}"); dn_pts += 2
    elif 0 <= d_w26l <= 3.8:
        dn_tags.append("Near 26W BD"); dn_notes.append(f"{abs(d_w26l):.1f}% above 26W low ₹{w26_l:,.1f}"); dn_pts += 1

    # Trend + vol + tightness confluence
    up_bonus = 0
    if price > ema20w > ema50w:
        up_bonus += 1; up_tags.append("W-EMA20>50")
    if tight_w:
        up_bonus += 1; up_tags.append(f"4W Coil {w4_rng:.1f}%")
    if w_rvol >= 1.2 or m_rvol >= 1.15:
        up_bonus += 1; up_tags.append(f"Vol {max(w_rvol, m_rvol):.2f}×")
    if rs3m >= 4.0:
        up_bonus += 1; up_notes.append(f"RS3M {rs3m:+.1f}%")

    dn_bonus = 0
    if price < ema20w < ema50w:
        dn_bonus += 1; dn_tags.append("W-EMA20<50")
    if tight_w:
        dn_bonus += 1; dn_tags.append(f"4W Coil {w4_rng:.1f}%")
    if w_rvol >= 1.2 or m_rvol >= 1.15:
        dn_bonus += 1; dn_tags.append(f"Vol {max(w_rvol, m_rvol):.2f}×")
    if rs3m <= -4.0:
        dn_bonus += 1; dn_notes.append(f"RS3M {rs3m:+.1f}%")

    up_score = min(10, up_pts + up_bonus) if up_pts > 0 else 0
    dn_score = min(10, dn_pts + dn_bonus) if dn_pts > 0 else 0

    # Positional / Monthly carry SL (4% - 12%)
    w6_low = float(lw.tail(6).min())
    w6_high = float(hw.tail(6).max())
    l_risk = max(price * 0.04, min(price * 0.12, price - min(w6_low, ema20w * 0.98)))
    s_risk = max(price * 0.04, min(price * 0.12, max(w6_high, ema20w * 1.02) - price))

    return {
        "symbol": symbol,
        "sector": sector,
        "price": round(price, 2),
        "chg_w": round(chg_w, 2),
        "ret3m": round(ret3m, 2),
        "rs3m": round(rs3m, 2),
        "rsi_w": round(rsi_w, 1),
        "ema20w": round(ema20w, 2),
        "ema50w": round(ema50w, 2),
        "w4_rng": round(w4_rng, 1),
        "w_rvol": round(w_rvol, 2),
        "m_rvol": round(m_rvol, 2),
        "d_w52h": round(d_w52h, 1),
        "d_w52l": round(d_w52l, 1),
        "d_m12h": round(d_m12h, 1),
        "d_m12l": round(d_m12l, 1),
        "d_ath": round(d_ath, 1),
        "last_date": df_w.index[-1].strftime("%d-%b-%Y"),
        "up": {
            "score": int(up_score),
            "tags": up_tags[:5],
            "reason": " | ".join(up_notes[:4]) or "Developing weekly/monthly base",
            "entry": round(price, 2),
            "sl": round(price - l_risk, 2),
            "tp1": round(price + 1.5 * l_risk, 2),
            "tp2": round(price + 2.5 * l_risk, 2),
            "rr": 2.5,
        },
        "down": {
            "score": int(dn_score),
            "tags": dn_tags[:5],
            "reason": " | ".join(dn_notes[:4]) or "Weak weekly/monthly structure",
            "entry": round(price, 2),
            "sl": round(price + s_risk, 2),
            "tp1": round(price - 1.5 * s_risk, 2),
            "tp2": round(price - 2.5 * s_risk, 2),
            "rr": 2.5,
        },
    }


def run_htf_bo_scan(save_json: bool = True) -> dict[str, Any]:
    now = datetime.now(IST)
    tickers = ["^NSEI"] + [f"{s}.NS" for s, _ in n100.NIFTY_100]
    raw_w = yf.download(tickers, period="3y", interval="1wk", group_by="ticker", auto_adjust=False, progress=False, threads=True)
    raw_m = yf.download(tickers, period="10y", interval="1mo", group_by="ticker", auto_adjust=False, progress=False, threads=True)

    ndf = _extract(raw_w, "^NSEI")
    nifty_ret3m = 0.0
    nifty_price = 0.0
    if not ndf.empty and len(ndf) >= 13:
        nifty_price = float(ndf["Close"].iloc[-1])
        nifty_ret3m = (nifty_price - float(ndf["Close"].iloc[-13])) / float(ndf["Close"].iloc[-13]) * 100.0

    up_list: list[dict[str, Any]] = []
    dn_list: list[dict[str, Any]] = []
    skipped: list[str] = []

    for sym, sec in n100.NIFTY_100:
        t = f"{sym}.NS"
        dfw = _extract(raw_w, t)
        dfm = _extract(raw_m, t)
        res = analyze_htf_bo(sym, sec, dfw, dfm, nifty_ret3m)
        if res is None:
            skipped.append(sym)
            continue
        if res["up"]["score"] > 0 and res["up"]["score"] >= res["down"]["score"]:
            up_list.append(res)
        if res["down"]["score"] > 0 and res["down"]["score"] >= res["up"]["score"]:
            dn_list.append(res)

    up_sorted = sorted(up_list, key=lambda x: (x["up"]["score"], x["rs3m"], x["w_rvol"]), reverse=True)
    dn_sorted = sorted(dn_list, key=lambda x: (x["down"]["score"], -x["rs3m"], x["w_rvol"]), reverse=True)

    hp_up = [r for r in up_sorted if r["up"]["score"] >= 5][:10]
    hp_dn = [r for r in dn_sorted if r["down"]["score"] >= 5][:10]
    hp_up_s = {r["symbol"] for r in hp_up}
    hp_dn_s = {r["symbol"] for r in hp_dn}

    other_up = [r for r in up_sorted if r["symbol"] not in hp_up_s][:25]
    other_dn = [r for r in dn_sorted if r["symbol"] not in hp_dn_s][:25]

    payload: dict[str, Any] = {
        "generated_at": now.strftime("%d-%b-%Y %H:%M IST"),
        "nifty": {"price": round(nifty_price, 2), "ret3m": round(nifty_ret3m, 2)},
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
    p = run_htf_bo_scan(save_json=True)
    print(f"=== WEEKLY / MONTHLY BO-BD SCAN — {p['generated_at']} ===")
    print(f"Analyzed: {p['analyzed']} | Skipped: {len(p['skipped'])} | NIFTY 3M: {p['nifty']['ret3m']:+.2f}%")
    print(f"\nHIGH-PROBABILITY WEEKLY/MONTHLY BO UP ({len(p['high_prob_up'])}):")
    for i, r in enumerate(p["high_prob_up"], 1):
        u = r["up"]
        print(f"  {i:2d}. {r['symbol']:11s} {u['score']:2d}/10 | LTP {r['price']:9.2f} | {', '.join(u['tags'][:4])} | {u['reason']}")
    print(f"\nHIGH-PROBABILITY WEEKLY/MONTHLY BD DOWN ({len(p['high_prob_down'])}):")
    for i, r in enumerate(p["high_prob_down"], 1):
        d = r["down"]
        print(f"  {i:2d}. {r['symbol']:11s} {d['score']:2d}/10 | LTP {r['price']:9.2f} | {', '.join(d['tags'][:4])} | {d['reason']}")
    print(f"\nOther UP: {len(p['other_up'])} | Other DOWN: {len(p['other_down'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
