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
import os
from datetime import datetime, time as dtime
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

import nse_ms_scanner as scanner
import positional_scanner as pos_scanner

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
      .block-container { padding-top: 1.2rem; padding-bottom: 1.5rem; max-width: 1480px; }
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

      /* Style native Streamlit tabs like localhost:8787 buttons */
      div[data-baseweb="tab-list"] { gap: 8px; border-bottom: none; margin-bottom: 6px; }
      button[data-baseweb="tab"] {
        background: #121931 !important; border: 1px solid #263259 !important;
        border-radius: 10px !important; padding: 7px 16px !important; color: #8ea0c0 !important;
        font-weight: 700 !important;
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
        "FYERS_TOTP_SECRET",
        "FYERS_PIN",
    ):
        try:
            if key in st.secrets and not os.getenv(key):
                os.environ[key] = str(st.secrets[key])
        except Exception:
            break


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
h_left, h_right = st.columns([2.8, 1.8])
with h_left:
    st.markdown(
        '<div class="hero-title">📈 NSE 5m / 15m &amp; Positional Market Structure Dashboard</div>'
        '<div class="hero-sub">NIFTY, BANKNIFTY &amp; Liquid F&amp;O · Compact Live View (Matches localhost:8787)</div>',
        unsafe_allow_html=True,
    )
with h_right:
    c_auto, c_src, c_btn = st.columns([1.25, 0.9, 1.05])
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


tab_intra, tab_pos = st.tabs(["⚡ Intraday (5m / 15m)", "📊 Positional Swing (1H / 1D)"])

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

st.caption(
    "Educational & market-tracking dashboard only — not SEBI investment advice. "
    "Always verify execution levels, earnings dates, and corporate events on TradingView/broker chart."
)
