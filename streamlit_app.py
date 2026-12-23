#!/usr/bin/env python3
"""
Streamlit Cloud Dashboard — NSE 5m/15m Market Structure Scanner.

Tracks NIFTY, BANKNIFTY, and 34 liquid NSE F&O stocks using the 10-point
market structure scoring model (15m HH/HL or LH/LL + RS vs NIFTY +
discount/premium & VWAP + 5m sweep/MSS + R:R).

Data Priority:
  1. FYERS API v3 (if credentials exist in st.secrets/.env and token is valid or TOTP is enabled)
  2. Automatic free fallback to yfinance (5m / 15m NSE) — works out of the box on Streamlit Cloud
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import nse_ms_scanner as scanner

IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(
    page_title="NSE 5m/15m Market Structure Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Subtle dark styling to match the local Flask dashboard
st.markdown(
    """
    <style>
      .stApp { background-color: #0b1020; color: #e5ecf6; }
      div[data-testid="stMetric"] {
        background: #121931; border: 1px solid #263259; border-radius: 12px; padding: 12px 14px;
      }
      .ms-card {
        background: #161f3b; border: 1px solid #263259; border-radius: 12px;
        padding: 13px 15px; margin-bottom: 12px;
      }
      .ms-card.buy { border-left: 4px solid #22c55e; }
      .ms-card.sell { border-left: 4px solid #ef4444; }
      .ms-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
      .ms-sym { font-size: 1.08rem; font-weight: 700; color: #ffffff; }
      .ms-sec { font-size: 0.72rem; color: #8ea0c0; background: rgba(255,255,255,0.06);
                padding: 2px 7px; border-radius: 5px; margin-left: 6px; }
      .ms-score { font-size: 1.05rem; font-weight: 800; padding: 3px 9px; border-radius: 8px; }
      .ms-score.hi { background: rgba(34,197,94,0.18); color: #22c55e; }
      .ms-score.mid { background: rgba(245,158,11,0.18); color: #f59e0b; }
      .ms-score.lo { background: rgba(148,163,184,0.16); color: #94a3b8; }
      .ms-levels {
        display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px;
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
      @media (max-width: 720px) {
        .ms-levels { grid-template-columns: repeat(2, 1fr); }
      }
    </style>
    """,
    unsafe_allow_html=True,
)


def _sync_streamlit_secrets_to_env() -> None:
    """Allow optional FYERS keys in Streamlit Cloud Secrets without hardcoding anything."""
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


@st.cache_data(ttl=300, show_spinner=False)
def run_market_scan(force_source: str = "auto") -> dict[str, Any]:
    _sync_streamlit_secrets_to_env()
    now = datetime.now(IST)
    d5_map: dict[str, pd.DataFrame] = {}
    d15_map: dict[str, pd.DataFrame] = {}
    skipped: list[str] = []
    data_source = "yfinance (5m / 15m NSE)"

    # Try FYERS API v3 if installed + configured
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
        height=72,
        margin=dict(l=0, r=0, t=4, b=4),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
    )
    return fig


def render_setup_card(rank: int, item: dict[str, Any], side: str) -> None:
    s = item[side]
    sc = s["score"]
    bd = s["breakdown"]
    sc_cls = "hi" if sc >= 7 else ("mid" if sc >= 5 else "lo")
    chg_cls = "pos" if item["chg_pct"] >= 0 else "neg"
    tags_html = "".join(f'<span class="ms-tag">{t}</span>' for t in s["tags"]) or '<span class="ms-tag">Watchlist</span>'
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
                <span style="color:#8ea0c0;">RS {item['rs_vs_nifty']:+.2f}%</span>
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
          <div class="ms-foot">
            15m:{bd['struct']}/2 · RS:{bd['rs']}/2 · Loc:{bd['loc']}/2 · 5m:{bd['trig']}/2 · RR:{bd['rr']}/2
            &nbsp;|&nbsp; <strong>{item['htf_bias']}</strong> · Zone {item['zone_pct']:.0f}% · {item['last_bar_ist']}
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if len(item.get("spark", [])) >= 2:
        st.plotly_chart(
            make_sparkline(item["spark"], item["chg_pct"] >= 0),
            use_container_width=True,
            config={"displayModeBar": False},
            key=f"spark_{side}_{rank}_{item['symbol']}",
        )


# ── Header Controls ───────────────────────────────────────────────────────────
h_left, h_right = st.columns([3, 1.4])
with h_left:
    st.markdown("## 📈 NSE 5m / 15m Market Structure Dashboard")
    st.caption("NIFTY, BANKNIFTY & Liquid F&O Stocks · 15m Bias + 5m Sweep / MSS / FVG · Auto-refreshes every 5 min")
with h_right:
    c_btn, c_src = st.columns([1.2, 1])
    with c_src:
        src_choice = st.selectbox("Feed", ["auto", "yfinance", "fyers"], label_visibility="collapsed")
    with c_btn:
        if st.button("⟳ Refresh Now", use_container_width=True, type="primary"):
            st.cache_data.clear()
            st.rerun()

with st.spinner("Scanning 36 NSE symbols on 5m / 15m..."):
    try:
        payload = run_market_scan(force_source=src_choice)
    except Exception as exc:
        st.error(f"Scan failed: {exc}")
        st.stop()

st.markdown(
    f'<span class="pill">{payload["market_status"]}</span> &nbsp; '
    f'<span style="color:#8ea0c0;font-size:0.83rem;">Source: <strong>{payload["data_source"]}</strong> · '
    f'Updated {payload["generated_at"]}</span>',
    unsafe_allow_html=True,
)
st.write("")

# ── Index Summary Metrics ─────────────────────────────────────────────────────
nifty = payload.get("nifty_summary")
bn = payload.get("banknifty_summary")
m1, m2, m3, m4 = st.columns(4)
if nifty:
    m1.metric("NIFTY 50", f"₹{nifty['price']:,.2f}", f"{nifty['chg_pct']:+.2f}%")
    m2.metric("NIFTY 15m Bias", nifty["htf_bias"], f"VWAP ₹{nifty['vwap']:,.2f}")
if bn:
    m3.metric("BANKNIFTY", f"₹{bn['price']:,.2f}", f"{bn['chg_pct']:+.2f}%")
    m4.metric("BANKNIFTY 15m Bias", bn["htf_bias"], f"VWAP ₹{bn['vwap']:,.2f}")

st.divider()

# ── Dual Top 5 BUY / SELL Columns ────────────────────────────────────────────
col_buy, col_sell = st.columns(2)
with col_buy:
    st.markdown("### ▲ Top 5 High-Probability BUY Setups")
    for idx, item in enumerate(payload["top_5_buy"], 1):
        render_setup_card(idx, item, "buy")

with col_sell:
    st.markdown("### ▼ Top 5 High-Probability SELL Setups")
    for idx, item in enumerate(payload["top_5_sell"], 1):
        render_setup_card(idx, item, "sell")

st.divider()

# ── Full Searchable & Filterable Table ───────────────────────────────────────
st.markdown(f"### Full F&O Market Structure Scanner ({len(payload['all_stocks'])})")
f1, f2, f3 = st.columns([2, 1, 1])
with f1:
    q = st.text_input("Search symbol or sector", placeholder="e.g. RELIANCE, Banks, IT")
with f2:
    bias_f = st.selectbox("15m Bias", ["ALL", "BULLISH", "BEARISH", "RANGE"])
with f3:
    sort_f = st.selectbox("Sort by", ["Buy Score", "Sell Score", "Strongest RS", "Weakest RS", "% Change"])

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
    col_name, asc = sort_map[sort_f]
    df_tbl = df_tbl.sort_values(by=col_name, ascending=asc)
    st.dataframe(df_tbl, use_container_width=True, hide_index=True, height=480)
else:
    st.info("No rows match the selected filters.")

if payload["skipped_symbols"]:
    st.caption(f"Skipped (no data): {', '.join(payload['skipped_symbols'])}")
st.caption(
    "Educational & market-tracking dashboard only — not SEBI investment advice. "
    "Verify execution prices on TradingView or your broker terminal. "
    "Double-check the 09:15–09:30 IST opening range before intraday entries."
)
