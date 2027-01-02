#!/usr/bin/env python3
"""
Streamlit Cloud Dashboard — NSE Market Structure Scanner.

Matches the compact dark-mode layout of the local Flask dashboard (localhost:8787):
  - Inline SVG sparklines inside every card (zero vertical bloat)
  - Exact green ▲ Above VWAP (+diff) / red ▼ Below VWAP (-diff) indicators
  - Smart 5-minute auto-refresh during 09:00-16:00 IST (Mon-Fri), manual outside
  - Two tabs: ⚡ Intraday (5m / 15m) and 📊 Positional Swing (1H / 1D)

Data Priority:
  1. FYERS API v3 (optional — when keys + TOTP are added in Streamlit App Settings -> Secrets)
  2. Automatic free fallback to yfinance — works out of the box on Streamlit Cloud
"""

from __future__ import annotations

import html
import json
import os
from datetime import datetime, time as dtime
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

import nse_ms_scanner as scanner
import positional_scanner as pos_scanner
import nifty100_breakout_scanner as n100_scanner
import pattern_scanner as pat_scanner
import htf_bo_scanner as wm_scanner
import fib_scanner as fib_scan
import notify_sync as ns
import commodity_scanner as comm_scan
import paper_trader as pt
import bulk_block_scanner as bb_scan

IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(
    page_title="NSE Market Structure Dashboard — Intraday & Positional",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Compact dark-mode styling matching localhost:8787
st.markdown(
    """
    <style>
      .stApp { background-color: #0b1020; color: #e5ecf6; }
      header[data-testid="stHeader"] {
        background: rgba(11, 16, 32, 0.92) !important;
        backdrop-filter: blur(6px);
        height: 3.1rem !important;
      }
      .block-container {
        padding-top: 4.1rem !important;
        padding-bottom: 1.5rem !important;
        padding-left: 1.4rem !important;
        padding-right: 1.4rem !important;
        max-width: 1480px;
      }
      #MainMenu, footer[data-testid="stFooter"] { visibility: hidden; }

      .hero-box {
        background: #121931; border: 1px solid #263259; border-radius: 14px;
        padding: 14px 18px; margin-bottom: 12px;
      }
      .hero-title { font-size: 1.32rem; font-weight: 700; color: #fff; margin: 0; line-height: 1.25; }
      .hero-sub { font-size: 0.80rem; color: #8ea0c0; margin-top: 3px; }

      .idx-bar { display: flex; flex-wrap: wrap; gap: 10px; margin: 10px 0 14px; }
      .idx-pill {
        display: flex; flex-wrap: wrap; align-items: center; gap: 9px;
        background: #121931; border: 1px solid #263259; border-radius: 11px;
        padding: 8px 14px; font-size: 0.86rem;
      }
      .idx-name { font-weight: 700; color: #fff; }
      .idx-px { font-weight: 600; color: #e5ecf6; }
      .bias-chip { font-size: 0.70rem; font-weight: 700; padding: 2px 8px; border-radius: 6px; }
      .bias-chip.bull { background: rgba(34,197,94,0.16); color: #22c55e; }
      .bias-chip.bear { background: rgba(239,68,68,0.16); color: #ef4444; }
      .bias-chip.rng  { background: rgba(245,158,11,0.16); color: #f59e0b; }

      .pill-blue {
        display: inline-block; font-size: 0.73rem; font-weight: 700; padding: 3px 10px;
        border-radius: 999px; background: rgba(56,189,248,0.14); color: #38bdf8;
        border: 1px solid rgba(56,189,248,0.35);
      }
      .pill-green {
        display: inline-block; font-size: 0.73rem; font-weight: 700; padding: 3px 10px;
        border-radius: 999px; background: rgba(34,197,94,0.15); color: #22c55e;
        border: 1px solid rgba(34,197,94,0.38);
      }
      .pill-amber {
        display: inline-block; font-size: 0.73rem; font-weight: 700; padding: 3px 10px;
        border-radius: 999px; background: rgba(245,158,11,0.15); color: #f59e0b;
        border: 1px solid rgba(245,158,11,0.35);
      }
      .pill-muted {
        display: inline-block; font-size: 0.73rem; font-weight: 600; padding: 3px 10px;
        border-radius: 999px; background: rgba(148,163,184,0.15); color: #cbd5e1;
        border: 1px solid rgba(148,163,184,0.32);
      }

      .col-panel {
        background: #121931; border: 1px solid #263259; border-radius: 14px;
        padding: 13px 14px; margin-bottom: 10px;
      }
      .col-head {
        display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
        gap: 6px; padding-bottom: 9px; margin-bottom: 11px; border-bottom: 1px solid #263259;
      }
      .col-head h3 { font-size: 0.99rem; font-weight: 700; margin: 0; }
      .col-head.buy h3 { color: #22c55e; }
      .col-head.sell h3 { color: #ef4444; }
      .col-sub { font-size: 0.74rem; color: #8ea0c0; }

      .setup-card {
        background: #161f3b; border: 1px solid #263259; border-radius: 11px;
        padding: 11px 12px; margin-bottom: 10px;
      }
      .setup-card:last-child { margin-bottom: 0; }
      .setup-card.buy { border-left: 4px solid #22c55e; }
      .setup-card.sell { border-left: 4px solid #ef4444; }
      .card-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
      .rank-sym { display: flex; align-items: center; gap: 9px; min-width: 0; }
      .rank { font-size: 0.86rem; font-weight: 800; color: #8ea0c0; min-width: 22px; }
      .sym-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
      .sym { font-size: 1.00rem; font-weight: 700; color: #fff; }
      .sector {
        font-size: 0.67rem; color: #8ea0c0; background: rgba(255,255,255,0.06);
        padding: 1px 6px; border-radius: 5px;
      }
      .sub-row { display: flex; flex-wrap: wrap; gap: 8px; font-size: 0.79rem; margin-top: 2px; }
      .ltp { font-weight: 600; color: #e5ecf6; }
      .score-wrap { text-align: right; flex-shrink: 0; }
      .score-badge { font-size: 1.08rem; font-weight: 800; padding: 2px 9px; border-radius: 8px; display: inline-block; }
      .score-badge span { font-size: 0.69rem; font-weight: 600; opacity: 0.78; }
      .score-badge.high { background: rgba(34,197,94,0.18); color: #22c55e; }
      .score-badge.mid  { background: rgba(245,158,11,0.18); color: #f59e0b; }
      .score-badge.low  { background: rgba(148,163,184,0.16); color: #94a3b8; }
      .side-pill { font-size: 0.66rem; font-weight: 800; letter-spacing: 0.5px; margin-top: 2px; }

      .mid-row {
        display: flex; justify-content: space-between; align-items: center; gap: 8px;
        margin: 8px 0 8px; flex-wrap: wrap;
      }
      .tags { display: flex; flex-wrap: wrap; gap: 4px; flex: 1; min-width: 140px; }
      .tag {
        font-size: 0.67rem; font-weight: 600; padding: 2px 6px; border-radius: 5px;
        background: rgba(56,189,248,0.12); color: #9ad8f8; border: 1px solid rgba(56,189,248,0.22);
      }
      .spark { flex-shrink: 0; line-height: 0; }

      .levels-grid {
        display: grid; grid-template-columns: repeat(auto-fit, minmax(76px, 1fr)); gap: 6px;
        background: rgba(11,16,32,0.58); border-radius: 8px; padding: 7px 9px;
      }
      .levels-grid label { display: block; font-size: 0.64rem; color: #8ea0c0; margin-bottom: 1px; }
      .levels-grid strong { font-size: 0.80rem; font-weight: 700; color: #e5ecf6; }
      .sl-txt { color: #fca5a5 !important; }
      .tp-txt { color: #86efac !important; }

      .card-foot {
        display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
        gap: 6px; margin-top: 7px; font-size: 0.71rem; color: #8ea0c0;
      }
      .tv-code {
        background: rgba(255,255,255,0.07); border: 1px solid #263259;
        border-radius: 5px; padding: 1px 6px; font-size: 0.68rem; color: #cbd5e1;
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      }
      .pos { color: #22c55e; font-weight: 600; }
      .neg { color: #ef4444; font-weight: 600; }
      .muted { color: #8ea0c0; }

      /* Style native Streamlit tabs like localhost:8787 buttons (wrap cleanly for 5 tabs) */
      div[data-baseweb="tab-list"] { gap: 8px; flex-wrap: wrap !important; border-bottom: none; margin-top: 10px; margin-bottom: 8px; }
      button[data-baseweb="tab"] {
        background: #121931 !important; border: 1px solid #263259 !important;
        border-radius: 10px !important; padding: 7px 14px !important; color: #8ea0c0 !important;
        font-weight: 700 !important; font-size: 0.84rem !important;
      }
      button[data-baseweb="tab"][aria-selected="true"] {
        background: #0284c7 !important; border-color: #38bdf8 !important; color: #fff !important;
      }
      div[data-baseweb="tab-highlight"] { display: none; }
      div[data-baseweb="tab-border"] { display: none; }
    </style>
    """,
    unsafe_allow_html=True,
)


def is_auto_refresh_window(now_ist: datetime | None = None) -> bool:
    """Auto-refresh every 5 min on NSE weekdays (Mon-Fri) between 09:00 and 16:00 IST."""
    now = now_ist or datetime.now(IST)
    if now.weekday() >= 5:
        return False
    return dtime(9, 0) <= now.time() <= dtime(16, 0)


def _sync_streamlit_secrets_to_env() -> None:
    for key in (
        "FYERS_APP_ID",
        "FYERS_SECRET_KEY",
        "FYERS_REDIRECT_URI",
        "FYERS_ID",
        "FYERS_CLIENT_ID",
        "FYERS_TOTP_SECRET",
        "TOTP_KEY",
        "FYERS_PIN",
        "GOOGLE_SHEET_WEBHOOK_URL",
        "GOOGLE_SHEET_URL",
        "GOOGLE_SHEET_ID",
        "GOOGLE_SHEET_CREDS_PATH",
        "GOOGLE_SHEET_CREDS_JSON",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
    ):
        try:
            if key in st.secrets and not os.getenv(key):
                os.environ[key] = str(st.secrets[key])
        except Exception:
            break

    # Support common alternate secret names without forcing users to rename keys
    if not os.getenv("FYERS_ID") and os.getenv("FYERS_CLIENT_ID"):
        os.environ["FYERS_ID"] = os.environ["FYERS_CLIENT_ID"]
    if not os.getenv("FYERS_TOTP_SECRET") and os.getenv("TOTP_KEY"):
        os.environ["FYERS_TOTP_SECRET"] = os.environ["TOTP_KEY"]

    # Support Streamlit's standard [gcp_service_account] TOML table in st.secrets
    if not os.getenv("GOOGLE_SHEET_CREDS_JSON"):
        try:
            if "gcp_service_account" in st.secrets:
                sa_dict = dict(st.secrets["gcp_service_account"])
                if "private_key" in sa_dict and isinstance(sa_dict["private_key"], str):
                    sa_dict["private_key"] = sa_dict["private_key"].replace("\\n", "\n")
                os.environ["GOOGLE_SHEET_CREDS_JSON"] = json.dumps(sa_dict)
        except Exception:
            pass


_sync_streamlit_secrets_to_env()


@st.cache_data(ttl=285, show_spinner=False)
def run_intraday_scan(force_source: str = "auto") -> dict[str, Any]:
    _sync_streamlit_secrets_to_env()
    now = datetime.now(IST)
    d5_map: dict[str, pd.DataFrame] = {}
    d15_map: dict[str, pd.DataFrame] = {}
    skipped: list[str] = []
    data_source = "yfinance (5m / 15m NSE)"

    if force_source in ("auto", "fyers"):
        try:
            import fyers_provider as fp

            if not fp.is_token_valid() and fp.is_totp_configured():
                fp.auto_login_totp()
            if fp.is_token_valid():
                d5_map, d15_map, skipped = fp.fetch_fyers_data(scanner.UNIVERSE)
                if d5_map:
                    data_source = "FYERS API v3 (Exact NSE 5m/15m)"
        except Exception:
            if force_source == "fyers":
                raise

    if not d5_map:
        d5_map, d15_map, skipped = scanner.fetch_live_data(scanner.UNIVERSE)
        data_source = "yfinance (5m / 15m NSE)"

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
    for u in scanner.UNIVERSE:
        sym = u["symbol"]
        if sym not in d5_map or sym not in d15_map:
            continue
        res = scanner.analyze_symbol(u, d5_map[sym], d15_map[sym], nifty_day_pct)
        if res is not None:
            results.append(res)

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

    return {
        "generated_at": now.strftime("%d-%b-%Y %H:%M:%S IST"),
        "market_status": scanner.market_status_ist(now),
        "data_source": data_source,
        "nifty_summary": next((r for r in results if r["symbol"] == "NIFTY"), None),
        "banknifty_summary": next((r for r in results if r["symbol"] == "BANKNIFTY"), None),
        "top_5_buy": buy_sorted[:5],
        "top_5_sell": sell_sorted[:5],
        "all_stocks": results,
        "skipped_symbols": skipped,
    }


@st.cache_data(ttl=1800, show_spinner=False)
def run_positional_cached(force_source: str = "auto") -> dict[str, Any]:
    _sync_streamlit_secrets_to_env()
    return pos_scanner.run_positional_scan(force_source=force_source, save_json=False)


@st.cache_data(ttl=3600, show_spinner=False)
def run_nifty100_cached() -> dict[str, Any]:
    return n100_scanner.run_nifty100_scan(save_json=False)


@st.cache_data(ttl=1800, show_spinner=False)
def run_patterns_cached() -> dict[str, Any]:
    return pat_scanner.run_pattern_scan(save_json=False)


@st.cache_data(ttl=3600, show_spinner=False)
def run_wm_cached() -> dict[str, Any]:
    return wm_scanner.run_htf_bo_scan(save_json=False)


@st.cache_data(ttl=1800, show_spinner=False)
def run_fib_cached() -> dict[str, Any]:
    _sync_streamlit_secrets_to_env()
    return fib_scan.run_fib_scan(save_json=True, include_15m=True)


@st.cache_data(ttl=300, show_spinner=False)
def run_fib_15m_cached() -> dict[str, Any]:
    _sync_streamlit_secrets_to_env()
    return fib_scan.run_fib_15m_scan()


@st.cache_data(ttl=300, show_spinner=False)
def run_commodity_cached(force_source: str = "auto") -> dict[str, Any]:
    _sync_streamlit_secrets_to_env()
    return comm_scan.run_commodity_scan(force_source=force_source, save_json=True)


def build_commodity_card_html(item: dict[str, Any]) -> str:
    dec = item.get("decimals", 0)
    side = item["side"]
    bias = item["bias"]
    sc = item["score"]
    badge_cls = "high" if sc >= 6 else ("mid" if sc >= 3 else "low")
    accent = "#22c55e" if bias == "BULLISH" else ("#ef4444" if bias == "BEARISH" else "#f59e0b")
    cd_cls = "pos" if item["chg_day"] >= 0 else "neg"
    c1h_cls = "pos" if item["chg_1h"] >= 0 else "neg"
    v_cls = "pos" if item["vwap_diff"] >= 0 else "neg"
    v_arr = "▲ Above" if item["vwap_diff"] >= 0 else "▼ Below"
    spark = inline_spark_svg(item.get("spark", []), item["chg_day"] >= 0)
    src_badge = '<span class="pill-green" style="font-size:0.65rem;padding:1px 7px;">EXACT MCX</span>' if item.get("exact_mcx") else '<span class="pill-amber" style="font-size:0.65rem;padding:1px 7px;">INR PARITY</span>'

    div_style = (
        "background:rgba(34,197,94,0.18);color:#22c55e;border-color:rgba(34,197,94,0.4);"
        if item["bull_div"]
        else "background:rgba(239,68,68,0.18);color:#ef4444;border-color:rgba(239,68,68,0.4);"
        if item["bear_div"]
        else ""
    )
    bo_style = (
        "background:rgba(34,197,94,0.18);color:#22c55e;border-color:rgba(34,197,94,0.4);"
        if "BO" in item["bo_status"]
        else "background:rgba(239,68,68,0.18);color:#ef4444;border-color:rgba(239,68,68,0.4);"
        if "BD" in item["bo_status"]
        else ""
    )
    pat_tags = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in item["patterns"]) or '<span class="tag muted">No candle pattern</span>'
    cross_tag = '<span class="tag" style="color:#22c55e;">MACD Cross ↑</span>' if item["cross_up"] else ('<span class="tag" style="color:#ef4444;">MACD Cross ↓</span>' if item["cross_dn"] else "")
    fib_tag = f'<span class="tag">Fib: {html.escape(item["fib_label"])}</span>' if item.get("fib_info") else ""

    return (
        f'<article class="setup-card {side}" style="margin-bottom:12px;">'
        f'  <div class="card-top">'
        f'    <div class="rank-sym">'
        f'      <div>'
        f'        <div class="sym-row"><span class="sym">{html.escape(item["name"])}</span><span class="sector">{html.escape(item["contract"])}</span> {src_badge}</div>'
        f'        <div class="sub-row">'
        f'          <span class="ltp">₹{item["price"]:,.{dec}f} <span class="muted">({html.escape(item["unit"])})</span></span>'
        f'          <span class="{c1h_cls}">1H {item["chg_1h"]:+.2f}%</span>'
        f'          <span class="{cd_cls}">Day {item["chg_day"]:+.2f}%</span>'
        f'          <span class="muted">RSI {item["rsi14"]:.1f}</span>'
        f'          <span class="muted">1D: <strong>{html.escape(item["d_bias"])}</strong></span>'
        f'        </div>'
        f'        <div style="font-size:0.75rem;margin-top:2px;"><span class="{v_cls}">{v_arr} VWAP ₹{item["vwap"]:,.{dec}f} ({item["vwap_diff"]:+,.{dec}f})</span> · <span class="muted">{html.escape(item["lot_note"])}</span></div>'
        f'      </div>'
        f'    </div>'
        f'    <div class="score-wrap">'
        f'      <div class="score-badge {badge_cls}">{sc}<span>/10</span></div>'
        f'      <div class="side-pill" style="color:{accent}">{html.escape(bias)}</div>'
        f'    </div>'
        f'  </div>'
        f'  <div class="mid-row">'
        f'    <div class="tags">'
        f'      <span class="tag" style="{div_style}">MACD: {html.escape(item["div_label"])}</span>'
        f'      <span class="tag" style="{bo_style}">{html.escape(item["bo_status"])}</span>'
        f'      {cross_tag}{fib_tag}{pat_tags}'
        f'    </div>'
        f'    <div class="spark">{spark}</div>'
        f'  </div>'
        f'  <div style="font-size:0.74rem;color:#cbd5e1;margin-bottom:7px;line-height:1.35;"><strong>Reason:</strong> {html.escape(item["reason"])}</div>'
        f'  <div class="levels-grid">'
        f'    <div><label>Entry</label><strong>₹{item["entry"]:,.{dec}f}</strong></div>'
        f'    <div><label>Stop-Loss</label><strong class="sl-txt">₹{item["sl"]:,.{dec}f}</strong></div>'
        f'    <div><label>TP1 (1.5R)</label><strong class="tp-txt">₹{item["tp1"]:,.{dec}f}</strong></div>'
        f'    <div><label>TP2 (2.5R)</label><strong class="tp-txt">₹{item["tp2"]:,.{dec}f}</strong></div>'
        f'    <div><label>20H H / L</label><strong style="font-size:0.72rem;">₹{item["h20"]:,.{dec}f} / ₹{item["l20"]:,.{dec}f}</strong></div>'
        f'  </div>'
        f'  <div class="card-foot">'
        f'    <div>MACD {item["macd"]:.1f} · Sig {item["macd_signal"]:.1f} · Hist {item["macd_hist"]:+.1f} · {html.escape(item["last_bar_ist"])}</div>'
        f'    <div><span class="tv-code">{html.escape(item["tv"])}</span></div>'
        f'  </div>'
        f'</article>'
    )


def build_fib_card_html(rank: int, item: dict[str, Any], side: str) -> str:
    sc = item["score"]
    tf_str = str(item.get("tf", "1D"))
    fib_lbl = str(item.get("fib_label") or f"{tf_str} FIB")
    tf_pill_cls = "pill-amber" if tf_str == "15m" else ("pill-blue" if tf_str == "1H" else "pill-green")
    badge_cls = "high" if sc >= 7 else ("mid" if sc >= 5 else "low")
    accent = "#22c55e" if side == "buy" else "#ef4444"
    label = f"{fib_lbl} · {'BO UP' if side=='buy' else 'BD DOWN'}"
    chg_cls = "pos" if item["chg1d"] >= 0 else "neg"
    rs_cls = "pos" if item["rs20"] >= 0 else "neg"
    rs_lbl = f"RS Day {item['rs20']:+.2f}%" if tf_str == "15m" else f"RS20 {item['rs20']:+.1f}%"
    tags = [fib_lbl, item["status"], f"Ret {item['ret_pct']:.1f}%"] + item["patterns"][:3]
    if item["bo_ready"]:
        tags.append("READY TRIGGER")
    tags_html = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in tags)
    # Visual bar showing position within 55%-84% retracement zone (61.8-78.6 highlighted)
    pct_pos = max(0.0, min(100.0, (item["ret_pct"] - 50.0) / 35.0 * 100.0))
    zone_bar = (
        '<div style="position:relative;height:6px;background:#1e293b;border-radius:999px;margin:6px 0 7px;">'
        '  <div style="position:absolute;left:33.7%;width:48%;height:100%;background:rgba(245,158,11,0.42);border-radius:999px;"></div>'
        f'  <div style="position:absolute;left:{pct_pos:.1f}%;top:-3px;width:12px;height:12px;border-radius:50%;'
        f'background:{accent};border:2px solid #fff;transform:translateX(-50%);"></div>'
        '</div>'
    )
    return (
        f'<article class="setup-card {side}">'
        f'  <div class="card-top">'
        f'    <div class="rank-sym">'
        f'      <span class="rank">#{rank}</span>'
        f'      <div>'
        f'        <div class="sym-row"><span class="sym">{html.escape(item["symbol"])}</span><span class="sector">{html.escape(item["sector"])}</span> <span class="{tf_pill_cls}" style="font-size:0.64rem;padding:1px 7px;">{html.escape(fib_lbl)}</span></div>'
        f'        <div class="sub-row">'
        f'          <span class="ltp">₹{item["price"]:,.2f}</span>'
        f'          <span class="{chg_cls}">{item["chg1d"]:+.2f}%</span>'
        f'          <span class="{rs_cls}">{rs_lbl}</span>'
        f'          <span class="muted">RSI {item["rsi14"]:.1f}</span>'
        f'        </div>'
        f'      </div>'
        f'    </div>'
        f'    <div class="score-wrap">'
        f'      <div class="score-badge {badge_cls}">{sc}<span>/10</span></div>'
        f'      <div class="side-pill" style="color:{accent}">{html.escape(label)}</div>'
        f'    </div>'
        f'  </div>'
        f'  <div class="mid-row"><div class="tags">{tags_html}</div></div>'
        f'  {zone_bar}'
        f'  <div style="font-size:0.74rem;color:#cbd5e1;margin-bottom:7px;line-height:1.35;"><strong>Reason:</strong> {html.escape(item["reason"])}</div>'
        f'  <div class="levels-grid">'
        f'    <div><label>Fib 61.8 / 78.6</label><strong style="font-size:0.74rem;">₹{item["fib_618"]:,.1f} / ₹{item["fib_786"]:,.1f}</strong></div>'
        f'    <div><label>Stop-Loss</label><strong class="sl-txt">₹{item["sl"]:,.2f}</strong></div>'
        f'    <div><label>TP1 (Fib 38.2)</label><strong class="tp-txt">₹{item["tp1"]:,.2f}</strong></div>'
        f'    <div><label>TP2</label><strong class="tp-txt">₹{item["tp2"]:,.2f}</strong></div>'
        f'    <div><label>R:R</label><strong>1:{item["rr"]:.2f}</strong></div>'
        f'  </div>'
        f'  <div class="card-foot">'
        f'    <div>{html.escape(item["trigger_label"])} · {html.escape(item["last_bar"])}</div>'
        f'    <div><span class="tv-code">NSE:{html.escape(item["symbol"])}</span></div>'
        f'  </div>'
        f'</article>'
    )


def render_fib_panel(title: str, subtitle: str, items: list[dict[str, Any]], side: str) -> None:
    cards = "".join(build_fib_card_html(i, it, side) for i, it in enumerate(items, 1))
    if not cards:
        cards = '<div class="muted" style="padding:8px 2px;">No qualifying Fib 61.8–78.6 setups match this filter.</div>'
    st.markdown(
        f'<div class="col-panel">'
        f'  <div class="col-head {side}"><h3>{html.escape(title)}</h3><span class="col-sub">{html.escape(subtitle)}</span></div>'
        f'  {cards}'
        f'</div>',
        unsafe_allow_html=True,
    )


def build_wm_card_html(rank: int, item: dict[str, Any], side: str) -> str:
    key = "up" if side == "buy" else "down"
    d = item[key]
    sc = d["score"]
    badge_cls = "high" if sc >= 7 else ("mid" if sc >= 5 else "low")
    accent = "#22c55e" if side == "buy" else "#ef4444"
    label = "BO UP" if side == "buy" else "BD DOWN"
    cw_cls = "pos" if item["chg_w"] >= 0 else "neg"
    rs_cls = "pos" if item["rs3m"] >= 0 else "neg"
    tags_html = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in d["tags"])
    return (
        f'<article class="setup-card {side}">'
        f'  <div class="card-top">'
        f'    <div class="rank-sym">'
        f'      <span class="rank">#{rank}</span>'
        f'      <div>'
        f'        <div class="sym-row"><span class="sym">{html.escape(item["symbol"])}</span><span class="sector">{html.escape(item["sector"])}</span></div>'
        f'        <div class="sub-row">'
        f'          <span class="ltp">₹{item["price"]:,.2f}</span>'
        f'          <span class="{cw_cls}">1W {item["chg_w"]:+.2f}%</span>'
        f'          <span class="{rs_cls}">RS3M {item["rs3m"]:+.1f}%</span>'
        f'          <span class="muted">W-RSI {item["rsi_w"]:.1f}</span>'
        f'        </div>'
        f'      </div>'
        f'    </div>'
        f'    <div class="score-wrap">'
        f'      <div class="score-badge {badge_cls}">{sc}<span>/10</span></div>'
        f'      <div class="side-pill" style="color:{accent}">{label}</div>'
        f'    </div>'
        f'  </div>'
        f'  <div class="mid-row"><div class="tags">{tags_html}</div></div>'
        f'  <div style="font-size:0.74rem;color:#cbd5e1;margin-bottom:7px;line-height:1.35;"><strong>Reason:</strong> {html.escape(d["reason"])}</div>'
        f'  <div class="levels-grid">'
        f'    <div><label>Entry</label><strong>₹{d["entry"]:,.2f}</strong></div>'
        f'    <div><label>Stop-Loss</label><strong class="sl-txt">₹{d["sl"]:,.2f}</strong></div>'
        f'    <div><label>TP1 (1.5R)</label><strong class="tp-txt">₹{d["tp1"]:,.2f}</strong></div>'
        f'    <div><label>TP2 (2.5R)</label><strong class="tp-txt">₹{d["tp2"]:,.2f}</strong></div>'
        f'    <div><label>R:R</label><strong>1:{d["rr"]:.2f}</strong></div>'
        f'  </div>'
        f'  <div class="card-foot">'
        f'    <div>ATH {item["d_ath"]:+.1f}% · 52H {item["d_w52h"]:+.1f}% · 52L {item["d_w52l"]:+.1f}% · 4W Coil {item["w4_rng"]:.1f}%</div>'
        f'    <div><span class="tv-code">NSE:{html.escape(item["symbol"])}</span></div>'
        f'  </div>'
        f'</article>'
    )


def render_wm_panel(title: str, subtitle: str, items: list[dict[str, Any]], side: str) -> None:
    cards = "".join(build_wm_card_html(i, it, side) for i, it in enumerate(items, 1))
    if not cards:
        cards = '<div class="muted" style="padding:8px 2px;">No high-probability W/M setups found.</div>'
    st.markdown(
        f'<div class="col-panel">'
        f'  <div class="col-head {side}"><h3>{html.escape(title)}</h3><span class="col-sub">{html.escape(subtitle)}</span></div>'
        f'  {cards}'
        f'</div>',
        unsafe_allow_html=True,
    )


def build_pattern_card_html(rank: int, item: dict[str, Any], side: str) -> str:
    key = "up" if side == "buy" else "down"
    d = item[key]
    sc = d["score"]
    badge_cls = "high" if sc >= 7 else ("mid" if sc >= 5 else "low")
    accent = "#22c55e" if side == "buy" else "#ef4444"
    label = "UP" if side == "buy" else "DOWN"
    chg_cls = "pos" if item["chg1d"] >= 0 else "neg"
    rs_cls = "pos" if item["rs20"] >= 0 else "neg"
    tags_html = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in d["patterns"])
    return (
        f'<article class="setup-card {side}">'
        f'  <div class="card-top">'
        f'    <div class="rank-sym">'
        f'      <span class="rank">#{rank}</span>'
        f'      <div>'
        f'        <div class="sym-row"><span class="sym">{html.escape(item["symbol"])}</span><span class="sector">{html.escape(item["sector"])}</span></div>'
        f'        <div class="sub-row">'
        f'          <span class="ltp">₹{item["price"]:,.2f}</span>'
        f'          <span class="{chg_cls}">{item["chg1d"]:+.2f}%</span>'
        f'          <span class="{rs_cls}">RS20 {item["rs20"]:+.1f}%</span>'
        f'          <span class="muted">RSI {item["rsi14"]:.1f}</span>'
        f'        </div>'
        f'      </div>'
        f'    </div>'
        f'    <div class="score-wrap">'
        f'      <div class="score-badge {badge_cls}">{sc}<span>/10</span></div>'
        f'      <div class="side-pill" style="color:{accent}">{label}</div>'
        f'    </div>'
        f'  </div>'
        f'  <div class="mid-row"><div class="tags">{tags_html}</div></div>'
        f'  <div style="font-size:0.74rem;color:#cbd5e1;margin-bottom:7px;line-height:1.35;"><strong>Reason:</strong> {html.escape(d["reason"])}</div>'
        f'  <div class="levels-grid">'
        f'    <div><label>Entry</label><strong>₹{d["entry"]:,.2f}</strong></div>'
        f'    <div><label>Stop-Loss</label><strong class="sl-txt">₹{d["sl"]:,.2f}</strong></div>'
        f'    <div><label>TP1 (1.5R)</label><strong class="tp-txt">₹{d["tp1"]:,.2f}</strong></div>'
        f'    <div><label>TP2</label><strong class="tp-txt">₹{d["tp2"]:,.2f}</strong></div>'
        f'    <div><label>R:R</label><strong>1:{d["rr"]:.2f}</strong></div>'
        f'  </div>'
        f'  <div class="card-foot">'
        f'    <div>Up/Dn Vol {item["up_dn_vol"]:.2f}× · {html.escape(item["last_date"])}</div>'
        f'    <div><span class="tv-code">NSE:{html.escape(item["symbol"])}</span></div>'
        f'  </div>'
        f'</article>'
    )


def render_pattern_panel(title: str, subtitle: str, items: list[dict[str, Any]], side: str) -> None:
    cards = "".join(build_pattern_card_html(i, it, side) for i, it in enumerate(items, 1))
    if not cards:
        cards = '<div class="muted" style="padding:8px 2px;">No high-probability patterns found right now.</div>'
    st.markdown(
        f'<div class="col-panel">'
        f'  <div class="col-head {side}"><h3>{html.escape(title)}</h3><span class="col-sub">{html.escape(subtitle)}</span></div>'
        f'  {cards}'
        f'</div>',
        unsafe_allow_html=True,
    )


def build_n100_card_html(rank: int, item: dict[str, Any], side: str, score_key: str, plan_key: str, label: str) -> str:
    sc = item["scores"][score_key]
    p = item[plan_key]
    badge_cls = "high" if sc >= 7 else ("mid" if sc >= 5 else "low")
    accent = "#22c55e" if side == "buy" else "#ef4444"
    chg_cls = "pos" if item["chg1d"] >= 0 else "neg"
    rs_cls = "pos" if item["rs20"] >= 0 else "neg"
    uv_cls = "pos" if item["up_dn_vol"] >= 1.15 else ("neg" if item["up_dn_vol"] <= 0.85 else "muted")
    tags_src = item["tags_long"] if side == "buy" else item["tags_short"]
    tags_html = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in tags_src[:5]) or f'<span class="tag">{html.escape(label)}</span>'
    return (
        f'<article class="setup-card {side}">'
        f'  <div class="card-top">'
        f'    <div class="rank-sym">'
        f'      <span class="rank">#{rank}</span>'
        f'      <div>'
        f'        <div class="sym-row"><span class="sym">{html.escape(item["symbol"])}</span><span class="sector">{html.escape(item["sector"])}</span></div>'
        f'        <div class="sub-row">'
        f'          <span class="ltp">₹{item["price"]:,.2f}</span>'
        f'          <span class="{chg_cls}">{item["chg1d"]:+.2f}%</span>'
        f'          <span class="{rs_cls}">RS20 {item["rs20"]:+.1f}%</span>'
        f'          <span class="muted">RSI {item["rsi14"]:.1f}</span>'
        f'        </div>'
        f'      </div>'
        f'    </div>'
        f'    <div class="score-wrap">'
        f'      <div class="score-badge {badge_cls}">{sc}<span>/10</span></div>'
        f'      <div class="side-pill" style="color:{accent}">{html.escape(label)}</div>'
        f'    </div>'
        f'  </div>'
        f'  <div class="mid-row"><div class="tags">{tags_html}</div></div>'
        f'  <div class="levels-grid">'
        f'    <div><label>Entry</label><strong>₹{p["entry"]:,.2f}</strong></div>'
        f'    <div><label>Stop-Loss</label><strong class="sl-txt">₹{p["sl"]:,.2f}</strong></div>'
        f'    <div><label>TP1 (1.5R)</label><strong class="tp-txt">₹{p["tp1"]:,.2f}</strong></div>'
        f'    <div><label>TP2 / Roll</label><strong class="tp-txt">₹{p["tp2"]:,.2f}</strong></div>'
        f'    <div><label>R:R</label><strong>1:{p["rr"]:.2f}</strong></div>'
        f'  </div>'
        f'  <div class="card-foot">'
        f'    <div>60H {item["dist_60h_pct"]:+.1f}% · 60L {item["dist_60l_pct"]:+.1f}% · ATRr {item["atr_ratio"]:.2f} · <span class="{uv_cls}">Up/Dn {item["up_dn_vol"]:.2f}×</span></div>'
        f'    <div><span class="tv-code">NSE:{html.escape(item["symbol"])}</span></div>'
        f'  </div>'
        f'</article>'
    )


def render_n100_panel(title: str, subtitle: str, items: list[dict[str, Any]], side: str, score_key: str, plan_key: str, label: str) -> None:
    cards = "".join(build_n100_card_html(i, it, side, score_key, plan_key, label) for i, it in enumerate(items[:6], 1))
    if not cards:
        cards = '<div class="muted" style="padding:8px 2px;">No stocks currently match this trigger.</div>'
    st.markdown(
        f'<div class="col-panel">'
        f'  <div class="col-head {side}"><h3>{html.escape(title)}</h3><span class="col-sub">{html.escape(subtitle)}</span></div>'
        f'  {cards}'
        f'</div>',
        unsafe_allow_html=True,
    )


def inline_spark_svg(points: list[float], is_pos: bool) -> str:
    if len(points) < 2:
        return ""
    w, h = 104, 28
    mn, mx = min(points), max(points)
    span = (mx - mn) if mx > mn else 1.0
    coords = []
    for i, p in enumerate(points):
        x = (i / (len(points) - 1)) * (w - 4) + 2
        y = h - 3 - ((p - mn) / span) * (h - 6)
        coords.append(f"{x:.1f},{y:.1f}")
    color = "#22c55e" if is_pos else "#ef4444"
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}"><polyline fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round" points="{" ".join(coords)}"/></svg>'


def build_card_html(rank: int, item: dict[str, Any], side: str, mode: str) -> str:
    s = item[side]
    sc = s["score"]
    bd = s["breakdown"]
    badge_cls = "high" if sc >= 7 else ("mid" if sc >= 5 else "low")
    accent = "#22c55e" if side == "buy" else "#ef4444"
    chg_cls = "pos" if item["chg_pct"] >= 0 else "neg"
    tags_html = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in s["tags"]) or '<span class="tag">Watchlist</span>'
    spark = inline_spark_svg(item.get("spark", []), item["chg_pct"] >= 0)

    if mode == "intraday":
        rs_val = item["rs_vs_nifty"]
        rs_cls = "pos" if rs_val >= 0 else "neg"
        sub_extra = f'<span class="{rs_cls}">RS {rs_val:+.2f}%</span>'
        foot_left = f"15m:{bd['struct']}/2 · RS:{bd['rs']}/2 · Loc:{bd['loc']}/2 · 5m:{bd['trig']}/2 · RR:{bd['rr']}/2"
        foot_right = f"{html.escape(item['htf_bias'])} · Zone {item['zone_pct']:.0f}%"
    else:
        rs_val = item["rs20_vs_nifty"]
        rs_cls = "pos" if rs_val >= 0 else "neg"
        sub_extra = f'<span class="{rs_cls}">RS20 {rs_val:+.1f}%</span> <span class="muted">RSI {item["rsi14"]:.1f}</span>'
        foot_left = f"1D:{bd['struct']}/2 · RS20:{bd['rs']}/2 · MA/Loc:{bd['loc']}/2 · 1H:{bd['trig']}/2 · RR:{bd['rr']}/2"
        foot_right = f"EMA20 ₹{item['ema20']:,.2f} · {html.escape(item['horizon'])}"

    return (
        f'<article class="setup-card {side}">'
        f'  <div class="card-top">'
        f'    <div class="rank-sym">'
        f'      <span class="rank">#{rank}</span>'
        f'      <div>'
        f'        <div class="sym-row"><span class="sym">{html.escape(item["symbol"])}</span><span class="sector">{html.escape(item["sector"])}</span></div>'
        f'        <div class="sub-row">'
        f'          <span class="ltp">₹{item["price"]:,.2f}</span>'
        f'          <span class="{chg_cls}">{item["chg_pct"]:+.2f}%</span>'
        f'          {sub_extra}'
        f'        </div>'
        f'      </div>'
        f'    </div>'
        f'    <div class="score-wrap">'
        f'      <div class="score-badge {badge_cls}">{sc}<span>/10</span></div>'
        f'      <div class="side-pill" style="color:{accent}">{side.upper()}</div>'
        f'    </div>'
        f'  </div>'
        f'  <div class="mid-row"><div class="tags">{tags_html}</div><div class="spark">{spark}</div></div>'
        f'  <div class="levels-grid">'
        f'    <div><label>Entry</label><strong>₹{s["entry"]:,.2f}</strong></div>'
        f'    <div><label>Stop-Loss</label><strong class="sl-txt">₹{s["sl"]:,.2f}</strong></div>'
        f'    <div><label>TP1 (1.5R)</label><strong class="tp-txt">₹{s["tp1"]:,.2f}</strong></div>'
        f'    <div><label>TP2 / Target</label><strong class="tp-txt">₹{s["tp2"]:,.2f}</strong></div>'
        f'    <div><label>R:R</label><strong>1:{s["rr"]:.2f}</strong></div>'
        f'  </div>'
        f'  <div class="card-foot">'
        f'    <div>{foot_left}</div>'
        f'    <div><span>{foot_right}</span> &nbsp;<span class="tv-code">{html.escape(item["tv"])}</span></div>'
        f'  </div>'
        f'</article>'
    )


def render_column_panel(title: str, subtitle: str, items: list[dict[str, Any]], side: str, mode: str) -> None:
    cards = "".join(build_card_html(i, it, side, mode) for i, it in enumerate(items, 1))
    if not cards:
        cards = '<div class="muted">No qualifying setups found.</div>'
    panel = (
        f'<div class="col-panel">'
        f'  <div class="col-head {side}"><h3>{html.escape(title)}</h3><span class="col-sub">{html.escape(subtitle)}</span></div>'
        f'  {cards}'
        f'</div>'
    )
    st.markdown(panel, unsafe_allow_html=True)


def build_idx_pill(name: str, obj: dict[str, Any] | None) -> str:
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
        f'  <span class="idx-name">{name}</span>'
        f'  <span class="idx-px">₹{obj["price"]:,.2f}</span>'
        f'  <span class="{cls}">{obj["chg_pct"]:+.2f}%</span>'
        f'  <span class="bias-chip {bcls}">15m {obj["htf_bias"]}</span>'
        f'  {vwap_html}'
        f'</div>'
    )


# ── Header Controls ───────────────────────────────────────────────────────────
h_left, h_right = st.columns([2.6, 1.9], vertical_alignment="center")
with h_left:
    st.markdown(
        '<div class="hero-title">📈 NSE Market Structure Dashboard</div>'
        '<div class="hero-sub">NIFTY, BANKNIFTY &amp; NIFTY 100 · Intraday (5m/15m) · Swing (1H/1D) · Monthly · Patterns · W/M BO-BD</div>',
        unsafe_allow_html=True,
    )
with h_right:
    c_auto, c_src, c_btn = st.columns([1.25, 0.9, 1.1])
    with c_auto:
        auto_enabled = st.toggle(
            "Auto 5m (9–4)",
            value=True,
            help="Auto-refreshes every 5 minutes between 09:00–16:00 IST (Mon–Fri). Manual mode outside those hours.",
        )
    with c_src:
        src_choice = st.selectbox("Feed", ["auto", "yfinance", "fyers"], label_visibility="collapsed")
    with c_btn:
        if st.button("⟳ Refresh All", use_container_width=True, type="primary"):
            st.cache_data.clear()
            st.rerun()

now_ist = datetime.now(IST)
in_auto_hrs = is_auto_refresh_window(now_ist)
auto_active = auto_enabled and in_auto_hrs
if auto_active:
    mode_pill = '<span class="pill-green">● Auto-Refresh ON · Every 5 min (09:00–16:00 IST)</span>'
elif not in_auto_hrs:
    mode_pill = '<span class="pill-muted">⏸ Manual Mode · Outside 09:00–16:00 IST (Auto resumes 09:00 IST Mon–Fri)</span>'
else:
    mode_pill = '<span class="pill-amber">⏸ Auto-Refresh Paused (Manual)</span>'


def _render_intraday_body(src: str) -> None:
    with st.spinner("Scanning 36 NSE symbols on 5m / 15m..."):
        try:
            payload = run_intraday_scan(force_source=src)
        except Exception as exc:
            st.error(f"Intraday scan failed: {exc}")
            return

    st.markdown(
        f'{mode_pill} &nbsp; <span class="pill-blue">{html.escape(payload["market_status"])}</span> &nbsp; '
        f'<span class="muted" style="font-size:0.80rem;">Source: <strong>{html.escape(payload["data_source"])}</strong> · Updated {html.escape(payload["generated_at"])}</span>',
        unsafe_allow_html=True,
    )

    nifty = payload.get("nifty_summary")
    bn = payload.get("banknifty_summary")
    st.markdown(
        f'<div class="idx-bar">'
        f'  {build_idx_pill("NIFTY 50", nifty)}'
        f'  {build_idx_pill("BANKNIFTY", bn)}'
        f'  <div class="idx-pill"><span class="idx-name">Universe</span><span>{len(payload["all_stocks"])} symbols</span><span class="muted">Scores ≥ 7/10 = High Prob</span></div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    col_buy, col_sell = st.columns(2)
    with col_buy:
        render_column_panel("▲ Top 5 High-Probability BUY Setups", "15m Bull + Discount + Sweep/MSS", payload["top_5_buy"], "buy", "intraday")
    with col_sell:
        render_column_panel("▼ Top 5 High-Probability SELL Setups", "15m Bear + Premium + Sweep/MSS", payload["top_5_sell"], "sell", "intraday")

    st.markdown(f"#### Full Intraday Scanner ({len(payload['all_stocks'])})")
    f1, f2, f3 = st.columns([2, 1, 1])
    with f1:
        q = st.text_input("Search symbol or sector", placeholder="e.g. RELIANCE, Banks, IT", key="intra_q")
    with f2:
        bias_f = st.selectbox("15m Bias", ["ALL", "BULLISH", "BEARISH", "RANGE"], key="intra_b")
    with f3:
        sort_f = st.selectbox("Sort by", ["Buy Score", "Sell Score", "Strongest RS", "Weakest RS", "% Change"], key="intra_s")

    rows = []
    for r in payload["all_stocks"]:
        if q and (q.lower() not in r["symbol"].lower() and q.lower() not in r["sector"].lower()):
            continue
        if bias_f != "ALL" and r["htf_bias"] != bias_f:
            continue
        vdiff = r["price"] - r["vwap"]
        rows.append(
            {
                "Symbol": r["symbol"],
                "Sector": r["sector"],
                "LTP (₹)": r["price"],
                "% Chg": r["chg_pct"],
                "RS vs NIFTY": r["rs_vs_nifty"],
                "15m Bias": r["htf_bias"],
                "Zone %": r["zone_pct"],
                "VWAP (₹)": r["vwap"],
                "vs VWAP": f"▲ Above (+{vdiff:.2f})" if vdiff >= 0 else f"▼ Below ({vdiff:.2f})",
                "PDH": r["pdh"],
                "PDL": r["pdl"],
                "Buy /10": r["buy"]["score"],
                "Buy Entry": r["buy"]["entry"],
                "Buy SL": r["buy"]["sl"],
                "Buy R:R": r["buy"]["rr"],
                "Sell /10": r["sell"]["score"],
                "Sell Entry": r["sell"]["entry"],
                "Sell SL": r["sell"]["sl"],
                "Sell R:R": r["sell"]["rr"],
                "Last Bar": r["last_bar_ist"],
            }
        )
    df_tbl = pd.DataFrame(rows)
    if not df_tbl.empty:
        sort_map = {
            "Buy Score": ("Buy /10", False),
            "Sell Score": ("Sell /10", False),
            "Strongest RS": ("RS vs NIFTY", False),
            "Weakest RS": ("RS vs NIFTY", True),
            "% Change": ("% Chg", False),
        }
        cn, asc = sort_map[sort_f]
        st.dataframe(df_tbl.sort_values(by=cn, ascending=asc), use_container_width=True, hide_index=True, height=440)
    if payload["skipped_symbols"]:
        st.caption(f"Skipped: {', '.join(payload['skipped_symbols'])}")


@st.fragment(run_every=300)
def intraday_auto_fragment(src: str, enabled: bool) -> None:
    if not (enabled and is_auto_refresh_window()):
        st.rerun()
    _render_intraday_body(src)


tab_intra, tab_pos, tab_n100, tab_pat, tab_wm, tab_fib, tab_fib15, tab_comm, tab_paper, tab_deals = st.tabs([
    "⚡ Intraday (5m / 15m)",
    "📊 Positional Swing (1H / 1D)",
    "🗓 NIFTY 100 Monthly (15–30D)",
    "🕯 Patterns (1D / 1H)",
    "🚀 Weekly/Monthly BO-BD",
    "📐 Fib 61–78 (1H / 1D)",
    "⏱ Fib 15m (Intraday)",
    "🛢 MCX Commodity (INR)",
    "📝 Paper Trade & Report",
    "🏦 Bulk & Block Deals",
])

# ── TAB 1: INTRADAY (5m / 15m) ───────────────────────────────────────────────
with tab_intra:
    if auto_active:
        intraday_auto_fragment(src_choice, auto_enabled)
    else:
        _render_intraday_body(src_choice)

# ── TAB 2: POSITIONAL SWING (1H / 1D EQUITY) ─────────────────────────────────
with tab_pos:
    with st.spinner("Scanning 34 NSE equity stocks on 1H / 1D..."):
        try:
            pos_payload = run_positional_cached(force_source=src_choice)
        except Exception as exc:
            st.error(f"Positional scan failed: {exc}")
            st.stop()

    nb = pos_payload.get("nifty_benchmark") or {}
    nb_cls = "pos" if nb.get("ret20_pct", 0) >= 0 else "neg"
    nb_bcls = "bull" if nb.get("htf_bias") == "BULLISH" else ("bear" if nb.get("htf_bias") == "BEARISH" else "rng")
    st.markdown(
        f'<div class="idx-bar">'
        f'  <div class="idx-pill">'
        f'    <span class="idx-name">NIFTY 1D</span>'
        f'    <span class="idx-px">₹{(nb.get("price") or 0):,.2f}</span>'
        f'    <span class="{nb_cls}">{nb.get("ret20_pct", 0):+.2f}% (20D)</span>'
        f'    <span class="bias-chip {nb_bcls}">1D {html.escape(nb.get("htf_bias", "N/A"))}</span>'
        f'  </div>'
        f'  <div class="idx-pill">'
        f'    <span class="idx-name">Horizon</span><span>3–10 trading days</span>'
        f'    <span class="muted">{html.escape(pos_payload["data_source"])} · {html.escape(pos_payload["generated_at"])}</span>'
        f'  </div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    pcol_buy, pcol_sell = st.columns(2)
    with pcol_buy:
        render_column_panel("▲ Top 5 Positional Swing BUY (1H / 1D)", "1D Bull + EMA20/50 + 1H Sweep/MSS", pos_payload["top_5_buy"], "buy", "positional")
    with pcol_sell:
        render_column_panel("▼ Top 5 Positional Swing SELL (1H / 1D)", "1D Bear + EMA Reject + 1H Sweep/MSS", pos_payload["top_5_sell"], "sell", "positional")

    st.markdown(f"#### Full Equity Positional Scanner ({len(pos_payload['all_stocks'])})")
    pf1, pf2, pf3 = st.columns([2, 1, 1])
    with pf1:
        pq = st.text_input("Search equity or sector", placeholder="e.g. TCS, Auto, Pharma", key="pos_q")
    with pf2:
        pbias_f = st.selectbox("1D Bias", ["ALL", "BULLISH", "BEARISH", "RANGE"], key="pos_b")
    with pf3:
        psort_f = st.selectbox("Sort by", ["Swing Buy Score", "Swing Sell Score", "20D RS High", "20D RS Low", "RSI 14"], key="pos_s")

    prows = []
    for r in pos_payload["all_stocks"]:
        if pq and (pq.lower() not in r["symbol"].lower() and pq.lower() not in r["sector"].lower()):
            continue
        if pbias_f != "ALL" and r["htf_bias"] != pbias_f:
            continue
        prows.append(
            {
                "Symbol": r["symbol"],
                "Sector": r["sector"],
                "LTP (₹)": r["price"],
                "1D %": r["chg_pct"],
                "20D %": r["ret20_pct"],
                "RS20 vs NIFTY": r["rs20_vs_nifty"],
                "1D Bias": r["htf_bias"],
                "EMA20": r["ema20"],
                "EMA50": r["ema50"],
                "RSI14": r["rsi14"],
                "Zone %": r["zone_pct"],
                "Buy /10": r["buy"]["score"],
                "Buy Entry": r["buy"]["entry"],
                "Buy SL": r["buy"]["sl"],
                "Buy TP2": r["buy"]["tp2"],
                "Buy R:R": r["buy"]["rr"],
                "Sell /10": r["sell"]["score"],
                "Sell Entry": r["sell"]["entry"],
                "Sell SL": r["sell"]["sl"],
                "Sell TP2": r["sell"]["tp2"],
                "Sell R:R": r["sell"]["rr"],
                "Last 1H Bar": r["last_bar_ist"],
            }
        )
    df_ptbl = pd.DataFrame(prows)
    if not df_ptbl.empty:
        psort_map = {
            "Swing Buy Score": ("Buy /10", False),
            "Swing Sell Score": ("Sell /10", False),
            "20D RS High": ("RS20 vs NIFTY", False),
            "20D RS Low": ("RS20 vs NIFTY", True),
            "RSI 14": ("RSI14", False),
        }
        pcn, pasc = psort_map[psort_f]
        st.dataframe(df_ptbl.sort_values(by=pcn, ascending=pasc), use_container_width=True, hide_index=True, height=440)
    if pos_payload["skipped_symbols"]:
        st.caption(f"Skipped: {', '.join(pos_payload['skipped_symbols'])}")

# ── TAB 3: NIFTY 100 MONTHLY / BREAKOUT & PRE-MOVE COILS ─────────────────────
with tab_n100:
    with st.spinner("Scanning NIFTY 100 / Next 50 for breakouts, coils & reversals..."):
        try:
            n100 = run_nifty100_cached()
        except Exception as exc:
            st.error(f"NIFTY 100 scan failed: {exc}")
            st.stop()

    nf = n100.get("nifty") or {}
    r20_cls = "pos" if nf.get("ret20", 0) >= 0 else "neg"
    r60_cls = "pos" if nf.get("ret60", 0) >= 0 else "neg"
    st.markdown(
        f'<div class="idx-bar">'
        f'  <div class="idx-pill">'
        f'    <span class="idx-name">NIFTY 100 Benchmark</span>'
        f'    <span class="idx-px">₹{(nf.get("price") or 0):,.2f}</span>'
        f'    <span class="{r20_cls}">20D {nf.get("ret20", 0):+.2f}%</span>'
        f'    <span class="{r60_cls}">60D {nf.get("ret60", 0):+.2f}%</span>'
        f'  </div>'
        f'  <div class="idx-pill">'
        f'    <span class="idx-name">Analyzed</span><span>{n100["analyzed"]} stocks</span>'
        f'    <span class="muted">15–30D / Rollover Carry · {html.escape(n100["generated_at"])}</span>'
        f'  </div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    c1, c2 = st.columns(2)
    with c1:
        render_n100_panel(
            "▲ Recent & Near 60D Breakout (LONG Coil)",
            "Fresh break or ATR coil ≤ 3.8% below 60D High",
            (n100["recent_breakout_up"] + n100["near_breakout_up"])[:6],
            "buy", "bo_up", "long_plan", "BO LONG",
        )
    with c2:
        render_n100_panel(
            "▼ Recent & Near 60D Breakdown (SHORT)",
            "Fresh break or heavy distribution near 60D Low",
            (n100["recent_breakdown_dn"] + n100["near_breakdown_dn"])[:6],
            "sell", "bo_dn", "short_plan", "BD SHORT",
        )

    c3, c4 = st.columns(2)
    with c3:
        render_n100_panel(
            "▲ Bottom → Top Reversal (Accumulation LONG)",
            "Base Higher Low + EMA20 reclaim + rising volume",
            n100["bottom_to_top"],
            "buy", "b2t", "long_plan", "B→T LONG",
        )
    with c4:
        render_n100_panel(
            "▼ Top → Bottom Reversal (Distribution SHORT)",
            "Lower High + lost EMA20 + selling volume",
            n100["top_to_bottom"],
            "sell", "t2b", "short_plan", "T→B SHORT",
        )

    st.markdown(f"#### Full NIFTY 100 Monthly Scanner ({n100['analyzed']})")
    nf1, nf2, nf3 = st.columns([2, 1.2, 1])
    with nf1:
        nq = st.text_input("Search stock or sector", placeholder="e.g. ABB, POLYCAB, NBFC", key="n100_q")
    with nf2:
        nbucket = st.selectbox(
            "Setup Filter",
            ["ALL", "Near Breakout Up", "Recent Breakout Up", "Bottom→Top", "Top→Bottom", "Recent Breakdown", "Near Breakdown"],
            key="n100_f",
        )
    with nf3:
        nsort = st.selectbox("Sort by", ["BO Long Score", "BD Short Score", "Accum Vol (High)", "Distrib Vol (Low)", "RS20 High"], key="n100_s")

    nrows = []
    for r in n100["all_stocks"]:
        fl = r["flags"]
        if nq and (nq.lower() not in r["symbol"].lower() and nq.lower() not in r["sector"].lower()):
            continue
        if nbucket == "Near Breakout Up" and not fl["near_bo_up"]:
            continue
        if nbucket == "Recent Breakout Up" and not fl["fresh_bo_up"]:
            continue
        if nbucket == "Bottom→Top" and not fl["bottom_to_top"]:
            continue
        if nbucket == "Top→Bottom" and not fl["top_to_bottom"]:
            continue
        if nbucket == "Recent Breakdown" and not fl["fresh_bo_dn"]:
            continue
        if nbucket == "Near Breakdown" and not fl["near_bo_dn"]:
            continue
        sig = (
            "Fresh BO↑" if fl["fresh_bo_up"] else
            "Near BO↑" if fl["near_bo_up"] else
            "Bot→Top" if fl["bottom_to_top"] else
            "Fresh BD↓" if fl["fresh_bo_dn"] else
            "Near BD↓" if fl["near_bo_dn"] else
            "Top→Bot" if fl["top_to_bottom"] else "—"
        )
        nrows.append(
            {
                "Symbol": r["symbol"],
                "Sector": r["sector"],
                "Signal": sig,
                "LTP (₹)": r["price"],
                "1D %": r["chg1d"],
                "20D %": r["ret20"],
                "RS20": r["rs20"],
                "vs 60H %": r["dist_60h_pct"],
                "vs 60L %": r["dist_60l_pct"],
                "ATR Coil": r["atr_ratio"],
                "Up/Dn Vol": r["up_dn_vol"],
                "RSI14": r["rsi14"],
                "BO↑ /10": r["scores"]["bo_up"],
                "BD↓ /10": r["scores"]["bo_dn"],
                "L-SL": r["long_plan"]["sl"],
                "L-TP2": r["long_plan"]["tp2"],
                "S-SL": r["short_plan"]["sl"],
                "S-TP2": r["short_plan"]["tp2"],
                "Date": r["last_date"],
            }
        )
    df_n = pd.DataFrame(nrows)
    if not df_n.empty:
        nsmap = {
            "BO Long Score": ("BO↑ /10", False),
            "BD Short Score": ("BD↓ /10", False),
            "Accum Vol (High)": ("Up/Dn Vol", False),
            "Distrib Vol (Low)": ("Up/Dn Vol", True),
            "RS20 High": ("RS20", False),
        }
        ncn, nasc = nsmap[nsort]
        st.dataframe(df_n.sort_values(by=ncn, ascending=nasc), use_container_width=True, hide_index=True, height=460)
    if n100["skipped"]:
        st.caption(f"Skipped: {', '.join(n100['skipped'])}")

# ── TAB 4: PRICE ACTION & CHART PATTERNS (1D / 1H) ───────────────────────────
with tab_pat:
    with st.spinner("Scanning NIFTY 100 for DB Bottom/Top, Flag-Pole, Stars & Hammers (1D/1H)..."):
        try:
            pat = run_patterns_cached()
        except Exception as exc:
            st.error(f"Pattern scan failed: {exc}")
            st.stop()

    pnf = pat.get("nifty") or {}
    st.markdown(
        f'<div class="idx-bar">'
        f'  <div class="idx-pill"><span class="idx-name">Tier 1: High Probability</span>'
        f'    <span class="pos">{len(pat["high_prob_up"])} UP</span> · <span class="neg">{len(pat["high_prob_down"])} DOWN</span>'
        f'    <span class="muted">Score ≥ 6/10</span>'
        f'  </div>'
        f'  <div class="idx-pill"><span class="idx-name">NIFTY 20D</span>'
        f'    <span class="{"pos" if pnf.get("ret20", 0) >= 0 else "neg"}">{pnf.get("ret20", 0):+.2f}%</span>'
        f'    <span class="muted">{pat["analyzed"]} stocks · {html.escape(pat["generated_at"])}</span>'
        f'  </div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    st.markdown("#### ⭐ High-Probability Patterns (Top 10 UP & Top 10 DOWN)")
    pp1, pp2 = st.columns(2)
    with pp1:
        render_pattern_panel(
            f"▲ Top {len(pat['high_prob_up'])} High-Probability UP",
            "DB Bottom · Flag-Pole Bull · Morning Star · Bottom Hammer",
            pat["high_prob_up"],
            "buy",
        )
    with pp2:
        render_pattern_panel(
            f"▼ Top {len(pat['high_prob_down'])} High-Probability DOWN",
            "DB Top · Flag-Pole Bear · Evening Star · Top Hammer",
            pat["high_prob_down"],
            "sell",
        )

    st.divider()
    st.markdown("#### 👀 Other Possibilities (Separate UP & DOWN Watchlists)")
    op1, op2 = st.columns(2)
    with op1:
        st.markdown(f"##### ▲ Other UP Possibilities ({len(pat['other_up'])})")
        if pat["other_up"]:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Symbol": r["symbol"],
                        "Score": f"{r['up']['score']}/10",
                        "LTP (₹)": r["price"],
                        "Patterns": ", ".join(r["up"]["patterns"][:3]),
                        "Reason": r["up"]["reason"],
                        "SL": r["up"]["sl"],
                        "TP2": r["up"]["tp2"],
                    }
                    for r in pat["other_up"]
                ]),
                use_container_width=True,
                hide_index=True,
                height=360,
            )
        else:
            st.info("No other UP possibilities.")
    with op2:
        st.markdown(f"##### ▼ Other DOWN Possibilities ({len(pat['other_down'])})")
        if pat["other_down"]:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Symbol": r["symbol"],
                        "Score": f"{r['down']['score']}/10",
                        "LTP (₹)": r["price"],
                        "Patterns": ", ".join(r["down"]["patterns"][:3]),
                        "Reason": r["down"]["reason"],
                        "SL": r["down"]["sl"],
                        "TP2": r["down"]["tp2"],
                    }
                    for r in pat["other_down"]
                ]),
                use_container_width=True,
                hide_index=True,
                height=360,
            )
        else:
            st.info("No other DOWN possibilities.")
    if pat["skipped"]:
        st.caption(f"Skipped: {', '.join(pat['skipped'])}")

# ── TAB 5: WEEKLY / MONTHLY BREAKOUT & BREAKDOWN ─────────────────────────────
with tab_wm:
    with st.spinner("Scanning NIFTY 100 on Weekly (1W) & Monthly (1M) timeframes..."):
        try:
            wm = run_wm_cached()
        except Exception as exc:
            st.error(f"Weekly/Monthly scan failed: {exc}")
            st.stop()

    wnf = wm.get("nifty") or {}
    st.markdown(
        f'<div class="idx-bar">'
        f'  <div class="idx-pill"><span class="idx-name">Tier 1: High Probability</span>'
        f'    <span class="pos">{len(wm["high_prob_up"])} BO UP</span> · <span class="neg">{len(wm["high_prob_down"])} BD DOWN</span>'
        f'    <span class="muted">Score ≥ 5/10 · 1W / 1M</span>'
        f'  </div>'
        f'  <div class="idx-pill"><span class="idx-name">NIFTY 3M</span>'
        f'    <span class="{"pos" if wnf.get("ret3m", 0) >= 0 else "neg"}">{wnf.get("ret3m", 0):+.2f}%</span>'
        f'    <span class="muted">{wm["analyzed"]} stocks · {html.escape(wm["generated_at"])}</span>'
        f'  </div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    st.markdown("#### ⭐ High-Probability Weekly / Monthly BO & BD (Top 10 UP & Top 10 DOWN)")
    wc1, wc2 = st.columns(2)
    with wc1:
        render_wm_panel(
            f"▲ Top {len(wm['high_prob_up'])} Weekly / Monthly BO (UP)",
            "ATH · 12M/6M · 52W/26W Breakouts & Coils",
            wm["high_prob_up"],
            "buy",
        )
    with wc2:
        render_wm_panel(
            f"▼ Top {len(wm['high_prob_down'])} Weekly / Monthly BD (DOWN)",
            "12M/6M · 52W/26W Breakdowns & Coils",
            wm["high_prob_down"],
            "sell",
        )

    st.divider()
    st.markdown("#### 👀 Other Weekly / Monthly Possibilities (Separate Tables)")
    wo1, wo2 = st.columns(2)
    with wo1:
        st.markdown(f"##### ▲ Other UP Possibilities ({len(wm['other_up'])})")
        if wm["other_up"]:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Symbol": r["symbol"],
                        "Score": f"{r['up']['score']}/10",
                        "LTP (₹)": r["price"],
                        "Signals": ", ".join(r["up"]["tags"][:3]),
                        "Reason": r["up"]["reason"],
                        "SL": r["up"]["sl"],
                        "TP2": r["up"]["tp2"],
                    }
                    for r in wm["other_up"]
                ]),
                use_container_width=True,
                hide_index=True,
                height=340,
            )
        else:
            st.info("No other UP possibilities.")
    with wo2:
        st.markdown(f"##### ▼ Other DOWN Possibilities ({len(wm['other_down'])})")
        if wm["other_down"]:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Symbol": r["symbol"],
                        "Score": f"{r['down']['score']}/10",
                        "LTP (₹)": r["price"],
                        "Signals": ", ".join(r["down"]["tags"][:3]),
                        "Reason": r["down"]["reason"],
                        "SL": r["down"]["sl"],
                        "TP2": r["down"]["tp2"],
                    }
                    for r in wm["other_down"]
                ]),
                use_container_width=True,
                hide_index=True,
                height=340,
            )
        else:
            st.info("No other DOWN possibilities.")
    if wm["skipped"]:
        st.caption(f"Skipped: {', '.join(wm['skipped'])}")

# ── TAB 6: FIBONACCI 61.8% - 78.6% GOLDEN POCKET (1H / 1D) ───────────────────
with tab_fib:
    _sync_streamlit_secrets_to_env()
    with st.spinner("Scanning NIFTY 100 for Fib 61.8%–78.6% Golden Pocket setups (1H/1D)..."):
        try:
            fib = run_fib_cached()
        except Exception as exc:
            st.error(f"Fib 61–78 scan failed: {exc}")
            st.stop()

    sync_st = ns.status_summary()
    top_l, top_r = st.columns([1.8, 2.7], vertical_alignment="center")
    with top_l:
        tf_filt = st.radio("Timeframe filter", ["All (1D + 1H)", "1D only", "1H only"], horizontal=True, label_visibility="collapsed", key="fib_tf")
    with top_r:
        b_gs, b_tg, b_pt = st.columns(3)
        with b_gs:
            if st.button("📤 Sync Google Sheet", use_container_width=True, key="fib_gs_btn"):
                try:
                    res = ns.sync_fib_to_google_sheet(fib)
                    st.success(f"Synced {res['rows_written']} rows → {res['sheet_title']} ({res['worksheet']})")
                except Exception as exc:
                    st.warning(f"Google Sheet setup needed: {exc}")
        with b_tg:
            if st.button("📲 Send Telegram Alert", use_container_width=True, key="fib_tg_btn"):
                try:
                    res = ns.send_telegram_fib_alert(fib, force=True)
                    st.success("Telegram alert sent!" if not res.get("skipped") else res.get("reason", "Skipped"))
                except Exception as exc:
                    st.warning(f"Telegram setup needed: {exc}")
        with b_pt:
            if st.button("🤖 Paper-Trade Fib (1D/1H/15m)", use_container_width=True, key="fib_pt_all_btn"):
                cnts = pt.auto_log_fib_paper_trades(fib_payload=fib, timeframes=("1D", "1H", "15m"))
                pt.generate_general_report(export_files=True)
                st.success(f"Logged — FIB_1D: {cnts['FIB_1D']} · FIB_1H: {cnts['FIB_1H']} · FIB_15M: {cnts['FIB_15M']}")

    gs_badge = '<span class="pill-green">● Sheet Ready</span>' if sync_st["google_sheets_ready"] else '<span class="pill-muted">Sheet: Add .env keys</span>'
    tg_badge = '<span class="pill-green">● Telegram Ready</span>' if sync_st["telegram_ready"] else '<span class="pill-muted">Telegram: Add .env keys</span>'

    def _flt(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if tf_filt == "1D only":
            return [x for x in items if x["tf"] == "1D"]
        if tf_filt == "1H only":
            return [x for x in items if x["tf"] == "1H"]
        return items

    hp_up_f = _flt(fib["high_prob_up"])
    hp_dn_f = _flt(fib["high_prob_down"])
    ot_up_f = _flt(fib["other_up"])
    ot_dn_f = _flt(fib["other_down"])

    st.markdown(
        f'<div class="idx-bar">'
        f'  <div class="idx-pill"><span class="idx-name">Golden Pocket 61.8%–78.6%</span>'
        f'    <span class="pos">{len(hp_up_f)} UP (BO)</span> · <span class="neg">{len(hp_dn_f)} DOWN (BD)</span>'
        f'    <span class="muted">{fib["analyzed"]} stocks · {html.escape(fib["generated_at"])}</span>'
        f'  </div>'
        f'  <div class="idx-pill">{gs_badge} {tg_badge}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    fc1, fc2 = st.columns(2)
    with fc1:
        render_fib_panel(
            f"▲ Top {len(hp_up_f)} Fib 61–78 BUY (Ready for BO)",
            "Amber bar = 61.8%–78.6% zone · Candle + Trigger",
            hp_up_f,
            "buy",
        )
    with fc2:
        render_fib_panel(
            f"▼ Top {len(hp_dn_f)} Fib 61–78 SELL (Ready for BD)",
            "Amber bar = 61.8%–78.6% zone · Candle + Trigger",
            hp_dn_f,
            "sell",
        )

    st.divider()
    st.markdown("#### 👀 Other Fib 61–78 Watchlist Possibilities (Separate Tables)")
    fo1, fo2 = st.columns(2)
    with fo1:
        st.markdown(f"##### ▲ Other UP Watchlist ({len(ot_up_f)})")
        if ot_up_f:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Symbol": r["symbol"], "TF": r["tf"], "Score": f"{r['score']}/10",
                        "Status": r["status"], "Ret %": r["ret_pct"], "Fib61.8": r["fib_618"],
                        "Fib78.6": r["fib_786"], "LTP": r["price"], "Candles": ", ".join(r["patterns"][:2]),
                        "Reason": r["reason"],
                    }
                    for r in ot_up_f
                ]),
                use_container_width=True, hide_index=True, height=340,
            )
        else:
            st.info("No other UP Fib setups for this filter.")
    with fo2:
        st.markdown(f"##### ▼ Other DOWN Watchlist ({len(ot_dn_f)})")
        if ot_dn_f:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Symbol": r["symbol"], "TF": r["tf"], "Score": f"{r['score']}/10",
                        "Status": r["status"], "Ret %": r["ret_pct"], "Fib61.8": r["fib_618"],
                        "Fib78.6": r["fib_786"], "LTP": r["price"], "Candles": ", ".join(r["patterns"][:2]),
                        "Reason": r["reason"],
                    }
                    for r in ot_dn_f
                ]),
                use_container_width=True, hide_index=True, height=340,
            )
        else:
            st.info("No other DOWN Fib setups for this filter.")
    if fib["skipped"]:
        st.caption(f"Skipped: {', '.join(fib['skipped'])}")

# ── TAB 6B: FIBONACCI 61.8% - 78.6% — 15m INTRADAY GOLDEN POCKET ──────────────
with tab_fib15:
    with st.spinner("Scanning NIFTY 100 on 15m for Golden Pocket 61.8%–78.6% setups..."):
        try:
            f15 = run_fib_15m_cached()
        except Exception as exc:
            st.error(f"Fib 15m scan failed: {exc}")
            f15 = {"high_prob_up": [], "high_prob_down": [], "other_up": [], "other_down": [], "analyzed": 0, "skipped": [], "nifty_day_chg": 0.0, "generated_at": ""}

    f15_l, f15_r = st.columns([2.0, 2.5], vertical_alignment="center")
    with f15_l:
        nd_cls = "pos" if f15.get("nifty_day_chg", 0) >= 0 else "neg"
        st.markdown(
            f'<div class="idx-bar" style="margin:0;">'
            f'  <div class="idx-pill"><span class="pill-amber">15m FIB</span>'
            f'    <span class="pos">{len(f15.get("high_prob_up", []))} UP (BO)</span> · <span class="neg">{len(f15.get("high_prob_down", []))} DOWN (BD)</span>'
            f'    <span class="{nd_cls}">NIFTY {f15.get("nifty_day_chg", 0):+.2f}%</span>'
            f'    <span class="muted">{f15.get("analyzed", 0)} stocks · {html.escape(f15.get("generated_at", ""))}</span>'
            f'  </div>'
            f'</div>',
            unsafe_allow_html=True,
        )
    with f15_r:
        fb1, fb2, fb3 = st.columns(3)
        with fb1:
            if st.button("🤖 Paper-Trade 15m Fib", use_container_width=True, type="primary", key="f15_pt_btn"):
                cnts = pt.auto_log_fib_paper_trades(fib_payload=f15, timeframes=("15m",))
                pt.generate_general_report(export_files=True)
                st.success(f"Logged {cnts['FIB_15M']} trade(s) → FIB_15M (Tab 8)!")
        with fb2:
            if st.button("🤖 Paper-Trade 1D/1H/15m", use_container_width=True, key="f15_pt_all_btn"):
                fib_full = run_fib_cached()
                cnts = pt.auto_log_fib_paper_trades(fib_payload=fib_full, timeframes=("1D", "1H", "15m"))
                pt.generate_general_report(export_files=True)
                st.success(f"FIB_1D: {cnts['FIB_1D']} · FIB_1H: {cnts['FIB_1H']} · FIB_15M: {cnts['FIB_15M']}")
        with fb3:
            if st.button("🔄 Refresh 15m", use_container_width=True, key="f15_ref_btn"):
                run_fib_15m_cached.clear()
                st.rerun()

    st.write("")
    fc15_1, fc15_2 = st.columns(2)
    with fc15_1:
        render_fib_panel(
            f"▲ Top {len(f15.get('high_prob_up', []))} 15m FIB BUY (Ready for BO)",
            "15m Intraday 61.8%–78.6% zone · Auto SqOff 15:10 IST",
            f15.get("high_prob_up", []),
            "buy",
        )
    with fc15_2:
        render_fib_panel(
            f"▼ Top {len(f15.get('high_prob_down', []))} 15m FIB SELL (Ready for BD)",
            "15m Intraday 61.8%–78.6% zone · Auto SqOff 15:10 IST",
            f15.get("high_prob_down", []),
            "sell",
        )

    st.divider()
    st.markdown("#### 👀 Other 15m FIB Watchlist Possibilities")
    f15o1, f15o2 = st.columns(2)
    with f15o1:
        ou15 = f15.get("other_up", [])
        st.markdown(f"##### ▲ Other 15m UP ({len(ou15)})")
        if ou15:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Label": r.get("fib_label", "15m FIB"), "Symbol": r["symbol"], "Score": f"{r['score']}/10",
                        "Status": r["status"], "Ret %": r["ret_pct"], "Fib61.8": r["fib_618"],
                        "Fib78.6": r["fib_786"], "LTP": r["price"], "Candles": ", ".join(r["patterns"][:2]),
                        "Trigger": r["trigger_label"], "Last Bar": r["last_bar"],
                    }
                    for r in ou15
                ]),
                use_container_width=True, hide_index=True, height=320,
            )
        else:
            st.info("No other 15m UP Fib setups right now.")
    with f15o2:
        od15 = f15.get("other_down", [])
        st.markdown(f"##### ▼ Other 15m DOWN ({len(od15)})")
        if od15:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Label": r.get("fib_label", "15m FIB"), "Symbol": r["symbol"], "Score": f"{r['score']}/10",
                        "Status": r["status"], "Ret %": r["ret_pct"], "Fib61.8": r["fib_618"],
                        "Fib78.6": r["fib_786"], "LTP": r["price"], "Candles": ", ".join(r["patterns"][:2]),
                        "Trigger": r["trigger_label"], "Last Bar": r["last_bar"],
                    }
                    for r in od15
                ]),
                use_container_width=True, hide_index=True, height=320,
            )
        else:
            st.info("No other 15m DOWN Fib setups right now.")
    if f15.get("skipped"):
        st.caption(f"Skipped: {', '.join(f15['skipped'])}")

# ── TAB 7: INDIAN MCX COMMODITY (GOLD, SILVER, CRUDEOIL, NATURALGAS — INR ₹) ──
with tab_comm:
    with st.spinner("Scanning Indian MCX Gold, Silver, Crude Oil & Natural Gas (1H / 1D)..."):
        try:
            comm = run_commodity_cached(force_source=src_choice)
        except Exception as exc:
            st.error(f"MCX Commodity scan failed: {exc}")
            st.stop()

    cm_l, cm_r = st.columns([2.4, 1.8], vertical_alignment="center")
    with cm_l:
        st.markdown(
            f'<div class="idx-bar" style="margin:0;">'
            f'  <div class="idx-pill"><span class="idx-name">🇮🇳 {html.escape(comm["market"])}</span>'
            f'    <span class="muted">{html.escape(comm["data_source"])} · {html.escape(comm["generated_at"])}</span>'
            f'  </div>'
            f'</div>',
            unsafe_allow_html=True,
        )
    with cm_r:
        mb1, mb2 = st.columns(2)
        with mb1:
            if st.button("🤖 Paper-Trade MCX", use_container_width=True, key="mcx_pt_btn"):
                cnt = 0
                for r in comm.get("items", []):
                    if r["bias"] != "NEUTRAL":
                        tid = pt.add_paper_trade(
                            "INTRADAY", "Tab 7: MCX Commodity", r["symbol"],
                            "BUY" if r["side"] == "buy" else "SELL",
                            r["entry"], r["sl"], r["tp1"], r["tp2"], r["rr"], r["score"],
                            f"MCX 1H | {r['reason']}",
                        )
                        if tid:
                            cnt += 1
                st.success(f"Added {cnt} MCX paper trade(s) to Tab 8!")
        with mb2:
            if st.button("📲 Telegram MCX", use_container_width=True, key="mcx_tg_btn"):
                try:
                    ns.send_telegram_commodity_alert(comm)
                    st.success("MCX Telegram alert sent!")
                except Exception as exc:
                    st.warning(f"Telegram error: {exc}")

    items = comm.get("items", [])
    st.write("")
    if len(items) >= 2:
        cc1, cc2 = st.columns(2)
        for i, item in enumerate(items):
            with (cc1 if i % 2 == 0 else cc2):
                st.markdown(build_commodity_card_html(item), unsafe_allow_html=True)
    else:
        for item in items:
            st.markdown(build_commodity_card_html(item), unsafe_allow_html=True)

    st.markdown("#### Side-by-Side MCX India Commodity Summary (INR ₹)")
    st.dataframe(
        pd.DataFrame([
            {
                "Commodity": r["name"],
                "Contract": r["contract"],
                "LTP (INR)": f"₹{r['price']:,.{r['decimals']}f} ({r['unit']})",
                "1H %": r["chg_1h"],
                "Day %": r["chg_day"],
                "1D Bias": r["d_bias"],
                "1H Bias": r["bias"],
                "Score": f"{r['score']}/10",
                "VWAP": f"{'▲' if r['vwap_diff']>=0 else '▼'} ₹{r['vwap']:,.{r['decimals']}f}",
                "MACD Div": r["div_label"],
                "BO / BD": r["bo_status"],
                "Fib 61-78": r["fib_label"],
                "Patterns": ", ".join(r["patterns"]) or "None",
                "SL": f"₹{r['sl']:,.{r['decimals']}f}",
                "TP2": f"₹{r['tp2']:,.{r['decimals']}f}",
            }
            for r in items
        ]),
        use_container_width=True,
        hide_index=True,
    )
    if not comm.get("exact_mcx"):
        st.info(
            "Currently showing **Est. MCX INR Parity** (converted from live global futures × USD/INR) because today's FYERS token isn't active yet. "
            "Log into **FYERS API v3** (`fyers_token.json`) for **100% exact MCX futures INR candles** (`MCX:GOLD27FEBFUT`, `SILVER`, `CRUDEOIL`, `NATURALGAS`) — free!"
        )

# ── TAB 8: AUTO PAPER TRADE (BTST/STBT, INTRADAY, POSITIONAL) & GENERAL REPORT ─
with tab_paper:
    st.markdown(
        '<div class="idx-bar">'
        '  <div class="idx-pill"><span class="idx-name">Auto Paper Trading (Simulated)</span>'
        '    <span>BTST/STBT · Intraday · Positional</span>'
        '    <span class="muted">Zero real broker orders · Auto SL / TP1 (50% + BE) / TP2 / 15:10 SqOff</span>'
        '  </div>'
        '</div>',
        unsafe_allow_html=True,
    )

    a1, a2, a3, a4 = st.columns([1.1, 1.5, 1.5, 1.2], vertical_alignment="center")
    with a1:
        risk_inr = st.number_input("Risk / Trade (₹)", min_value=500, max_value=100000, value=5000, step=500, key="pt_risk")
    with a2:
        if st.button("🤖 Auto-Log All Suggestions", use_container_width=True, type="primary", key="pt_log_btn"):
            added = pt.auto_log_all_suggestions(risk_inr=float(risk_inr))
            pt.generate_general_report(export_files=True)
            st.success(f"Logged — BTST/STBT: {added['BTST/STBT']} · Intraday: {added['INTRADAY']} · Positional: {added['POSITIONAL']}")
    with a3:
        if st.button("🔄 Check Live Prices & SL/TP", use_container_width=True, key="pt_upd_btn"):
            with st.spinner("Checking live prices for all open paper trades..."):
                st_upd = pt.update_live_prices()
                pt.generate_general_report(export_files=True)
            st.success(f"Checked {st_upd['checked']} · TP1: {st_upd['tp1_hits']} · TP2: {st_upd['tp2_hits']} · SL: {st_upd['sl_hits']} · SqOff: {st_upd['sqoff']}")
    with a4:
        rep_dl = pt.generate_general_report(export_files=True)
        csv_bytes = pt.CSV_REPORT.read_bytes() if pt.CSV_REPORT.exists() else b""
        st.download_button("📥 Download CSV", data=csv_bytes, file_name="paper_trade_report.csv", mime="text/csv", use_container_width=True)

    rep = pt.generate_general_report(export_files=False)
    ov = rep["overall"]
    k1, k2, k3, k4, k5, k6 = st.columns(6)
    k1.metric("Total Trades", ov["total"], f"{ov['open']} Open / {ov['closed']} Closed", delta_color="off")
    k2.metric("Win Rate", f"{ov['win_rate']:.1f}%", f"{ov['wins']}W / {ov['losses']}L", delta_color="off")
    k3.metric("Realized P&L", f"₹{ov['realized_pnl']:+,.0f}")
    k4.metric("Unrealized MTM", f"₹{ov['unrealized_pnl']:+,.0f}")
    k5.metric("Net Total P&L", f"₹{ov['net_pnl']:+,.0f}")
    k6.metric("Profit Factor", f"{ov['profit_factor']:.2f}", f"Best: {ov['best_trade']}", delta_color="off")

    st.markdown("#### General Report — Breakdown by Strategy Book")
    cat_df = pd.DataFrame([
        {
            "Book": cat,
            "Total": s["total"],
            "Open": s["open"],
            "Closed": s["closed"],
            "Wins": s["wins"],
            "Losses": s["losses"],
            "Win %": s["win_rate"],
            "Realized (₹)": s["realized_pnl"],
            "MTM (₹)": s["unrealized_pnl"],
            "Net P&L (₹)": s["net_pnl"],
            "PF": s["profit_factor"],
            "Best Trade": s["best_trade"],
            "Worst Trade": s["worst_trade"],
        }
        for cat, s in rep["by_category"].items()
    ])
    st.dataframe(cat_df, use_container_width=True, hide_index=True)

    pf1, pf2 = st.columns([1.2, 1.2])
    with pf1:
        cat_filt = st.selectbox("Filter Book", ["ALL", "BTST/STBT", "INTRADAY", "POSITIONAL", "FIB_1D", "FIB_1H", "FIB_15M"], key="pt_cat_f")
    with pf2:
        stat_filt = st.selectbox("Filter Status", ["ALL", "OPEN", "TP1_HIT", "TP2_HIT", "SL_HIT", "SQOFF", "CLOSED"], key="pt_st_f")

    all_t = pt.list_trades(category=cat_filt, status=stat_filt)
    open_t = [t for t in all_t if t["status"] in ("OPEN", "TP1_HIT")]
    closed_t = [t for t in all_t if t["status"] not in ("OPEN", "TP1_HIT")]

    st.markdown(f"#### 🟢 Active Open Paper Trades ({len(open_t)})")
    if open_t:
        st.dataframe(
            pd.DataFrame([
                {
                    "ID": f"#{t['id']}",
                    "Book": t["category"],
                    "Symbol": t["symbol"],
                    "Side": t["side"],
                    "Qty (Rem)": f"{t['qty']} ({t['rem_qty']})",
                    "Entry": t["entry_price"],
                    "LTP": t["last_ltp"],
                    "SL": t["current_sl"],
                    "TP1": t["tp1"],
                    "TP2": t["tp2"],
                    "R:R": f"1:{t['rr']:.2f}",
                    "Status": t["status"],
                    "MTM (₹)": t["unrealized_pnl"],
                    "Trade Time": t["entry_time_ist"],
                    "Comment / Reason": t["comment"],
                }
                for t in open_t
            ]),
            use_container_width=True,
            hide_index=True,
            height=300,
        )
        with st.expander("Manual Close an Open Trade"):
            mc1, mc2, mc3 = st.columns([1.2, 1, 2])
            with mc1:
                close_id = st.selectbox("Trade ID", [t["id"] for t in open_t], format_func=lambda x: f"#{x}", key="pt_cid")
            with mc2:
                close_px = st.number_input("Exit Px (0=LTP)", min_value=0.0, value=0.0, key="pt_cpx")
            with mc3:
                close_note = st.text_input("Optional comment", placeholder="e.g. Profit booked early", key="pt_cnote")
            if st.button("Close Selected Trade", key="pt_cbtn"):
                if pt.close_trade_manual(int(close_id), exit_price=close_px if close_px > 0 else None, note=close_note):
                    pt.generate_general_report(export_files=True)
                    st.success(f"Closed trade #{close_id}")
                    st.rerun()
    else:
        st.info("No open paper trades yet — click **🤖 Auto-Log All Suggestions** above to populate BTST/STBT, Intraday & Positional trades.")

    st.markdown(f"#### 📘 Closed Trade Journal ({len(closed_t)})")
    if closed_t:
        st.dataframe(
            pd.DataFrame([
                {
                    "ID": f"#{t['id']}",
                    "Book": t["category"],
                    "Symbol": t["symbol"],
                    "Side": t["side"],
                    "Qty": t["qty"],
                    "Entry": t["entry_price"],
                    "Exit": t["exit_price"],
                    "SL": t["orig_sl"],
                    "TP1": t["tp1"],
                    "TP2": t["tp2"],
                    "Status": t["status"],
                    "Realized (₹)": t["realized_pnl"],
                    "Entry Time": t["entry_time_ist"],
                    "Exit Time": t["exit_time_ist"],
                    "Comment / Reason": t["comment"],
                }
                for t in closed_t
            ]),
            use_container_width=True,
            hide_index=True,
            height=280,
        )
    else:
        st.caption("No closed trades yet — trades auto-close when SL, TP2, or 15:10 IST Intraday square-off hits.")

    with st.expander("Danger Zone — Reset Paper Trade Journal"):
        if st.button("🗑 Clear All Paper Trades", key="pt_reset_btn"):
            pt.reset_all_trades()
            pt.generate_general_report(export_files=True)
            st.warning("All paper trades cleared.")
            st.rerun()

# ── TAB 9: PURE OFFICIAL NSE BULK & BLOCK DEALS (DAILY UPDATE ONCE) ──────────
with tab_deals:
    st.markdown(
        '<div class="idx-bar">'
        '  <div class="idx-pill"><span class="idx-name">Pure NSE Bulk &amp; Block Deals</span>'
        '    <span>100% Verbatim Exchange Disclosures</span>'
        '    <span class="muted">Zero edited/mocked rows · Auto-updates once daily (re-checks after 18:30 IST)</span>'
        '  </div>'
        '</div>',
        unsafe_allow_html=True,
    )

    dc1, dc2, dc3, dc4, dc5 = st.columns([1.6, 0.9, 1.0, 1.25, 1.15], vertical_alignment="bottom")
    with dc1:
        deal_q = st.text_input("Search Symbol / Security / Client", placeholder="e.g. DIVISLAB, SBI, VALIANT", key="bb_q")
    with dc2:
        deal_bs = st.selectbox("Buy / Sell", ["ALL", "BUY", "SELL"], key="bb_bs")
    with dc3:
        deal_uni = st.selectbox("Universe", ["ALL", "NIFTY 100 Only"], key="bb_uni")
    with dc4:
        force_bb = st.button("🔄 Refresh from NSE", use_container_width=True, type="primary", key="bb_refresh_btn")
    with dc5:
        st.link_button("Official NSE Page ↗", bb_scan.NSE_REPORT_URL, use_container_width=True)

    with st.spinner("Loading official NSE Bulk & Block Deals..."):
        bb_data = bb_scan.fetch_bulk_block_deals(force_refresh=force_bb, save_json=True)

    status_badge_map = {
        "DAILY_CACHE_HIT": ("pill-green", "Daily Cache (Updated Today)"),
        "FETCHED_LIVE": ("pill-green", "Fetched Live from NSE"),
        "FRESH_UPDATE": ("pill-blue", "New Exchange Update Detected"),
        "STALE_FALLBACK_AFTER_ERROR": ("pill-amber", "Stale Cache — NSE Unreachable Now"),
        "ERROR": ("pill-amber", "NSE Fetch Failed"),
    }
    b_cls, b_lbl = status_badge_map.get(bb_data.get("cache_status", ""), ("pill-muted", bb_data.get("cache_status", "Unknown")))
    st.markdown(
        f'<div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:6px 0 12px;">'
        f'  <span class="{b_cls}">● {html.escape(b_lbl)}</span>'
        f'  <span class="pill-blue">Source: {html.escape(bb_data.get("source", "N/A"))}</span>'
        f'  <span class="pill-muted">Block Date: {html.escape(bb_data.get("block_as_on_date") or "N/A")}</span>'
        f'  <span class="pill-muted">Bulk Date: {html.escape(bb_data.get("bulk_as_on_date") or "N/A")}</span>'
        f'  <span class="pill-muted">Short Date: {html.escape(bb_data.get("short_as_on_date") or "N/A")}</span>'
        f'  <span class="muted" style="font-size:0.78rem;">Fetched: {html.escape(bb_data.get("fetched_at_ist") or "N/A")}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    if not bb_data.get("ok"):
        st.error(
            "Unable to fetch official NSE Bulk/Block Deals right now. **No fabricated or fallback rows are shown.** "
            f"Please check the [Official NSE Report Page]({bb_scan.NSE_REPORT_URL}) or retry later."
        )
        if bb_data.get("fetch_errors"):
            st.caption("Errors: " + " | ".join(bb_data["fetch_errors"]))
    else:
        if bb_data.get("cache_status") == "STALE_FALLBACK_AFTER_ERROR":
            st.warning(
                f"Live NSE refresh failed ({' | '.join(bb_data.get('fetch_errors', []))}). "
                f"Showing last verified official snapshot from **{bb_data.get('fetched_at_ist')}**."
            )

        st_bb = bb_data["stats"]
        bk1, bk2, bk3, bk4, bk5, bk6 = st.columns(6)
        bk1.metric("Block Deals", st_bb["block_count"], f"₹{st_bb['block_val_cr']:,.2f} Cr", delta_color="off")
        bk2.metric("Bulk Deals", st_bb["bulk_count"], f"₹{st_bb['bulk_val_cr']:,.2f} Cr", delta_color="off")
        bk3.metric("Total Value", f"₹{st_bb['total_val_cr']:,.2f} Cr", f"Bulk B: ₹{st_bb['bulk_buy_cr']:,.0f} Cr", delta_color="off")
        bk4.metric("Bulk Sell", f"₹{st_bb['bulk_sell_cr']:,.2f} Cr", f"Block B/S: ₹{st_bb['block_buy_cr']:,.0f} Cr", delta_color="off")
        bk5.metric("NIFTY 100 Deals", st_bb["nifty100_deals"], "Tagged from raw rows", delta_color="off")
        bk6.metric("Short Disclosures", st_bb["short_count"], bb_data.get("short_as_on_date") or "Archive N/A", delta_color="off")

        def _filter_deals(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            ql = deal_q.strip().lower()
            out = []
            for r in rows:
                if deal_bs != "ALL" and r["buy_sell"] != deal_bs:
                    continue
                if deal_uni == "NIFTY 100 Only" and not r["is_nifty100"]:
                    continue
                if ql and not (
                    ql in r["symbol"].lower()
                    or ql in r["security_name"].lower()
                    or ql in r["client_name"].lower()
                ):
                    continue
                out.append(r)
            return out

        def _deals_to_df(rows: list[dict[str, Any]]) -> pd.DataFrame:
            return pd.DataFrame([
                {
                    "Date": r["date"],
                    "Symbol": r["symbol"],
                    "Security Name": r["security_name"],
                    "Client Name": r["client_name"],
                    "Buy/Sell": r["buy_sell"],
                    "Quantity Traded": r["qty"],
                    "Trade Price / WATP (₹)": r["price"],
                    "Derived Value (₹ Cr)": r["value_cr"],
                    "Remarks": r["remarks"],
                    "Universe": "NIFTY 100" if r["is_nifty100"] else "EQ/SME",
                }
                for r in rows
            ])

        f_block = _filter_deals(bb_data.get("block_deals", []))
        f_bulk = _filter_deals(bb_data.get("bulk_deals", []))

        dl_all = _deals_to_df(
            bb_data.get("block_deals", []) + bb_data.get("bulk_deals", [])
        )
        if not dl_all.empty:
            dl_all.insert(0, "Deal Type", (["BLOCK"] * len(bb_data.get("block_deals", []))) + (["BULK"] * len(bb_data.get("bulk_deals", []))))
            csv_bb = dl_all.to_csv(index=False).encode("utf-8")
            st.download_button(
                "📥 Download Pure NSE Block + Bulk CSV",
                data=csv_bb,
                file_name=f"nse_bulk_block_{bb_data.get('as_on_date') or 'latest'}.csv",
                mime="text/csv",
            )

        # 1. Pure Block Deals Table
        st.markdown(f"#### 🏛 Block Deals — Pure Official NSE Data ({len(f_block)} rows · {bb_data.get('block_as_on_date') or 'N/A'})")
        if f_block:
            st.dataframe(_deals_to_df(f_block), use_container_width=True, hide_index=True, height=300)
        else:
            st.info("No matching Block Deal rows for the current filter/date.")

        # 2. Pure Bulk Deals Table
        st.markdown(f"#### 📦 Bulk Deals — Pure Official NSE Data ({len(f_bulk)} rows · {bb_data.get('bulk_as_on_date') or 'N/A'})")
        if f_bulk:
            st.dataframe(_deals_to_df(f_bulk), use_container_width=True, hide_index=True, height=420)
        else:
            st.info("No matching Bulk Deal rows for the current filter/date.")

        # 3. Pure Aggregation Summary by Symbol
        sym_sum = bb_data.get("symbol_summary", [])
        if deal_uni == "NIFTY 100 Only":
            sym_sum = [s for s in sym_sum if s["is_nifty100"]]
        if deal_q.strip():
            ql = deal_q.strip().lower()
            sym_sum = [s for s in sym_sum if ql in s["symbol"].lower() or ql in s["security_name"].lower()]
        st.markdown(f"#### 📊 Net Activity by Symbol — Pure Sum of Raw Exchange Rows ({len(sym_sum)} symbols)")
        if sym_sum:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Symbol": s["symbol"],
                        "Security Name": s["security_name"],
                        "Universe": "NIFTY 100" if s["is_nifty100"] else "EQ/SME",
                        "Block #": s["block_count"],
                        "Bulk #": s["bulk_count"],
                        "Buy Qty": s["buy_qty"],
                        "Sell Qty": s["sell_qty"],
                        "Net Qty": s["net_qty"],
                        "Buy (₹ Cr)": s["buy_val_cr"],
                        "Sell (₹ Cr)": s["sell_val_cr"],
                        "Net (₹ Cr)": s["net_val_cr"],
                        "Total (₹ Cr)": s["total_val_cr"],
                        "Unique Clients": s["unique_clients"],
                    }
                    for s in sym_sum
                ]),
                use_container_width=True,
                hide_index=True,
                height=340,
            )

        # 4. Short Selling Disclosures (Live NSE API only)
        short_rows = bb_data.get("short_deals", [])
        if short_rows:
            with st.expander(f"📉 NSE Short Selling Disclosures ({len(short_rows)} rows · Date: {bb_data.get('short_as_on_date') or 'N/A'})"):
                ql = deal_q.strip().lower()
                s_filt = [
                    r for r in short_rows
                    if (deal_uni != "NIFTY 100 Only" or r["is_nifty100"])
                    and (not ql or ql in r["symbol"].lower() or ql in r["security_name"].lower())
                ]
                st.dataframe(
                    pd.DataFrame([
                        {
                            "Date": r["date"],
                            "Symbol": r["symbol"],
                            "Security Name": r["security_name"],
                            "Quantity": r["qty"],
                            "Universe": "NIFTY 100" if r["is_nifty100"] else "EQ/SME",
                        }
                        for r in s_filt
                    ]),
                    use_container_width=True,
                    hide_index=True,
                    height=260,
                )

        # 5. Optional Related News (Strictly separate from pure exchange data)
        st.markdown("#### 📰 Related Stock News (Optional Context — Separate from Exchange Data)")
        st.caption("Headlines are pulled separately from Yahoo Finance for top Block/Bulk deal symbols and never alter exchange deal records.")
        if st.button("Load News for Top 8 Deal Symbols", key="bb_news_btn"):
            top_syms = []
            name_map = {}
            for r in bb_data.get("block_deals", []) + bb_data.get("bulk_deals", []):
                sym_u = r["symbol"]
                if sym_u not in top_syms:
                    top_syms.append(sym_u)
                    name_map[sym_u] = r.get("security_name", "")
                if len(top_syms) >= 8:
                    break
            with st.spinner("Fetching headlines for top deal symbols..."):
                news_items = bb_scan.fetch_related_news(top_syms, name_map=name_map, max_per_symbol=2)
            if news_items:
                for n in news_items:
                    title_esc = html.escape(n["title"])
                    link_md = f"[{title_esc}]({n['url']})" if n.get("url") else title_esc
                    st.markdown(f"- **`{n['symbol']}`** · {link_md} — *{html.escape(n['publisher'])}* ({html.escape(n['published'])})")
            else:
                st.info("No recent headlines found for those symbols.")

st.caption(
    "Educational & market-tracking dashboard only — not SEBI investment advice. "
    "Always verify execution levels, earnings dates, and corporate events on TradingView/broker chart."
)
