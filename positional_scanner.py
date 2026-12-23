#!/usr/bin/env python3
"""
NSE Equity Positional Swing Scanner (1H / 1D Timeframe).

Uses Daily (1D) candles for higher-timeframe market structure & trend bias,
and Hourly (1H) candles for swing entry triggers (sweep + displacement MSS + FVG).

Universe: Liquid NSE F&O equity stocks (excludes index spots NIFTY/BANKNIFTY,
though NIFTY Daily 20D return is used as the Relative Strength benchmark).

10-Point Positional Scoring Model (for both BUY and SELL swings):
  1. 1D Structure (+2): HH/HL or LH/LL + body-close BOS / EMA20 vs EMA50 alignment
  2. 20D Relative Strength vs NIFTY (+2): >= +3% (Buy) / <= -3% (Sell)
  3. Value Zone & MA Pullback (+2): Daily Discount/Premium + EMA20/EMA50 proximity
  4. 1H Swing Trigger (+2): 1H liquidity sweep (+1) + 1H displacement MSS (+1)
  5. Swing R:R (+2): Min 1.2% equity SL buffer, TP1 1.5R, TP2 Daily swing or 2.5R
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import warnings
from datetime import datetime, timedelta, time as dtime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import nse_ms_scanner as base

warnings.simplefilter("ignore")

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
POS_JSON_OUT = BASE_DIR / "positional_data.json"

EQUITY_UNIVERSE: list[dict[str, str]] = [u for u in base.UNIVERSE if u["sector"] != "Index"]
BENCHMARK_META: dict[str, str] = {"symbol": "NIFTY", "yf": "^NSEI", "sector": "Index", "tv": "NSE:NIFTY"}


def compute_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)


def _extract_yf_df(raw: pd.DataFrame, ticker: str, is_daily: bool) -> pd.DataFrame:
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
        mask = [(t >= dtime(9, 15)) and (t <= dtime(15, 30)) for t in times]
        out = out.loc[mask]
    return out.sort_index()


def fetch_positional_yfinance() -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], list[str]]:
    import yfinance as yf

    all_meta = [BENCHMARK_META] + EQUITY_UNIVERSE
    tickers = [u["yf"] for u in all_meta]

    raw_d = yf.download(tickers, period="1y", interval="1d", group_by="ticker", auto_adjust=False, progress=False, threads=True)
    raw_h = yf.download(tickers, period="60d", interval="60m", group_by="ticker", auto_adjust=False, progress=False, threads=True)

    d_map: dict[str, pd.DataFrame] = {}
    h_map: dict[str, pd.DataFrame] = {}
    skipped: list[str] = []

    for u in all_meta:
        sym = u["symbol"]
        t = u["yf"]
        dfd = _extract_yf_df(raw_d, t, is_daily=True)
        dfh = _extract_yf_df(raw_h, t, is_daily=False)
        if dfd.empty or dfh.empty:
            if sym != "NIFTY":
                skipped.append(sym)
        else:
            d_map[sym] = dfd
            h_map[sym] = dfh

    return d_map, h_map, skipped


def fetch_positional_fyers() -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], list[str]]:
    from fyers_apiv3 import fyersModel
    import fyers_provider as fp

    cfg = fp._load_env()
    token = fp.load_token()
    if not token:
        raise RuntimeError("FYERS daily token missing or expired.")

    fyers = fyersModel.FyersModel(
        client_id=cfg["app_id"],
        token=token,
        is_async=False,
        log_path="",
    )

    now = datetime.now(IST)
    range_to = now.strftime("%Y-%m-%d")
    range_from_d = (now - timedelta(days=360)).strftime("%Y-%m-%d")
    range_from_h = (now - timedelta(days=60)).strftime("%Y-%m-%d")

    all_meta = [BENCHMARK_META] + EQUITY_UNIVERSE
    d_map: dict[str, pd.DataFrame] = {}
    h_map: dict[str, pd.DataFrame] = {}
    skipped: list[str] = []

    def to_df(candles: list[list[float]], is_daily: bool) -> pd.DataFrame:
        if not candles:
            return pd.DataFrame()
        df = pd.DataFrame(candles, columns=["Ts", "Open", "High", "Low", "Close", "Volume"])
        dt = pd.to_datetime(df["Ts"], unit="s", utc=True).dt.tz_convert(IST)
        if is_daily:
            df.index = dt.dt.tz_localize(None).dt.normalize()
        else:
            df.index = dt
        df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float).sort_index()
        return df[~df.index.duplicated(keep="last")]

    def _hist_with_retry(fsym: str, resolution: str, r_from: str, r_to: str) -> dict[str, Any] | None:
        for attempt in range(3):
            resp = fyers.history(
                data={
                    "symbol": fsym,
                    "resolution": resolution,
                    "date_format": "1",
                    "range_from": r_from,
                    "range_to": r_to,
                    "cont_flag": "1",
                }
            )
            if isinstance(resp, dict) and resp.get("s") == "ok" and resp.get("candles"):
                return resp
            msg = str(resp).lower()
            if "429" in msg or "limit" in msg or "too many" in msg:
                time.sleep(15.0 * (attempt + 1))
                continue
            return resp if isinstance(resp, dict) else None
        return None

    # Fetch in two waves with a brief cooldown when exceeding 42 requests to stay within 50 req/min
    req_count = 0
    for u in all_meta:
        sym = u["symbol"]
        fsym = fp.to_fyers_symbol(u)
        try:
            rd = _hist_with_retry(fsym, "D", range_from_d, range_to)
            req_count += 1
            time.sleep(0.28)
            if req_count == 44:
                time.sleep(18.0)

            rh = _hist_with_retry(fsym, "60", range_from_h, range_to)
            req_count += 1
            time.sleep(0.28)
            if req_count == 44:
                time.sleep(18.0)

            if (
                isinstance(rd, dict) and rd.get("s") == "ok" and rd.get("candles")
                and isinstance(rh, dict) and rh.get("s") == "ok" and rh.get("candles")
            ):
                dfd = to_df(rd["candles"], is_daily=True)
                dfh = to_df(rh["candles"], is_daily=False)
                if not dfd.empty and not dfh.empty:
                    d_map[sym] = dfd
                    h_map[sym] = dfh
                elif sym != "NIFTY":
                    skipped.append(sym)
            elif sym != "NIFTY":
                skipped.append(sym)
        except Exception:
            if sym != "NIFTY":
                skipped.append(sym)

    return d_map, h_map, skipped


def analyze_equity_swing(
    meta: dict[str, str],
    df_d: pd.DataFrame,
    df_h: pd.DataFrame,
    nifty_ret20: float,
) -> dict[str, Any] | None:
    if df_d.empty or df_h.empty or len(df_d) < 60 or len(df_h) < 25:
        return None

    close_d = df_d["Close"]
    price = float(close_d.iloc[-1])
    prev_close = float(close_d.iloc[-2]) if len(close_d) >= 2 else price
    chg_pct = ((price - prev_close) / prev_close * 100.0) if prev_close > 0 else 0.0

    # 20-day return for positional RS/RW vs NIFTY
    base20 = float(close_d.iloc[-21]) if len(close_d) >= 21 else float(close_d.iloc[0])
    ret20 = ((price - base20) / base20 * 100.0) if base20 > 0 else 0.0
    rs20 = ret20 - nifty_ret20

    # Daily EMAs, ATR(14), RSI(14)
    ema20 = float(close_d.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(close_d.ewm(span=50, adjust=False).mean().iloc[-1])
    atr_d_s = base.compute_atr(df_d, 14)
    atr_d = float(atr_d_s.iloc[-1])
    rsi_d = float(compute_rsi(close_d, 14).iloc[-1])

    if atr_d <= 0 or math.isnan(atr_d) or math.isnan(price):
        return None

    # Higher-timeframe Daily market structure
    htf = base.analyze_htf_structure(df_d, pivot_len=3)
    wk52_high = float(df_d["High"].tail(252).max())
    wk52_low = float(df_d["Low"].tail(252).min())

    # 1H swings, sweep, displacement MSS, FVG (last 10 hourly bars)
    atr_h_s = base.compute_atr(df_h, 14)
    hh = df_h["High"].to_numpy(dtype=float)
    lh = df_h["Low"].to_numpy(dtype=float)
    oh = df_h["Open"].to_numpy(dtype=float)
    ch = df_h["Close"].to_numpy(dtype=float)
    atr_h_arr = atr_h_s.to_numpy(dtype=float)
    ph1, pl1 = base.confirmed_pivots(hh, lh, 2, 2)

    recent_sh = ph1[-1][1] if ph1 else float(np.max(hh[-12:]))
    recent_sl = pl1[-1][1] if pl1 else float(np.min(lh[-12:]))
    recent_low_h = float(np.min(lh[-10:]))
    recent_high_h = float(np.max(hh[-10:]))

    bull_sweep = False
    bear_sweep = False
    bull_sweep_low = recent_low_h
    bear_sweep_high = recent_high_h
    bull_mss = False
    bear_mss = False
    bull_fvg_mid: float | None = None
    bear_fvg_mid: float | None = None

    start_i = max(2, len(df_h) - 10)
    for i in range(start_i, len(df_h)):
        if lh[i] < recent_sl and ch[i] > recent_sl:
            bull_sweep = True
            bull_sweep_low = min(bull_sweep_low, float(lh[i]))
        if hh[i] > recent_sh and ch[i] < recent_sh:
            bear_sweep = True
            bear_sweep_high = max(bear_sweep_high, float(hh[i]))

        body = abs(ch[i] - oh[i])
        disp = body >= atr_h_arr[i] * 0.90
        if ch[i] > oh[i] and disp and ch[i] > recent_sh * 0.999:
            bull_mss = True
        if ch[i] < oh[i] and disp and ch[i] < recent_sl * 1.001:
            bear_mss = True

        if i >= len(df_h) - 6:
            if lh[i] > hh[i - 2]:
                bull_fvg_mid = (float(lh[i]) + float(hh[i - 2])) * 0.5
            if hh[i] < lh[i - 2]:
                bear_fvg_mid = (float(hh[i]) + float(lh[i - 2])) * 0.5

    # Proximity to Daily EMA20 / EMA50 pullback zone (within ~2.5%)
    near_ema20 = abs(price - ema20) / price <= 0.025
    near_ema50 = abs(price - ema50) / price <= 0.030
    ema_bull_align = ema20 >= ema50
    ema_bear_align = ema20 <= ema50

    min_sl_dist = max(0.5 * atr_d, price * 0.012)  # min 1.2% swing SL buffer

    # ---- POSITIONAL BUY SCORE (0..10) ----
    b_struct = (1 if htf["trend"] == 1 else 0) + (1 if (price > ema20 and ema_bull_align) else 0)
    b_rs = 2 if rs20 >= 3.0 else (1 if rs20 >= 0.0 else 0)
    b_loc = (1 if htf["zone_pct"] <= 60.0 else 0) + (1 if (near_ema20 or near_ema50) and price >= ema50 * 0.985 else 0)
    b_trig = (1 if bull_sweep else 0) + (1 if bull_mss else 0)

    b_entry = bull_fvg_mid if (bull_fvg_mid is not None and bull_fvg_mid < price) else round((bull_sweep_low + price) * 0.5 if price > bull_sweep_low else price, 2)
    b_sl = bull_sweep_low - 0.25 * atr_d
    if b_entry - b_sl < min_sl_dist:
        b_sl = b_entry - min_sl_dist
    b_risk = max(0.1, b_entry - b_sl)
    b_tp1 = b_entry + 1.5 * b_risk
    b_tp2 = htf["last_sh"] if htf["last_sh"] > b_entry + 2.0 * b_risk else b_entry + 2.5 * b_risk
    b_rr = (b_tp2 - b_entry) / b_risk
    b_rr_pts = 2 if b_rr >= 2.0 else (1 if b_rr >= 1.5 else 0)
    buy_score = b_struct + b_rs + b_loc + b_trig + b_rr_pts

    # ---- POSITIONAL SELL SCORE (0..10) ----
    s_struct = (1 if htf["trend"] == -1 else 0) + (1 if (price < ema20 and ema_bear_align) else 0)
    s_rs = 2 if rs20 <= -3.0 else (1 if rs20 <= 0.0 else 0)
    s_loc = (1 if htf["zone_pct"] >= 40.0 else 0) + (1 if (near_ema20 or near_ema50) and price <= ema50 * 1.015 else 0)
    s_trig = (1 if bear_sweep else 0) + (1 if bear_mss else 0)

    s_entry = bear_fvg_mid if (bear_fvg_mid is not None and bear_fvg_mid > price) else round((bear_sweep_high + price) * 0.5 if bear_sweep_high > price else price, 2)
    s_sl = bear_sweep_high + 0.25 * atr_d
    if s_sl - s_entry < min_sl_dist:
        s_sl = s_entry + min_sl_dist
    s_risk = max(0.1, s_sl - s_entry)
    s_tp1 = s_entry - 1.5 * s_risk
    s_tp2 = htf["last_sl"] if htf["last_sl"] < s_entry - 2.0 * s_risk else s_entry - 2.5 * s_risk
    s_rr = (s_entry - s_tp2) / s_risk
    s_rr_pts = 2 if s_rr >= 2.0 else (1 if s_rr >= 1.5 else 0)
    sell_score = s_struct + s_rs + s_loc + s_trig + s_rr_pts

    b_tags = []
    if htf["trend"] == 1:
        b_tags.append("1D HH/HL")
    if ema_bull_align:
        b_tags.append("EMA20>50")
    if rs20 >= 3.0:
        b_tags.append("20D Leader")
    if near_ema20 or near_ema50:
        b_tags.append("MA Pullback")
    if bull_sweep:
        b_tags.append("1H Sweep")
    if bull_mss:
        b_tags.append("1H MSS")
    if bull_fvg_mid is not None:
        b_tags.append("1H FVG")

    s_tags = []
    if htf["trend"] == -1:
        s_tags.append("1D LH/LL")
    if ema_bear_align:
        s_tags.append("EMA20<50")
    if rs20 <= -3.0:
        s_tags.append("20D Laggard")
    if near_ema20 or near_ema50:
        s_tags.append("MA Reject")
    if bear_sweep:
        s_tags.append("1H Sweep")
    if bear_mss:
        s_tags.append("1H MSS")
    if bear_fvg_mid is not None:
        s_tags.append("1H FVG")

    last_bar_str = df_h.index[-1].strftime("%d-%b %H:%M IST")
    spark = [round(float(x), 2) for x in close_d.tail(24)]

    return {
        "symbol": meta["symbol"],
        "sector": meta["sector"],
        "tv": meta["tv"],
        "price": round(price, 2),
        "chg_pct": round(chg_pct, 2),
        "ret20_pct": round(ret20, 2),
        "rs20_vs_nifty": round(rs20, 2),
        "ema20": round(ema20, 2),
        "ema50": round(ema50, 2),
        "rsi14": round(rsi_d, 1),
        "atr_d": round(atr_d, 2),
        "wk52_high": round(wk52_high, 2),
        "wk52_low": round(wk52_low, 2),
        "htf_bias": htf["bias"],
        "htf_bos": htf["last_bos"],
        "zone_pct": round(htf["zone_pct"], 1),
        "horizon": "3–10 trading days",
        "last_bar_ist": last_bar_str,
        "spark": spark,
        "buy": {
            "score": int(buy_score),
            "breakdown": {"struct": b_struct, "rs": b_rs, "loc": b_loc, "trig": b_trig, "rr": b_rr_pts},
            "entry": round(b_entry, 2),
            "sl": round(b_sl, 2),
            "tp1": round(b_tp1, 2),
            "tp2": round(b_tp2, 2),
            "rr": round(b_rr, 2),
            "tags": b_tags,
        },
        "sell": {
            "score": int(sell_score),
            "breakdown": {"struct": s_struct, "rs": s_rs, "loc": s_loc, "trig": s_trig, "rr": s_rr_pts},
            "entry": round(s_entry, 2),
            "sl": round(s_sl, 2),
            "tp1": round(s_tp1, 2),
            "tp2": round(s_tp2, 2),
            "rr": round(s_rr, 2),
            "tags": s_tags,
        },
    }


def run_positional_scan(force_source: str = "auto", save_json: bool = True) -> dict[str, Any]:
    now = datetime.now(IST)
    d_map: dict[str, pd.DataFrame] = {}
    h_map: dict[str, pd.DataFrame] = {}
    skipped: list[str] = []
    data_source = "yfinance (1H / 1D NSE)"

    if force_source in ("auto", "fyers"):
        try:
            import fyers_provider as fp

            if not fp.is_token_valid() and fp.is_totp_configured():
                fp.auto_login_totp()
            if fp.is_token_valid():
                d_map, h_map, skipped = fetch_positional_fyers()
                if d_map:
                    data_source = "FYERS API v3 (Exact NSE 1H / 1D)"
        except Exception:
            if force_source == "fyers":
                raise

    if not d_map:
        d_map, h_map, skipped = fetch_positional_yfinance()
        data_source = "yfinance (1H / 1D NSE)"

    nifty_ret20 = 0.0
    nifty_bias = "RANGE"
    nifty_price = None
    if "NIFTY" in d_map and not d_map["NIFTY"].empty:
        nd = d_map["NIFTY"]
        nc = nd["Close"]
        nifty_price = round(float(nc.iloc[-1]), 2)
        base20 = float(nc.iloc[-21]) if len(nc) >= 21 else float(nc.iloc[0])
        if base20 > 0:
            nifty_ret20 = (float(nc.iloc[-1]) - base20) / base20 * 100.0
        nifty_bias = base.analyze_htf_structure(nd, pivot_len=3)["bias"]

    results: list[dict[str, Any]] = []
    for u in EQUITY_UNIVERSE:
        sym = u["symbol"]
        if sym not in d_map or sym not in h_map:
            continue
        res = analyze_equity_swing(u, d_map[sym], h_map[sym], nifty_ret20)
        if res is not None:
            results.append(res)

    if not results:
        raise RuntimeError("No equity symbols returned 1H/1D data.")

    buy_sorted = sorted(
        results,
        key=lambda x: (x["buy"]["score"], x["buy"]["breakdown"]["struct"], x["rs20_vs_nifty"], x["buy"]["rr"]),
        reverse=True,
    )
    sell_sorted = sorted(
        results,
        key=lambda x: (x["sell"]["score"], x["sell"]["breakdown"]["struct"], -x["rs20_vs_nifty"], x["sell"]["rr"]),
        reverse=True,
    )

    payload: dict[str, Any] = {
        "generated_at": now.strftime("%d-%b-%Y %H:%M:%S IST"),
        "timeframe": "1H / 1D",
        "data_source": data_source,
        "nifty_benchmark": {
            "price": nifty_price,
            "ret20_pct": round(nifty_ret20, 2),
            "htf_bias": nifty_bias,
        },
        "top_5_buy": buy_sorted[:5],
        "top_5_sell": sell_sorted[:5],
        "all_stocks": results,
        "skipped_symbols": skipped,
    }

    if save_json:
        POS_JSON_OUT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="NSE Equity 1H/1D Positional Swing Scanner")
    parser.add_argument("--source", choices=["auto", "fyers", "yfinance"], default="auto")
    args = parser.parse_args()

    payload = run_positional_scan(force_source=args.source, save_json=True)
    print(f"=== NSE Equity Positional Swing Scan (1H/1D) — {payload['generated_at']} ===")
    print(f"Source: {payload['data_source']} | Equities: {len(payload['all_stocks'])} | NIFTY 1D: {payload['nifty_benchmark']['htf_bias']} ({payload['nifty_benchmark']['ret20_pct']:+.2f}% 20D)")
    print("\nTOP 5 POSITIONAL BUY:")
    for i, r in enumerate(payload["top_5_buy"], 1):
        b = r["buy"]
        print(f"  {i}. {r['symbol']:11s} Score {b['score']:2d}/10 | LTP {r['price']:9.2f} | E {b['entry']:9.2f} SL {b['sl']:9.2f} TP1 {b['tp1']:9.2f} TP2 {b['tp2']:9.2f} | 1:{b['rr']:.2f} | RS20 {r['rs20_vs_nifty']:+.1f}%")
    print("\nTOP 5 POSITIONAL SELL:")
    for i, r in enumerate(payload["top_5_sell"], 1):
        s = r["sell"]
        print(f"  {i}. {r['symbol']:11s} Score {s['score']:2d}/10 | LTP {r['price']:9.2f} | E {s['entry']:9.2f} SL {s['sl']:9.2f} TP1 {s['tp1']:9.2f} TP2 {s['tp2']:9.2f} | 1:{s['rr']:.2f} | RS20 {r['rs20_vs_nifty']:+.1f}%")
    if payload["skipped_symbols"]:
        print(f"\nSkipped: {', '.join(payload['skipped_symbols'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
