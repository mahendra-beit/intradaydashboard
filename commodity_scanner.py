#!/usr/bin/env python3
"""
Indian MCX Commodity Scanner (INR ₹) — Gold, Silver, Crude Oil, Natural Gas.

Data Priority:
  1. FYERS API v3 (Exact Live MCX Futures 1H & 1D INR candles, auto-resolved
     active front-month contracts from public.fyers.in/sym_details/MCX_COM.csv)
  2. Automatic fallback to live INR parity (GC=F/SI=F/CL=F/NG=F × live USDINR=X)
     clearly labeled as "Est. MCX INR (via USD/INR)" when FYERS isn't logged in.

Features included for EVERY Indian MCX commodity (1H + 1D):
  1. MACD (12, 26, 9) Bullish / Bearish Divergence + Fresh Cross
  2. 20H Breakout (BO↑) / Breakdown (BD↓)
  3. 1H & 1D Chart Patterns (DB Bottom/Top, Flag-Pole) & Candlesticks
     (Bottom/Top Hammer, Morning/Evening Star, Engulfing, Inside Bar Coil)
  4. Fibonacci 61.8%–78.6% Golden Pocket status (exact INR ₹ levels)
  5. MCX Session VWAP (▲ Above / ▼ Below + exact ₹ diff)
  6. 1D Trend Bias (HH/HL / LH/LL), EMA20/50 & RSI(14)

Saves: commodity_data.json
"""

from __future__ import annotations

import json
import math
import time
import warnings
from datetime import datetime, timedelta, time as dtime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
import yfinance as yf

import fib_scanner as fib
import nifty100_breakout_scanner as n100
import nse_ms_scanner as nse_base
import pattern_scanner as pat

warnings.simplefilter("ignore")

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
OUT_JSON = BASE_DIR / "commodity_data.json"
MCX_MASTER_URL = "https://public.fyers.in/sym_details/MCX_COM.csv"

MCX_COMMODITIES: list[dict[str, Any]] = [
    {
        "name": "Gold",
        "symbol": "GOLD",
        "fyers_root": "GOLD",
        "fallback_yf": "GC=F",
        "tv_mcx": "MCX:GOLD1!",
        "unit": "₹ / 10g",
        "lot_note": "10g quote (Std Lot: 1kg)",
        "conv_factor": 10.0 / 31.1034768,  # USD/oz -> INR/10g before customs/GST parity
        "decimals": 0,
    },
    {
        "name": "Silver",
        "symbol": "SILVER",
        "fyers_root": "SILVER",
        "fallback_yf": "SI=F",
        "tv_mcx": "MCX:SILVER1!",
        "unit": "₹ / 1kg",
        "lot_note": "1kg quote (Std Lot: 30kg)",
        "conv_factor": 1000.0 / 31.1034768,  # USD/oz -> INR/1kg
        "decimals": 0,
    },
    {
        "name": "Crude Oil",
        "symbol": "CRUDEOIL",
        "fyers_root": "CRUDEOIL",
        "fallback_yf": "CL=F",
        "tv_mcx": "MCX:CRUDEOIL1!",
        "unit": "₹ / bbl",
        "lot_note": "1 bbl quote (Std Lot: 100 bbl)",
        "conv_factor": 1.0,
        "decimals": 0,
    },
    {
        "name": "Natural Gas",
        "symbol": "NATURALGAS",
        "fyers_root": "NATURALGAS",
        "fallback_yf": "NG=F",
        "tv_mcx": "MCX:NATURALGAS1!",
        "unit": "₹ / MMBtu",
        "lot_note": "1 MMBtu quote (Std Lot: 1250)",
        "conv_factor": 1.0,
        "decimals": 1,
    },
]


def resolve_mcx_front_contracts() -> dict[str, str]:
    """Resolve active front-month MCX futures symbols from FYERS public master CSV."""
    fallback = {
        "GOLD": "MCX:GOLD27FEBFUT",
        "SILVER": "MCX:SILVER27MARFUT",
        "CRUDEOIL": "MCX:CRUDEOIL27JANFUT",
        "NATURALGAS": "MCX:NATURALGAS26DECFUT",
    }
    try:
        r = requests.get(MCX_MASTER_URL, timeout=12)
        if not r.ok:
            return fallback
        now_ep = int(datetime.now(IST).timestamp())
        # Keep contracts expiring at least 2 days ahead (avoid tender/expiry illiquidity)
        min_ep = now_ep + 2 * 86400
        out: dict[str, str] = {}
        rows = [line.split(",") for line in r.text.splitlines() if "FUT" in line]
        for root in ("GOLD", "SILVER", "CRUDEOIL", "NATURALGAS"):
            cands = []
            for row in rows:
                if len(row) > 13 and row[13] == root and row[9].endswith("FUT"):
                    try:
                        exp = int(row[8])
                        if exp > min_ep:
                            cands.append((exp, row[9]))
                    except ValueError:
                        continue
            if cands:
                cands.sort(key=lambda x: x[0])
                out[root] = cands[0][1]
            else:
                out[root] = fallback[root]
        return out
    except Exception:
        return fallback


def compute_macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[pd.Series, pd.Series, pd.Series]:
    macd = close.ewm(span=fast, adjust=False).mean() - close.ewm(span=slow, adjust=False).mean()
    sig = macd.ewm(span=signal, adjust=False).mean()
    hist = macd - sig
    return macd, sig, hist


def detect_macd_divergence(df: pd.DataFrame, macd: pd.Series, hist: pd.Series) -> dict[str, Any]:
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
            if l2 <= l1 * 1.0035 and ((m2 > m1) or (hi2 > hi1 and m2 >= m1 * 0.98)):
                bull_div = True
                bull_note = f"1H Bull MACD Div (Px ₹{l1:,.1f}→₹{l2:,.1f}, MACD {m1:.1f}→{m2:.1f})"

    bear_div = False
    bear_note = ""
    if len(ph) >= 2:
        (i1, h1), (i2, h2) = ph[-2], ph[-1]
        if (i2 - i1) >= 5 and (n - 1 - i2) <= 22:
            m1, m2 = m_arr[i1], m_arr[i2]
            hi1, hi2 = h_arr[i1], h_arr[i2]
            if h2 >= h1 * 0.9965 and ((m2 < m1) or (hi2 < hi1 and m2 <= m1 * 1.02)):
                bear_div = True
                bear_note = f"1H Bear MACD Div (Px ₹{h1:,.1f}→₹{h2:,.1f}, MACD {m1:.1f}→{m2:.1f})"

    cross_up = bool(h_arr[-1] > 0 and any(h_arr[k] <= 0 for k in (-2, -3)))
    cross_dn = bool(h_arr[-1] < 0 and any(h_arr[k] >= 0 for k in (-2, -3)))
    return {
        "bull_div": bull_div, "bull_note": bull_note,
        "bear_div": bear_div, "bear_note": bear_note,
        "cross_up": cross_up, "cross_dn": cross_dn,
    }


def _extract_yf(raw: pd.DataFrame, ticker: str, is_daily: bool = False) -> pd.DataFrame:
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
    return out.sort_index()


def _fetch_fyers_mcx(contracts: dict[str, str]) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    from fyers_apiv3 import fyersModel
    import fyers_provider as fp

    cfg = fp._load_env()
    token = fp.load_token()
    if not token:
        raise RuntimeError("FYERS daily token expired.")
    fyers = fyersModel.FyersModel(client_id=cfg["app_id"], token=token, is_async=False, log_path="")

    now = datetime.now(IST)
    r_to = now.strftime("%Y-%m-%d")
    r_from_h = (now - timedelta(days=60)).strftime("%Y-%m-%d")
    r_from_d = (now - timedelta(days=300)).strftime("%Y-%m-%d")

    h_map: dict[str, pd.DataFrame] = {}
    d_map: dict[str, pd.DataFrame] = {}

    def to_df(candles: list[list[float]], is_daily: bool) -> pd.DataFrame:
        if not candles:
            return pd.DataFrame()
        df = pd.DataFrame(candles, columns=["Ts", "Open", "High", "Low", "Close", "Volume"])
        dt = pd.to_datetime(df["Ts"], unit="s", utc=True).dt.tz_convert(IST)
        df.index = dt.dt.tz_localize(None).dt.normalize() if is_daily else dt
        df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float).sort_index()
        return df[~df.index.duplicated(keep="last")]

    for meta in MCX_COMMODITIES:
        root = meta["fyers_root"]
        fsym = contracts.get(root, meta["tv_mcx"])
        rh = fyers.history(data={"symbol": fsym, "resolution": "60", "date_format": "1", "range_from": r_from_h, "range_to": r_to, "cont_flag": "1"})
        time.sleep(0.25)
        rd = fyers.history(data={"symbol": fsym, "resolution": "D", "date_format": "1", "range_from": r_from_d, "range_to": r_to, "cont_flag": "1"})
        time.sleep(0.25)
        if isinstance(rh, dict) and rh.get("s") == "ok" and rh.get("candles"):
            h_map[root] = to_df(rh["candles"], is_daily=False)
        if isinstance(rd, dict) and rd.get("s") == "ok" and rd.get("candles"):
            d_map[root] = to_df(rd["candles"], is_daily=True)
    return h_map, d_map


def _fetch_inr_parity_fallback() -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], float]:
    tickers = ["USDINR=X"] + [m["fallback_yf"] for m in MCX_COMMODITIES]
    raw_h = yf.download(tickers, period="60d", interval="60m", group_by="ticker", auto_adjust=False, progress=False, threads=True)
    raw_d = yf.download(tickers, period="1y", interval="1d", group_by="ticker", auto_adjust=False, progress=False, threads=True)

    fx_df = _extract_yf(raw_d, "USDINR=X", is_daily=True)
    usdinr = float(fx_df["Close"].iloc[-1]) if not fx_df.empty else 85.0

    h_map: dict[str, pd.DataFrame] = {}
    d_map: dict[str, pd.DataFrame] = {}
    for meta in MCX_COMMODITIES:
        root = meta["fyers_root"]
        mult = meta["conv_factor"] * usdinr
        dfh = _extract_yf(raw_h, meta["fallback_yf"], is_daily=False)
        dfd = _extract_yf(raw_d, meta["fallback_yf"], is_daily=True)
        for df in (dfh, dfd):
            if not df.empty:
                for col in ("Open", "High", "Low", "Close"):
                    df[col] = df[col] * mult
        if not dfh.empty:
            h_map[root] = dfh
        if not dfd.empty:
            d_map[root] = dfd
    return h_map, d_map, usdinr


def analyze_mcx(
    meta: dict[str, Any],
    contract: str,
    df_h: pd.DataFrame,
    df_d: pd.DataFrame | None,
    is_exact_mcx: bool,
) -> dict[str, Any] | None:
    if df_h.empty or len(df_h) < 40:
        return None

    dec = int(meta["decimals"])
    close = df_h["Close"]
    price = float(close.iloc[-1])
    prev_1h = float(close.iloc[-2])
    chg_1h = (price - prev_1h) / max(1e-6, prev_1h) * 100.0
    prev_24 = float(close.iloc[-14]) if len(close) >= 14 else float(close.iloc[0])  # ~1 MCX session ≈ 14 hourly bars
    chg_day = (price - prev_24) / max(1e-6, prev_24) * 100.0

    ema20_h = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50_h = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
    rsi_h = float(n100.compute_rsi(close, 14).iloc[-1])
    atr_h = float(n100.compute_atr(df_h, 14).iloc[-1])
    vwap_s = nse_base.compute_intraday_vwap(df_h)
    vwap = float(vwap_s.iloc[-1])
    vwap_diff = price - vwap

    macd_s, sig_s, hist_s = compute_macd(close)
    div = detect_macd_divergence(df_h, macd_s, hist_s)

    # 20H BO / BD
    h20 = float(df_h["High"].iloc[-22:-2].max())
    l20 = float(df_h["Low"].iloc[-22:-2].min())
    d_h20 = (price - h20) / max(1e-6, h20) * 100.0
    d_l20 = (price - l20) / max(1e-6, l20) * 100.0
    if price > h20:
        bo_status = "FRESH BO↑"
    elif -1.5 <= d_h20 <= 0:
        bo_status = "NEAR BO↑"
    elif price < l20:
        bo_status = "FRESH BD↓"
    elif 0 <= d_l20 <= 1.5:
        bo_status = "NEAR BD↓"
    else:
        bo_status = "RANGE"

    # 1H Patterns & Candlesticks
    cp_bull_h, cp_bear_h = pat.detect_candlesticks(df_h, "1H")
    gp_bull_h, gp_bear_h, _ = pat.detect_chart_patterns(df_h, "1H", is_daily=False)
    bull_pats = gp_bull_h + cp_bull_h
    bear_pats = gp_bear_h + cp_bear_h

    # 1D Structure + Patterns (if Daily data available)
    d_bias = "N/A"
    if df_d is not None and len(df_d) >= 35:
        d_bias = nse_base.analyze_htf_structure(df_d, pivot_len=3)["bias"]
        cp_bull_d, cp_bear_d = pat.detect_candlesticks(df_d, "1D")
        bull_pats = bull_pats + cp_bull_d
        bear_pats = bear_pats + cp_bear_d

    # 1H Fib 61.8%–78.6% Golden Pocket
    fb_bull, fb_bear = fib._find_best_fib_leg(df_h, "1H", is_daily=False)
    fib_info = fb_bull or fb_bear
    fib_label = f"{fib_info['direction']} {fib_info['status']} ({fib_info['ret_pct']:.1f}%)" if fib_info else "Outside 61.8–78.6"

    # Score UP & DOWN (0..10)
    up_sc = 0
    up_sc += 3 if div["bull_div"] else 0
    up_sc += 2 if bo_status == "FRESH BO↑" else (1 if bo_status == "NEAR BO↑" else 0)
    up_sc += 1 if div["cross_up"] else 0
    up_sc += 1 if vwap_diff >= 0 else 0
    up_sc += 1 if d_bias == "BULLISH" else 0
    up_sc += 1 if fb_bull is not None else 0
    up_sc += min(2, sum(p["pts"] for p in bull_pats))
    up_sc = min(10, up_sc)

    dn_sc = 0
    dn_sc += 3 if div["bear_div"] else 0
    dn_sc += 2 if bo_status == "FRESH BD↓" else (1 if bo_status == "NEAR BD↓" else 0)
    dn_sc += 1 if div["cross_dn"] else 0
    dn_sc += 1 if vwap_diff < 0 else 0
    dn_sc += 1 if d_bias == "BEARISH" else 0
    dn_sc += 1 if fb_bear is not None else 0
    dn_sc += min(2, sum(p["pts"] for p in bear_pats))
    dn_sc = min(10, dn_sc)

    if up_sc > dn_sc and up_sc >= 3:
        bias, side, score = "BULLISH", "buy", up_sc
    elif dn_sc > up_sc and dn_sc >= 3:
        bias, side, score = "BEARISH", "sell", dn_sc
    else:
        bias, side, score = "NEUTRAL", ("buy" if up_sc >= dn_sc else "sell"), max(up_sc, dn_sc)

    risk = max(atr_h * 1.4, price * 0.006)
    if side == "buy":
        sl, tp1, tp2 = price - risk, price + 1.5 * risk, price + 2.5 * risk
    else:
        sl, tp1, tp2 = price + risk, price - 1.5 * risk, price - 2.5 * risk

    reasons: list[str] = []
    if div["bull_div"]:
        reasons.append(div["bull_note"])
    if div["bear_div"]:
        reasons.append(div["bear_note"])
    if bo_status != "RANGE":
        ref = h20 if "BO" in bo_status else l20
        reasons.append(f"1H {bo_status} (ref ₹{ref:,.{dec}f})")
    if div["cross_up"]:
        reasons.append("MACD Bull Cross")
    elif div["cross_dn"]:
        reasons.append("MACD Bear Cross")
    if fib_info:
        reasons.append(f"1H Fib {fib_info['status']} ({fib_info['ret_pct']:.1f}%, ₹{fib_info['fib_618']:,.{dec}f}–₹{fib_info['fib_786']:,.{dec}f})")
    active_pats = bull_pats if side == "buy" else bear_pats
    for p in active_pats[:2]:
        reasons.append(p["note"])
    if not reasons:
        reasons.append(f"1D {d_bias} · {'Above' if vwap_diff>=0 else 'Below'} VWAP ₹{vwap:,.{dec}f}")

    div_label = (
        "Bullish Div" if (div["bull_div"] and not div["bear_div"])
        else "Bearish Div" if (div["bear_div"] and not div["bull_div"])
        else "Both Div" if (div["bull_div"] and div["bear_div"])
        else "None"
    )
    pat_tags = [f"{p['tf']} {p['name']} ({'↑' if sp=='B' else '↓'})" for sp, pl in (("B", bull_pats), ("S", bear_pats)) for p in pl][:6]

    return {
        "name": meta["name"],
        "symbol": meta["symbol"],
        "contract": contract if is_exact_mcx else f"{meta['tv_mcx']} (INR parity)",
        "tv": contract if is_exact_mcx else meta["tv_mcx"],
        "unit": meta["unit"],
        "lot_note": meta["lot_note"],
        "decimals": dec,
        "exact_mcx": is_exact_mcx,
        "price": round(price, dec),
        "chg_1h": round(chg_1h, 2),
        "chg_day": round(chg_day, 2),
        "vwap": round(vwap, dec),
        "vwap_diff": round(vwap_diff, dec),
        "ema20": round(ema20_h, dec),
        "ema50": round(ema50_h, dec),
        "rsi14": round(rsi_h, 1),
        "d_bias": d_bias,
        "macd": round(float(macd_s.iloc[-1]), 2),
        "macd_signal": round(float(sig_s.iloc[-1]), 2),
        "macd_hist": round(float(hist_s.iloc[-1]), 2),
        "div_label": div_label,
        "bull_div": div["bull_div"],
        "bear_div": div["bear_div"],
        "cross_up": div["cross_up"],
        "cross_dn": div["cross_dn"],
        "bo_status": bo_status,
        "h20": round(h20, dec),
        "l20": round(l20, dec),
        "fib_label": fib_label,
        "fib_info": fib_info,
        "patterns": pat_tags,
        "bias": bias,
        "side": side,
        "score": int(score),
        "entry": round(price, dec),
        "sl": round(sl, dec),
        "tp1": round(tp1, dec),
        "tp2": round(tp2, dec),
        "rr": 2.5,
        "reason": " | ".join(reasons),
        "last_bar_ist": df_h.index[-1].strftime("%d-%b %H:%M IST"),
        "spark": [round(float(x), dec) for x in close.tail(30)],
    }


def run_commodity_scan(force_source: str = "auto", save_json: bool = True) -> dict[str, Any]:
    now = datetime.now(IST)
    contracts = resolve_mcx_front_contracts()
    h_map: dict[str, pd.DataFrame] = {}
    d_map: dict[str, pd.DataFrame] = {}
    is_exact = False
    source_lbl = "Est. MCX INR (via USD/INR)"

    if force_source in ("auto", "fyers"):
        try:
            import fyers_provider as fp

            if not fp.is_token_valid() and fp.is_totp_configured():
                fp.auto_login_totp()
            if fp.is_token_valid():
                h_map, d_map = _fetch_fyers_mcx(contracts)
                if h_map:
                    is_exact = True
                    source_lbl = "FYERS API v3 (Exact Live MCX INR)"
        except Exception:
            if force_source == "fyers":
                raise

    usdinr_rate = None
    if not h_map:
        h_map, d_map, usdinr_rate = _fetch_inr_parity_fallback()
        source_lbl = f"Est. MCX INR Parity (USD/INR ₹{usdinr_rate:.2f}) — login Fyers for exact MCX"

    items: list[dict[str, Any]] = []
    skipped: list[str] = []
    for meta in MCX_COMMODITIES:
        root = meta["fyers_root"]
        res = analyze_mcx(meta, contracts.get(root, meta["tv_mcx"]), h_map.get(root, pd.DataFrame()), d_map.get(root), is_exact)
        if res is None:
            skipped.append(meta["name"])
        else:
            items.append(res)

    payload: dict[str, Any] = {
        "generated_at": now.strftime("%d-%b-%Y %H:%M:%S IST"),
        "timeframe": "1H / 1D",
        "market": "MCX INDIA (INR ₹ · 09:00–23:30 IST)",
        "exact_mcx": is_exact,
        "usdinr": round(usdinr_rate, 2) if usdinr_rate else None,
        "data_source": source_lbl,
        "items": items,
        "skipped": skipped,
    }
    if save_json:
        OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    p = run_commodity_scan(save_json=True)
    print(f"=== INDIAN MCX COMMODITY SCAN (INR ₹) — {p['generated_at']} ===")
    print(f"Source: {p['data_source']}")
    for r in p["items"]:
        d = r["decimals"]
        print(
            f"  {r['name']:12s} | {r['contract']:26s} | ₹{r['price']:,.{d}f} ({r['unit']}) | "
            f"1D {r['d_bias']:7s} | 1H {r['bias']:7s} ({r['score']}/10) | Div: {r['div_label']:11s} | {r['bo_status']:9s} | "
            f"VWAP {'▲' if r['vwap_diff']>=0 else '▼'} ₹{r['vwap']:,.{d}f} | Fib: {r['fib_label']}"
        )
        print(f"     Reason: {r['reason']}")
        print(f"     Plan: Entry ₹{r['entry']:,.{d}f} | SL ₹{r['sl']:,.{d}f} | TP1 ₹{r['tp1']:,.{d}f} | TP2 ₹{r['tp2']:,.{d}f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
