#!/usr/bin/env python3
"""
Streamlit Cloud Dashboard — NSE Market Structure Scanner.

Two separate tabs:
  1. ⚡ Intraday (5m / 15m)         — NIFTY, BANKNIFTY & 34 liquid F&O stocks
  2. 📊 Positional Swing (1H / 1D) — 34 liquid NSE equity stocks (3–10 trading days)

Data Priority:
  1. FYERS API v3 (if credentials exist in st.secrets/.env and token is valid or TOTP is enabled)
  2. Automatic free fallback to yfinance — works out of the box on Streamlit Cloud
"""

from __future__ import annotations

import os
from datetime import datetime, time as dtime
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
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

st.markdown(
    """
    <style>
      .stApp { background-color: #0b1020; color: #e5ecf6; }
      div[data-testid="stMetric"] {
        background: #121931; border: 1px solid #263259; border-radius: 12px; padding: 12px 14px;
      }
      .ms-card {
        background: #161f3b; border: 1px solid #263259; border-radius: 12px;
        padding: 13px 15px; margin-bottom: 10px;
      }
      .ms-card.buy { border-left: 4px solid #22c55e; }
      .ms-card.sell { border-left: 4px solid #ef4444; }
      .ms-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
      .ms-sym { font-size: 1.08rem; font-weight: 700; color: #ffffff; }
      .ms-sec { font-size: 0.72rem; color: #8ea0c0; background: rgba(255,255,255,0.06);
                padding: 2px 7px; border-radius: 5px; margin-left: 6px; }
      .ms-score { font-size: 1.05rem; font-weight: 800; padding: 3px 9px; border-radius: 8px; }
      .ms-score.hi { background: rgba(34,197,94,0.18); color: #22c55e; }
      .ms-score.mid { background: rgba(245,158,11,0.18); color: #f59e0b; }
      .ms-score.lo { background: rgba(148,163,184,0.16); color: #94a3b8; }
      .ms-levels {
        display: grid; grid-template-columns: repeat(auto-fit, minmax(84px, 1fr)); gap: 6px;
        background: rgba(11,16,32,0.58); border-radius: 8px; padding: 8px 10px; margin-top: 9px;
        font-size: 0.80rem;
      }
      .ms-levels span { display: block; color: #8ea0c0; font-size: 0.67rem; }
      .ms-tag {
        display: inline-block; font-size: 0.68rem; font-weight: 600; padding: 2px 6px;
        border-radius: 5px; background: rgba(56,189,248,0.12); color: #9ad8f8;
        border: 1px solid rgba(56,189,248,0.22); margin: 6px 4px 0 0;
      }
      .ms-foot { color: #8ea0c0; font-size: 0.73rem; margin-top: 7px; }
      .pos { color: #22c55e; font-weight: 600; }
      .neg { color: #ef4444; font-weight: 600; }
      .pill {
        display: inline-block; font-size: 0.75rem; font-weight: 700; padding: 4px 10px;
        border-radius: 999px; background: rgba(56,189,248,0.14); color: #38bdf8;
        border: 1px solid rgba(56,189,248,0.35);
      }
      .pill-amber {
        display: inline-block; font-size: 0.75rem; font-weight: 700; padding: 4px 10px;
        border-radius: 999px; background: rgba(245,158,11,0.14); color: #f59e0b;
        border: 1px solid rgba(245,158,11,0.35);
      }
    </style>
    """,
    unsafe_allow_html=True,
)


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


def is_auto_refresh_window(now_ist: datetime | None = None) -> bool:
    """Auto-refresh only on NSE weekdays (Mon-Fri) between 09:00 and 16:00 IST."""
    now = now_ist or datetime.now(IST)
    if now.weekday() >= 5:
        return False
    return dtime(9, 0) <= now.time() <= dtime(16, 0)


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


def make_sparkline(points: list[float], is_pos: bool) -> go.Figure:
    color = "#22c55e" if is_pos else "#ef4444"
    fig = go.Figure(
        go.Scatter(
            y=points,
            mode="lines",
            line=dict(color=color, width=2),
            hovertemplate="₹%{y:,.2f}<extra></extra>",
        )
    )
    fig.update_layout(
        height=64,
        margin=dict(l=0, r=0, t=2, b=2),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
    )
    return fig


def render_setup_card(rank: int, item: dict[str, Any], side: str, mode: str) -> None:
    s = item[side]
    sc = s["score"]
    bd = s["breakdown"]
    sc_cls = "hi" if sc >= 7 else ("mid" if sc >= 5 else "lo")
    chg_cls = "pos" if item["chg_pct"] >= 0 else "neg"
    tags_html = "".join(f'<span class="ms-tag">{t}</span>' for t in s["tags"]) or '<span class="ms-tag">Watchlist</span>'
    if mode == "intraday":
        rs_txt = f"RS {item['rs_vs_nifty']:+.2f}%"
        foot_left = f"15m:{bd['struct']}/2 · RS:{bd['rs']}/2 · Loc:{bd['loc']}/2 · 5m:{bd['trig']}/2 · RR:{bd['rr']}/2"
        foot_right = f"<strong>{item['htf_bias']}</strong> · Zone {item['zone_pct']:.0f}%"
    else:
        rs_txt = f"20D RS {item['rs20_vs_nifty']:+.2f}% · RSI {item['rsi14']:.1f}"
        foot_left = f"1D:{bd['struct']}/2 · RS20:{bd['rs']}/2 · MA/Loc:{bd['loc']}/2 · 1H:{bd['trig']}/2 · RR:{bd['rr']}/2"
        foot_right = f"<strong>1D {item['htf_bias']}</strong> · EMA20 ₹{item['ema20']:,.1f} · {item['horizon']}"

    st.markdown(
        f"""
        <div class="ms-card {side}">
          <div class="ms-row">
            <div>
              <span style="color:#8ea0c0;font-weight:800;margin-right:6px;">#{rank}</span>
              <span class="ms-sym">{item['symbol']}</span>
              <span class="ms-sec">{item['sector']}</span>
              <div style="font-size:0.82rem;margin-top:2px;">
                ₹{item['price']:,.2f} &nbsp;
                <span class="{chg_cls}">{item['chg_pct']:+.2f}%</span> &nbsp;
                <span style="color:#8ea0c0;">{rs_txt}</span>
              </div>
            </div>
            <div style="text-align:right;">
              <div class="ms-score {sc_cls}">{sc}/10</div>
              <div style="font-size:0.68rem;font-weight:800;margin-top:2px;color:{'#22c55e' if side=='buy' else '#ef4444'};">{side.upper()}</div>
            </div>
          </div>
          <div>{tags_html}</div>
          <div class="ms-levels">
            <div><span>Entry</span><strong>₹{s['entry']:,.2f}</strong></div>
            <div><span>Stop-Loss</span><strong style="color:#fca5a5;">₹{s['sl']:,.2f}</strong></div>
            <div><span>TP1 (1.5R)</span><strong style="color:#86efac;">₹{s['tp1']:,.2f}</strong></div>
            <div><span>TP2</span><strong style="color:#86efac;">₹{s['tp2']:,.2f}</strong></div>
            <div><span>R:R</span><strong>1:{s['rr']:.2f}</strong></div>
          </div>
          <div class="ms-foot">{foot_left} &nbsp;|&nbsp; {foot_right}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if len(item.get("spark", [])) >= 2:
        st.plotly_chart(
            make_sparkline(item["spark"], item["chg_pct"] >= 0),
            use_container_width=True,
            config={"displayModeBar": False},
            key=f"spark_{mode}_{side}_{rank}_{item['symbol']}",
        )


# ── Header Controls ───────────────────────────────────────────────────────────
h_left, h_right = st.columns([2.8, 1.8])
with h_left:
    st.markdown("## 📈 NSE Market Structure Dashboard")
    st.caption("Intraday (5m / 15m) & Positional Swing Equity (1H / 1D) · NIFTY, BANKNIFTY & Liquid NSE F&O")
with h_right:
    c_auto, c_src, c_btn = st.columns([1.25, 0.9, 1.05])
    with c_auto:
        auto_enabled = st.toggle("Auto 5m (9–4)", value=True, help="Auto-refreshes every 5 minutes between 09:00–16:00 IST (Mon–Fri). Manual mode outside those hours.")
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
    st.markdown(
        '<span style="display:inline-block;background:rgba(34,197,94,0.15);color:#22c55e;'
        'border:1px solid rgba(34,197,94,0.38);border-radius:999px;padding:3px 11px;'
        'font-size:0.75rem;font-weight:700;">● Auto-Refresh ON · Every 5 min (09:00–16:00 IST)</span>',
        unsafe_allow_html=True,
    )
elif not in_auto_hrs:
    st.markdown(
        '<span style="display:inline-block;background:rgba(148,163,184,0.15);color:#cbd5e1;'
        'border:1px solid rgba(148,163,184,0.32);border-radius:999px;padding:3px 11px;'
        'font-size:0.75rem;font-weight:600;">⏸ Manual Mode · Outside 09:00–16:00 IST (Auto resumes 09:00 IST Mon–Fri)</span>',
        unsafe_allow_html=True,
    )
else:
    st.markdown(
        '<span style="display:inline-block;background:rgba(245,158,11,0.15);color:#f59e0b;'
        'border:1px solid rgba(245,158,11,0.35);border-radius:999px;padding:3px 11px;'
        'font-size:0.75rem;font-weight:600;">⏸ Auto-Refresh Paused (Manual)</span>',
        unsafe_allow_html=True,
    )


def _render_intraday_body(src: str) -> None:
    with st.spinner("Scanning 36 NSE symbols on 5m / 15m..."):
        try:
            payload = run_intraday_scan(force_source=src)
        except Exception as exc:
            st.error(f"Intraday scan failed: {exc}")
            return

    st.markdown(
        f'<span class="pill">{payload["market_status"]}</span> &nbsp; '
        f'<span style="color:#8ea0c0;font-size:0.83rem;">Source: <strong>{payload["data_source"]}</strong> · '
        f'Updated {payload["generated_at"]}</span>',
        unsafe_allow_html=True,
    )
    st.write("")

    nifty = payload.get("nifty_summary")
    bn = payload.get("banknifty_summary")
    m1, m2, m3, m4 = st.columns(4)
    if nifty:
        m1.metric("NIFTY 50", f"₹{nifty['price']:,.2f}", f"{nifty['chg_pct']:+.2f}%")
        m2.metric("NIFTY 15m Bias", nifty["htf_bias"], f"VWAP ₹{nifty['vwap']:,.2f}", delta_color="off")
    if bn:
        m3.metric("BANKNIFTY", f"₹{bn['price']:,.2f}", f"{bn['chg_pct']:+.2f}%")
        m4.metric("BANKNIFTY 15m Bias", bn["htf_bias"], f"VWAP ₹{bn['vwap']:,.2f}", delta_color="off")

    st.divider()
    col_buy, col_sell = st.columns(2)
    with col_buy:
        st.markdown("### ▲ Top 5 Intraday BUY (5m/15m)")
        for idx, item in enumerate(payload["top_5_buy"], 1):
            render_setup_card(idx, item, "buy", mode="intraday")
    with col_sell:
        st.markdown("### ▼ Top 5 Intraday SELL (5m/15m)")
        for idx, item in enumerate(payload["top_5_sell"], 1):
            render_setup_card(idx, item, "sell", mode="intraday")

    st.divider()
    st.markdown(f"### Full Intraday Scanner ({len(payload['all_stocks'])})")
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
                "Above VWAP": "Yes" if r["above_vwap"] else "No",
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
        st.dataframe(df_tbl.sort_values(by=cn, ascending=asc), use_container_width=True, hide_index=True, height=460)
    if payload["skipped_symbols"]:
        st.caption(f"Skipped: {', '.join(payload['skipped_symbols'])}")


@st.fragment(run_every=300)
def intraday_auto_fragment(src: str, enabled: bool) -> None:
    if not (enabled and is_auto_refresh_window()):
        # Exit auto-refresh fragment cleanly when outside 09:00-16:00 IST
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
    st.markdown(
        f'<span class="pill-amber">SWING HORIZON: 3–10 TRADING DAYS (1H / 1D)</span> &nbsp; '
        f'<span style="color:#8ea0c0;font-size:0.83rem;">Source: <strong>{pos_payload["data_source"]}</strong> · '
        f'Updated {pos_payload["generated_at"]}</span>',
        unsafe_allow_html=True,
    )
    st.write("")

    p1, p2, p3, p4 = st.columns(4)
    p1.metric("NIFTY Benchmark (1D)", f"₹{nb.get('price', 0):,.2f}" if nb.get("price") else "N/A", f"{nb.get('ret20_pct', 0):+.2f}% (20D)")
    p2.metric("NIFTY 1D Structure", nb.get("htf_bias", "N/A"), "RS20 Reference")
    p3.metric("Equity Universe", f"{len(pos_payload['all_stocks'])} stocks", "F&O Liquid Equities")
    hi_buy = sum(1 for r in pos_payload["all_stocks"] if r["buy"]["score"] >= 7)
    hi_sell = sum(1 for r in pos_payload["all_stocks"] if r["sell"]["score"] >= 7)
    p4.metric("High-Prob (≥7/10)", f"{hi_buy} Buy / {hi_sell} Sell", "Min 1.2% SL Buffer")

    st.divider()
    pcol_buy, pcol_sell = st.columns(2)
    with pcol_buy:
        st.markdown("### ▲ Top 5 Positional Swing BUY (1H/1D)")
        for idx, item in enumerate(pos_payload["top_5_buy"], 1):
            render_setup_card(idx, item, "buy", mode="positional")
    with pcol_sell:
        st.markdown("### ▼ Top 5 Positional Swing SELL (1H/1D)")
        for idx, item in enumerate(pos_payload["top_5_sell"], 1):
            render_setup_card(idx, item, "sell", mode="positional")

    st.divider()
    st.markdown(f"### Full Equity Positional Scanner ({len(pos_payload['all_stocks'])})")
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
        st.dataframe(df_ptbl.sort_values(by=pcn, ascending=pasc), use_container_width=True, hide_index=True, height=460)
    if pos_payload["skipped_symbols"]:
        st.caption(f"Skipped: {', '.join(pos_payload['skipped_symbols'])}")

st.caption(
    "Educational & market-tracking dashboard only — not SEBI investment advice. "
    "Always verify execution levels, earnings dates, and corporate events on TradingView/broker chart."
)
