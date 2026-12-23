#!/usr/bin/env python3
"""
Live auto-refreshing local web server for the NSE Market Structure Dashboard.

Serves TWO tabs on http://127.0.0.1:8787/:
  1. ⚡ Intraday (5m / 15m)         — NIFTY, BANKNIFTY & 34 liquid F&O stocks
  2. 📊 Positional Swing (1H / 1D) — 34 liquid NSE equity stocks (3–10 trading days)

Routes:
  GET  /                       -> Dual-tab interactive dark-mode dashboard
  GET  /api/data               -> Latest Intraday JSON + Fyers status
  POST /api/refresh            -> Live Intraday 5m/15m scan (Fyers-first, yfinance fallback)
  GET  /api/positional         -> Latest Positional 1H/1D JSON
  POST /api/refresh_positional -> Live Positional 1H/1D equity scan
  GET  /fyers/login            -> Starts local FYERS browser OAuth login
  GET  /fyers/callback         -> Receives auth_code, saves daily token locally
"""

from __future__ import annotations

import html
import json
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from flask import Flask, Response, jsonify, redirect, request

import fyers_provider as fp
import nse_ms_scanner as scanner
import positional_scanner as pos_scanner
import nifty100_breakout_scanner as n100_scanner
import pattern_scanner as pat_scanner
import htf_bo_scanner as wm_scanner

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "dashboard_data.json"
HTML_PATH = BASE_DIR / "nse_ms_dashboard.html"
POS_PATH = BASE_DIR / "positional_data.json"
N100_PATH = BASE_DIR / "nifty100_breakout_data.json"
PAT_PATH = BASE_DIR / "pattern_data.json"
WM_PATH = BASE_DIR / "htf_bo_data.json"

app = Flask(__name__)
_refresh_lock = threading.Lock()
_pos_lock = threading.Lock()
_n100_lock = threading.Lock()
_pat_lock = threading.Lock()
_wm_lock = threading.Lock()
_last_error: str | None = None


def _run_scan() -> dict[str, Any]:
    global _last_error
    try:
        now = datetime.now(IST)
        if not fp.is_token_valid() and fp.is_totp_configured():
            fp.auto_login_totp()
        if fp.is_token_valid():
            d5_map, d15_map, skipped = fp.fetch_fyers_data(scanner.UNIVERSE)
            data_source = "Live Server · FYERS API v3 (Exact NSE 5m/15m)"
            if not d5_map:
                d5_map, d15_map, skipped = scanner.fetch_live_data(scanner.UNIVERSE)
                data_source = "Live Server · yfinance fallback (Fyers returned empty)"
        else:
            d5_map, d15_map, skipped = scanner.fetch_live_data(scanner.UNIVERSE)
            data_source = "Live Server · yfinance (5m / 15m NSE)"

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

        if not results:
            raise RuntimeError("No symbols returned data from Fyers or yfinance.")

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

        payload: dict[str, Any] = {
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

        DATA_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        HTML_PATH.write_text(scanner.render_dashboard_html(payload), encoding="utf-8")
        _last_error = None
        return payload
    except Exception as exc:
        _last_error = str(exc)
        raise


def _inject_live_and_tabs(page_html: str) -> str:
    """Inject live controls + Intraday / Positional Swing (1H/1D) tab UI."""
    fstatus = fp.status_info()
    if fstatus["token_valid"]:
        fyers_btn = (
            '<span style="background:rgba(34,197,94,0.18);color:#22c55e;border:1px solid rgba(34,197,94,0.4);'
            'border-radius:8px;padding:5px 10px;font-size:0.76rem;font-weight:700;">● Fyers v3 Live</span>'
            '<a href="/fyers/login" style="color:#8ea0c0;font-size:0.74rem;text-decoration:none;">Re-login</a>'
        )
    elif fstatus["configured"]:
        fyers_btn = (
            '<a href="/fyers/login" style="background:#16a34a;color:#fff;border-radius:8px;padding:6px 12px;'
            'font-size:0.78rem;font-weight:700;text-decoration:none;">⚡ Login with Fyers (Free)</a>'
        )
    else:
        fyers_btn = (
            '<a href="/fyers/login" style="background:#334155;color:#e5ecf6;border:1px solid #475569;'
            'border-radius:8px;padding:6px 12px;font-size:0.78rem;font-weight:600;text-decoration:none;">'
            '⚙ Setup Fyers .env</a>'
        )

    controls = f"""
    <div id="live-bar" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
      {fyers_btn}
      <button id="refreshBtn" onclick="triggerRefresh()" style="
        background:#0284c7;color:#fff;border:none;border-radius:8px;padding:6px 13px;
        font-size:0.8rem;font-weight:700;cursor:pointer;">⟳ Refresh Intraday</button>
      <label style="font-size:0.78rem;color:#8ea0c0;display:flex;align-items:center;gap:5px;cursor:pointer;">
        <input id="autoRefresh" type="checkbox" checked /> Auto 5m (9–4 IST)
      </label>
      <span id="countdown" style="font-size:0.76rem;color:#8ea0c0;">Next: 05:00</span>
      <span id="liveMsg" style="font-size:0.76rem;color:#38bdf8;"></span>
    </div>
    """

    tab_bar = """
    <div id="tab-bar" style="display:flex;gap:8px;margin-bottom:14px;flex-wrap:wrap;align-items:center;">
      <button id="tabIntra" onclick="switchTab('intra')" style="
        background:#0284c7;color:#fff;border:1px solid #38bdf8;border-radius:10px;
        padding:8px 16px;font-size:0.88rem;font-weight:700;cursor:pointer;">⚡ Intraday (5m / 15m)</button>
      <button id="tabPos" onclick="switchTab('pos')" style="
        background:#121931;color:#8ea0c0;border:1px solid #263259;border-radius:10px;
        padding:8px 16px;font-size:0.88rem;font-weight:700;cursor:pointer;">📊 Positional Swing (1H / 1D)</button>
      <button id="tabN100" onclick="switchTab('n100')" style="
        background:#121931;color:#8ea0c0;border:1px solid #263259;border-radius:10px;
        padding:8px 16px;font-size:0.88rem;font-weight:700;cursor:pointer;">🗓 NIFTY 100 Monthly</button>
      <button id="tabPat" onclick="switchTab('pat')" style="
        background:#121931;color:#8ea0c0;border:1px solid #263259;border-radius:10px;
        padding:8px 16px;font-size:0.88rem;font-weight:700;cursor:pointer;">🕯 Patterns (1D / 1H)</button>
      <button id="tabWm" onclick="switchTab('wm')" style="
        background:#121931;color:#8ea0c0;border:1px solid #263259;border-radius:10px;
        padding:8px 16px;font-size:0.88rem;font-weight:700;cursor:pointer;">🚀 W/M BO-BD</button>
      <button id="refreshPosBtn" onclick="triggerPosRefresh()" style="
        display:none;background:#d97706;color:#fff;border:none;border-radius:8px;padding:7px 13px;
        font-size:0.8rem;font-weight:700;cursor:pointer;margin-left:auto;">⟳ Scan 1H / 1D Swings</button>
      <button id="refreshN100Btn" onclick="triggerN100Refresh()" style="
        display:none;background:#7c3aed;color:#fff;border:none;border-radius:8px;padding:7px 13px;
        font-size:0.8rem;font-weight:700;cursor:pointer;margin-left:auto;">⟳ Scan NIFTY 100</button>
      <button id="refreshPatBtn" onclick="triggerPatRefresh()" style="
        display:none;background:#0d9488;color:#fff;border:none;border-radius:8px;padding:7px 13px;
        font-size:0.8rem;font-weight:700;cursor:pointer;margin-left:auto;">⟳ Scan Patterns</button>
      <button id="refreshWmBtn" onclick="triggerWmRefresh()" style="
        display:none;background:#db2777;color:#fff;border:none;border-radius:8px;padding:7px 13px;
        font-size:0.8rem;font-weight:700;cursor:pointer;margin-left:auto;">⟳ Scan W/M BO-BD</button>
    </div>
    """

    pos_panel = """
    <div id="posView" style="display:none;">
      <section id="posMeta" class="idx-bar"></section>
      <section class="dual-grid">
        <div class="col-panel">
          <div class="col-head buy">
            <h2>▲ Top 5 Positional Swing BUY (1H / 1D)</h2>
            <span class="muted">1D Bull + EMA20/50 + 1H Sweep/MSS</span>
          </div>
          <div id="posBuyCards"><div class="muted">Loading positional scan...</div></div>
        </div>
        <div class="col-panel">
          <div class="col-head sell">
            <h2>▼ Top 5 Positional Swing SELL (1H / 1D)</h2>
            <span class="muted">1D Bear + EMA Reject + 1H Sweep/MSS</span>
          </div>
          <div id="posSellCards"><div class="muted">Loading positional scan...</div></div>
        </div>
      </section>
      <section class="table-panel">
        <div class="table-controls">
          <h3 id="posTblTitle">Full Equity Positional Scanner</h3>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <input id="posSearch" type="text" placeholder="Search equity or sector..." oninput="renderPosTable()" />
            <select id="posBias" onchange="renderPosTable()">
              <option value="ALL">All 1D Bias</option>
              <option value="BULLISH">1D Bullish</option>
              <option value="BEARISH">1D Bearish</option>
              <option value="RANGE">1D Range</option>
            </select>
            <select id="posSort" onchange="renderPosTable()">
              <option value="buy">Sort: Swing Buy Score</option>
              <option value="sell">Sort: Swing Sell Score</option>
              <option value="rs_desc">Sort: 20D RS High</option>
              <option value="rs_asc">Sort: 20D RS Low</option>
            </select>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr>
              <th>Symbol</th><th>Sector</th><th>LTP</th><th>1D %</th><th>20D %</th><th>RS20</th>
              <th>1D Bias</th><th>EMA20 / EMA50</th><th>RSI14</th><th>Buy /10</th><th>Sell /10</th><th>Last 1H Bar</th>
            </tr></thead>
            <tbody id="posBody"></tbody>
          </table>
        </div>
      </section>
    </div>
    <div id="n100View" style="display:none;">
      <section id="n100Meta" class="idx-bar"></section>
      <section class="dual-grid">
        <div class="col-panel">
          <div class="col-head buy"><h2>▲ Recent &amp; Near 60D Breakout (LONG Coil)</h2><span class="muted">ATR coil ≤ 3.8% below 60D High</span></div>
          <div id="n100BoUp"><div class="muted">Loading NIFTY 100 scan...</div></div>
        </div>
        <div class="col-panel">
          <div class="col-head sell"><h2>▼ Recent &amp; Near 60D Breakdown (SHORT)</h2><span class="muted">Fresh break or distribution near 60D Low</span></div>
          <div id="n100BoDn"><div class="muted">Loading NIFTY 100 scan...</div></div>
        </div>
      </section>
      <section class="dual-grid">
        <div class="col-panel">
          <div class="col-head buy"><h2>▲ Bottom → Top Reversal (Accumulation)</h2><span class="muted">Higher Low + EMA20 reclaim</span></div>
          <div id="n100B2T"></div>
        </div>
        <div class="col-panel">
          <div class="col-head sell"><h2>▼ Top → Bottom Reversal (Distribution)</h2><span class="muted">Lower High + lost EMA20</span></div>
          <div id="n100T2B"></div>
        </div>
      </section>
      <section class="table-panel">
        <div class="table-controls">
          <h3 id="n100TblTitle">Full NIFTY 100 Monthly Scanner</h3>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <input id="n100Search" type="text" placeholder="Search stock or sector..." oninput="renderN100Table()" />
            <select id="n100Filter" onchange="renderN100Table()">
              <option value="ALL">All Setups</option>
              <option value="near_bo_up">Near Breakout Up</option>
              <option value="fresh_bo_up">Recent Breakout Up</option>
              <option value="bottom_to_top">Bottom → Top</option>
              <option value="top_to_bottom">Top → Bottom</option>
              <option value="fresh_bo_dn">Recent Breakdown</option>
              <option value="near_bo_dn">Near Breakdown</option>
            </select>
            <select id="n100Sort" onchange="renderN100Table()">
              <option value="bo_up">Sort: BO Long Score</option>
              <option value="bo_dn">Sort: BD Short Score</option>
              <option value="accum">Sort: Accum Vol High</option>
              <option value="distrib">Sort: Distrib Vol Low</option>
              <option value="rs20">Sort: RS20 High</option>
            </select>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr>
              <th>Symbol</th><th>Sector</th><th>Signal</th><th>LTP</th><th>1D %</th><th>20D %</th><th>RS20</th>
              <th>vs 60H</th><th>vs 60L</th><th>ATR Coil</th><th>Up/Dn Vol</th><th>BO↑</th><th>BD↓</th><th>Date</th>
            </tr></thead>
            <tbody id="n100Body"></tbody>
          </table>
        </div>
      </section>
    </div>
    <div id="patView" style="display:none;">
      <section id="patMeta" class="idx-bar"></section>
      <section class="dual-grid">
        <div class="col-panel">
          <div class="col-head buy"><h2>▲ Top 10 High-Probability UP (1D / 1H)</h2><span class="muted">DB Bottom · Flag-Pole · Morning Star · Hammer</span></div>
          <div id="patHpUp"><div class="muted">Loading pattern scan...</div></div>
        </div>
        <div class="col-panel">
          <div class="col-head sell"><h2>▼ Top 10 High-Probability DOWN (1D / 1H)</h2><span class="muted">DB Top · Flag-Pole · Evening Star · Hammer</span></div>
          <div id="patHpDn"><div class="muted">Loading pattern scan...</div></div>
        </div>
      </section>
      <section class="dual-grid">
        <div class="table-panel">
          <h3 id="patOtherUpTitle" style="margin-bottom:10px;color:#22c55e;">▲ Other UP Possibilities</h3>
          <div class="table-wrap"><table><thead><tr><th>Symbol</th><th>Sc</th><th>LTP</th><th>Patterns</th><th>Reason</th><th>SL</th><th>TP2</th></tr></thead><tbody id="patOtherUpBody"></tbody></table></div>
        </div>
        <div class="table-panel">
          <h3 id="patOtherDnTitle" style="margin-bottom:10px;color:#ef4444;">▼ Other DOWN Possibilities</h3>
          <div class="table-wrap"><table><thead><tr><th>Symbol</th><th>Sc</th><th>LTP</th><th>Patterns</th><th>Reason</th><th>SL</th><th>TP2</th></tr></thead><tbody id="patOtherDnBody"></tbody></table></div>
        </div>
      </section>
    </div>
    <div id="wmView" style="display:none;">
      <section id="wmMeta" class="idx-bar"></section>
      <section class="dual-grid">
        <div class="col-panel">
          <div class="col-head buy"><h2>▲ Top 10 Weekly / Monthly BO (UP)</h2><span class="muted">ATH · 12M/6M · 52W/26W Breakouts &amp; Coils</span></div>
          <div id="wmHpUp"><div class="muted">Loading W/M scan...</div></div>
        </div>
        <div class="col-panel">
          <div class="col-head sell"><h2>▼ Top 10 Weekly / Monthly BD (DOWN)</h2><span class="muted">12M/6M · 52W/26W Breakdowns &amp; Coils</span></div>
          <div id="wmHpDn"><div class="muted">Loading W/M scan...</div></div>
        </div>
      </section>
      <section class="dual-grid">
        <div class="table-panel">
          <h3 id="wmOtherUpTitle" style="margin-bottom:10px;color:#22c55e;">▲ Other UP Possibilities</h3>
          <div class="table-wrap"><table><thead><tr><th>Symbol</th><th>Sc</th><th>LTP</th><th>Signals</th><th>Reason</th><th>SL</th><th>TP2</th></tr></thead><tbody id="wmOtherUpBody"></tbody></table></div>
        </div>
        <div class="table-panel">
          <h3 id="wmOtherDnTitle" style="margin-bottom:10px;color:#ef4444;">▼ Other DOWN Possibilities</h3>
          <div class="table-wrap"><table><thead><tr><th>Symbol</th><th>Sc</th><th>LTP</th><th>Signals</th><th>Reason</th><th>SL</th><th>TP2</th></tr></thead><tbody id="wmOtherDnBody"></tbody></table></div>
        </div>
      </section>
    </div>
    """

    script = """
    <script>
      let secLeft = 300;
      let posLoaded = false;
      let n100Loaded = false;
      let patLoaded = false;
      let wmLoaded = false;
      let POS_ROWS = [];
      let N100_ROWS = [];
      const btn = () => document.getElementById("refreshBtn");
      const msg = () => document.getElementById("liveMsg");
      const cd  = () => document.getElementById("countdown");

      function switchTab(mode) {
        document.getElementById("intraView").style.display = mode === "intra" ? "" : "none";
        document.getElementById("posView").style.display = mode === "pos" ? "" : "none";
        document.getElementById("n100View").style.display = mode === "n100" ? "" : "none";
        document.getElementById("patView").style.display = mode === "pat" ? "" : "none";
        document.getElementById("wmView").style.display = mode === "wm" ? "" : "none";
        document.getElementById("refreshPosBtn").style.display = mode === "pos" ? "" : "none";
        document.getElementById("refreshN100Btn").style.display = mode === "n100" ? "" : "none";
        document.getElementById("refreshPatBtn").style.display = mode === "pat" ? "" : "none";
        document.getElementById("refreshWmBtn").style.display = mode === "wm" ? "" : "none";
        document.getElementById("tabIntra").style.background = mode === "intra" ? "#0284c7" : "#121931";
        document.getElementById("tabIntra").style.color = mode === "intra" ? "#fff" : "#8ea0c0";
        document.getElementById("tabPos").style.background = mode === "pos" ? "#d97706" : "#121931";
        document.getElementById("tabPos").style.color = mode === "pos" ? "#fff" : "#8ea0c0";
        document.getElementById("tabN100").style.background = mode === "n100" ? "#7c3aed" : "#121931";
        document.getElementById("tabN100").style.color = mode === "n100" ? "#fff" : "#8ea0c0";
        document.getElementById("tabPat").style.background = mode === "pat" ? "#0d9488" : "#121931";
        document.getElementById("tabPat").style.color = mode === "pat" ? "#fff" : "#8ea0c0";
        document.getElementById("tabWm").style.background = mode === "wm" ? "#db2777" : "#121931";
        document.getElementById("tabWm").style.color = mode === "wm" ? "#fff" : "#8ea0c0";
        if (mode === "pos" && !posLoaded) loadPositional();
        if (mode === "n100" && !n100Loaded) loadN100();
        if (mode === "pat" && !patLoaded) loadPatterns();
        if (mode === "wm" && !wmLoaded) loadWm();
      }

      async function triggerRefresh() {
        btn().disabled = true;
        btn().textContent = "⟳ Scanning 36 symbols...";
        msg().textContent = "";
        try {
          const res = await fetch("/api/refresh", { method: "POST" });
          const out = await res.json();
          if (!res.ok || !out.ok) {
            msg().style.color = "#ef4444";
            msg().textContent = "Error: " + (out.error || res.status);
          } else {
            msg().style.color = "#22c55e";
            msg().textContent = "Updated " + out.generated_at;
            setTimeout(() => window.location.reload(), 350);
            return;
          }
        } catch (e) {
          msg().style.color = "#ef4444";
          msg().textContent = "Network error: " + e;
        } finally {
          btn().disabled = false;
          btn().textContent = "⟳ Refresh Intraday";
          secLeft = 300;
        }
      }

      function sparkSvg(points, isPos) {
        if (!points || points.length < 2) return "";
        const w = 110, h = 30;
        const mn = Math.min(...points), mx = Math.max(...points), sp = mx > mn ? mx - mn : 1;
        const coords = points.map((p, i) => `${((i/(points.length-1))*(w-4)+2).toFixed(1)},${(h-3-((p-mn)/sp)*(h-6)).toFixed(1)}`).join(" ");
        return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><polyline fill="none" stroke="${isPos?'#22c55e':'#ef4444'}" stroke-width="1.8" points="${coords}"/></svg>`;
      }

      function posCard(item, rank, side) {
        const s = item[side];
        const b = s.breakdown;
        const badge = s.score >= 7 ? "high" : (s.score >= 5 ? "mid" : "low");
        const accent = side === "buy" ? "#22c55e" : "#ef4444";
        const tags = (s.tags || []).map(t => `<span class="tag">${t}</span>`).join("");
        return `<article class="setup-card ${side}">
          <div class="card-top">
            <div class="rank-sym">
              <span class="rank">#${rank}</span>
              <div>
                <div class="sym-row"><span class="sym">${item.symbol}</span><span class="sector">${item.sector}</span></div>
                <div class="sub-row">
                  <span class="ltp">₹${item.price.toLocaleString('en-IN')}</span>
                  <span class="${item.chg_pct>=0?'pos':'neg'}">${item.chg_pct>=0?'+':''}${item.chg_pct.toFixed(2)}%</span>
                  <span class="${item.rs20_vs_nifty>=0?'pos':'neg'}">RS20 ${item.rs20_vs_nifty>=0?'+':''}${item.rs20_vs_nifty.toFixed(1)}%</span>
                  <span class="muted">RSI ${item.rsi14.toFixed(1)}</span>
                </div>
              </div>
            </div>
            <div class="score-wrap">
              <div class="score-badge ${badge}">${s.score}<span>/10</span></div>
              <div class="side-pill" style="color:${accent}">${side.toUpperCase()}</div>
            </div>
          </div>
          <div class="mid-row"><div class="tags">${tags}</div><div class="spark">${sparkSvg(item.spark, item.chg_pct>=0)}</div></div>
          <div class="levels-grid">
            <div><label>Entry</label><strong>₹${s.entry.toLocaleString('en-IN')}</strong></div>
            <div><label>Stop-Loss</label><strong class="sl-txt">₹${s.sl.toLocaleString('en-IN')}</strong></div>
            <div><label>TP1 (1.5R)</label><strong class="tp-txt">₹${s.tp1.toLocaleString('en-IN')}</strong></div>
            <div><label>TP2 / Target</label><strong class="tp-txt">₹${s.tp2.toLocaleString('en-IN')}</strong></div>
            <div><label>R:R</label><strong>1:${s.rr.toFixed(2)}</strong></div>
          </div>
          <div class="card-foot">
            <div class="bd">1D:${b.struct}/2 · RS20:${b.rs}/2 · MA/Loc:${b.loc}/2 · 1H:${b.trig}/2 · RR:${b.rr}/2</div>
            <div class="foot-actions">
              <span class="bos-info">EMA20 ₹${item.ema20.toLocaleString('en-IN')} · ${item.horizon}</span>
              <button class="copy-btn" onclick="copyTv('${item.tv}', this)">Copy TV</button>
            </div>
          </div>
        </article>`;
      }

      function renderPosPayload(d) {
        const nb = d.nifty_benchmark || {};
        const bCls = nb.htf_bias === "BULLISH" ? "bull" : (nb.htf_bias === "BEARISH" ? "bear" : "rng");
        document.getElementById("posMeta").innerHTML = `
          <div class="idx-pill"><span class="idx-name">NIFTY 1D</span>
            <span class="idx-px">₹${(nb.price||0).toLocaleString('en-IN')}</span>
            <span class="${(nb.ret20_pct||0)>=0?'pos':'neg'}">${(nb.ret20_pct||0)>=0?'+':''}${(nb.ret20_pct||0).toFixed(2)}% (20D)</span>
            <span class="bias-chip ${bCls}">1D ${nb.htf_bias||'N/A'}</span>
          </div>
          <div class="idx-pill"><span class="idx-name">Horizon</span><span>3–10 trading days</span><span class="muted">${d.data_source} · ${d.generated_at}</span></div>
        `;
        document.getElementById("posBuyCards").innerHTML = (d.top_5_buy || []).map((x, i) => posCard(x, i+1, "buy")).join("");
        document.getElementById("posSellCards").innerHTML = (d.top_5_sell || []).map((x, i) => posCard(x, i+1, "sell")).join("");
        POS_ROWS = d.all_stocks || [];
        document.getElementById("posTblTitle").textContent = `Full Equity Positional Scanner (${POS_ROWS.length})`;
        renderPosTable();
        posLoaded = true;
      }

      function renderPosTable() {
        const q = (document.getElementById("posSearch").value || "").trim().toLowerCase();
        const bf = document.getElementById("posBias").value;
        const sb = document.getElementById("posSort").value;
        let rows = POS_ROWS.filter(r => (!q || r.symbol.toLowerCase().includes(q) || r.sector.toLowerCase().includes(q)) && (bf === "ALL" || r.htf_bias === bf));
        rows.sort((a, b) => {
          if (sb === "buy") return b.buy.score - a.buy.score || b.rs20_vs_nifty - a.rs20_vs_nifty;
          if (sb === "sell") return b.sell.score - a.sell.score || a.rs20_vs_nifty - b.rs20_vs_nifty;
          if (sb === "rs_desc") return b.rs20_vs_nifty - a.rs20_vs_nifty;
          if (sb === "rs_asc") return a.rs20_vs_nifty - b.rs20_vs_nifty;
          return 0;
        });
        document.getElementById("posBody").innerHTML = rows.map(r => {
          const bCls = r.htf_bias === "BULLISH" ? "bull" : (r.htf_bias === "BEARISH" ? "bear" : "rng");
          return `<tr>
            <td><strong>${r.symbol}</strong></td>
            <td class="muted">${r.sector}</td>
            <td>₹${r.price.toLocaleString('en-IN')}</td>
            <td class="${r.chg_pct>=0?'pos':'neg'}">${r.chg_pct>=0?'+':''}${r.chg_pct.toFixed(2)}%</td>
            <td class="${r.ret20_pct>=0?'pos':'neg'}">${r.ret20_pct>=0?'+':''}${r.ret20_pct.toFixed(2)}%</td>
            <td class="${r.rs20_vs_nifty>=0?'pos':'neg'}">${r.rs20_vs_nifty>=0?'+':''}${r.rs20_vs_nifty.toFixed(2)}%</td>
            <td><span class="bias-chip ${bCls}">${r.htf_bias}</span></td>
            <td class="muted">₹${r.ema20.toLocaleString('en-IN')} / ₹${r.ema50.toLocaleString('en-IN')}</td>
            <td>${r.rsi14.toFixed(1)}</td>
            <td><strong class="${r.buy.score>=7?'pos':''}">${r.buy.score}/10</strong></td>
            <td><strong class="${r.sell.score>=7?'neg':''}">${r.sell.score}/10</strong></td>
            <td class="muted">${r.last_bar_ist}</td>
          </tr>`;
        }).join("");
      }

      async function loadPositional() {
        try {
          const res = await fetch("/api/positional");
          if (res.ok) {
            const out = await res.json();
            if (out.ok && out.data) { renderPosPayload(out.data); return; }
          }
          await triggerPosRefresh();
        } catch (e) {
          document.getElementById("posBuyCards").innerHTML = `<div class="muted">Error loading positional data: ${e}</div>`;
        }
      }

      async function triggerPosRefresh() {
        const pb = document.getElementById("refreshPosBtn");
        pb.disabled = true; pb.textContent = "⟳ Scanning 34 equities (1H/1D)...";
        try {
          const res = await fetch("/api/refresh_positional", { method: "POST" });
          const out = await res.json();
          if (res.ok && out.ok && out.data) renderPosPayload(out.data);
          else alert("Positional scan error: " + (out.error || res.status));
        } catch (e) {
          alert("Network error: " + e);
        } finally {
          pb.disabled = false; pb.textContent = "⟳ Scan 1H / 1D Swings";
        }
      }

      function n100Card(item, rank, side, scoreKey, planKey, label) {
        const sc = item.scores[scoreKey];
        const p = item[planKey];
        const badge = sc >= 7 ? "high" : (sc >= 5 ? "mid" : "low");
        const accent = side === "buy" ? "#22c55e" : "#ef4444";
        const tags = (side === "buy" ? item.tags_long : item.tags_short).slice(0, 5).map(t => `<span class="tag">${t}</span>`).join("");
        const uvCls = item.up_dn_vol >= 1.15 ? "pos" : (item.up_dn_vol <= 0.85 ? "neg" : "muted");
        return `<article class="setup-card ${side}">
          <div class="card-top">
            <div class="rank-sym">
              <span class="rank">#${rank}</span>
              <div>
                <div class="sym-row"><span class="sym">${item.symbol}</span><span class="sector">${item.sector}</span></div>
                <div class="sub-row">
                  <span class="ltp">₹${item.price.toLocaleString('en-IN')}</span>
                  <span class="${item.chg1d>=0?'pos':'neg'}">${item.chg1d>=0?'+':''}${item.chg1d.toFixed(2)}%</span>
                  <span class="${item.rs20>=0?'pos':'neg'}">RS20 ${item.rs20>=0?'+':''}${item.rs20.toFixed(1)}%</span>
                  <span class="muted">RSI ${item.rsi14.toFixed(1)}</span>
                </div>
              </div>
            </div>
            <div class="score-wrap">
              <div class="score-badge ${badge}">${sc}<span>/10</span></div>
              <div class="side-pill" style="color:${accent}">${label}</div>
            </div>
          </div>
          <div class="mid-row"><div class="tags">${tags || `<span class="tag">${label}</span>`}</div></div>
          <div class="levels-grid">
            <div><label>Entry</label><strong>₹${p.entry.toLocaleString('en-IN')}</strong></div>
            <div><label>Stop-Loss</label><strong class="sl-txt">₹${p.sl.toLocaleString('en-IN')}</strong></div>
            <div><label>TP1 (1.5R)</label><strong class="tp-txt">₹${p.tp1.toLocaleString('en-IN')}</strong></div>
            <div><label>TP2 / Roll</label><strong class="tp-txt">₹${p.tp2.toLocaleString('en-IN')}</strong></div>
            <div><label>R:R</label><strong>1:${p.rr.toFixed(2)}</strong></div>
          </div>
          <div class="card-foot">
            <div class="bd">60H ${item.dist_60h_pct>=0?'+':''}${item.dist_60h_pct.toFixed(1)}% · 60L ${item.dist_60l_pct>=0?'+':''}${item.dist_60l_pct.toFixed(1)}% · ATRr ${item.atr_ratio.toFixed(2)} · <span class="${uvCls}">Up/Dn ${item.up_dn_vol.toFixed(2)}×</span></div>
            <div class="foot-actions"><button class="copy-btn" onclick="copyTv('NSE:${item.symbol}', this)">Copy TV</button></div>
          </div>
        </article>`;
      }

      function renderN100Payload(d) {
        const nf = d.nifty || {};
        document.getElementById("n100Meta").innerHTML = `
          <div class="idx-pill"><span class="idx-name">NIFTY 100 Benchmark</span>
            <span class="idx-px">₹${(nf.price||0).toLocaleString('en-IN')}</span>
            <span class="${(nf.ret20||0)>=0?'pos':'neg'}">20D ${(nf.ret20||0)>=0?'+':''}${(nf.ret20||0).toFixed(2)}%</span>
            <span class="${(nf.ret60||0)>=0?'pos':'neg'}">60D ${(nf.ret60||0)>=0?'+':''}${(nf.ret60||0).toFixed(2)}%</span>
          </div>
          <div class="idx-pill"><span class="idx-name">Analyzed</span><span>${d.analyzed} stocks</span><span class="muted">15–30D / Rollover · ${d.generated_at}</span></div>`;
        const upList = [...(d.recent_breakout_up||[]), ...(d.near_breakout_up||[])].slice(0, 6);
        const dnList = [...(d.recent_breakdown_dn||[]), ...(d.near_breakdown_dn||[])].slice(0, 6);
        document.getElementById("n100BoUp").innerHTML = upList.length ? upList.map((x, i) => n100Card(x, i+1, "buy", "bo_up", "long_plan", "BO LONG")).join("") : '<div class="muted">No stocks currently match.</div>';
        document.getElementById("n100BoDn").innerHTML = dnList.length ? dnList.map((x, i) => n100Card(x, i+1, "sell", "bo_dn", "short_plan", "BD SHORT")).join("") : '<div class="muted">No stocks currently match.</div>';
        document.getElementById("n100B2T").innerHTML = (d.bottom_to_top||[]).length ? d.bottom_to_top.map((x, i) => n100Card(x, i+1, "buy", "b2t", "long_plan", "B→T LONG")).join("") : '<div class="muted">No stocks currently match.</div>';
        document.getElementById("n100T2B").innerHTML = (d.top_to_bottom||[]).length ? d.top_to_bottom.map((x, i) => n100Card(x, i+1, "sell", "t2b", "short_plan", "T→B SHORT")).join("") : '<div class="muted">No stocks currently match.</div>';
        N100_ROWS = d.all_stocks || [];
        document.getElementById("n100TblTitle").textContent = `Full NIFTY 100 Monthly Scanner (${N100_ROWS.length})`;
        renderN100Table();
        n100Loaded = true;
      }

      function renderN100Table() {
        const q = (document.getElementById("n100Search").value || "").trim().toLowerCase();
        const fl = document.getElementById("n100Filter").value;
        const sb = document.getElementById("n100Sort").value;
        let rows = N100_ROWS.filter(r => (!q || r.symbol.toLowerCase().includes(q) || r.sector.toLowerCase().includes(q)) && (fl === "ALL" || r.flags[fl]));
        rows.sort((a, b) => {
          if (sb === "bo_up") return b.scores.bo_up - a.scores.bo_up || b.up_dn_vol - a.up_dn_vol;
          if (sb === "bo_dn") return b.scores.bo_dn - a.scores.bo_dn || a.up_dn_vol - b.up_dn_vol;
          if (sb === "accum") return b.up_dn_vol - a.up_dn_vol;
          if (sb === "distrib") return a.up_dn_vol - b.up_dn_vol;
          if (sb === "rs20") return b.rs20 - a.rs20;
          return 0;
        });
        document.getElementById("n100Body").innerHTML = rows.map(r => {
          const f = r.flags;
          const sig = f.fresh_bo_up ? "Fresh BO↑" : f.near_bo_up ? "Near BO↑" : f.bottom_to_top ? "Bot→Top" : f.fresh_bo_dn ? "Fresh BD↓" : f.near_bo_dn ? "Near BD↓" : f.top_to_bottom ? "Top→Bot" : "—";
          return `<tr>
            <td><strong>${r.symbol}</strong></td><td class="muted">${r.sector}</td><td>${sig}</td>
            <td>₹${r.price.toLocaleString('en-IN')}</td>
            <td class="${r.chg1d>=0?'pos':'neg'}">${r.chg1d>=0?'+':''}${r.chg1d.toFixed(2)}%</td>
            <td class="${r.ret20>=0?'pos':'neg'}">${r.ret20>=0?'+':''}${r.ret20.toFixed(2)}%</td>
            <td class="${r.rs20>=0?'pos':'neg'}">${r.rs20>=0?'+':''}${r.rs20.toFixed(1)}%</td>
            <td>${r.dist_60h_pct>=0?'+':''}${r.dist_60h_pct.toFixed(1)}%</td>
            <td>${r.dist_60l_pct>=0?'+':''}${r.dist_60l_pct.toFixed(1)}%</td>
            <td>${r.atr_ratio.toFixed(2)}</td>
            <td class="${r.up_dn_vol>=1.15?'pos':r.up_dn_vol<=0.85?'neg':''}">${r.up_dn_vol.toFixed(2)}×</td>
            <td><strong>${r.scores.bo_up}/10</strong></td>
            <td><strong>${r.scores.bo_dn}/10</strong></td>
            <td class="muted">${r.last_date}</td>
          </tr>`;
        }).join("");
      }

      async function loadN100() {
        try {
          const res = await fetch("/api/nifty100");
          if (res.ok) {
            const out = await res.json();
            if (out.ok && out.data) { renderN100Payload(out.data); return; }
          }
          await triggerN100Refresh();
        } catch (e) {
          document.getElementById("n100BoUp").innerHTML = `<div class="muted">Error loading NIFTY 100 scan: ${e}</div>`;
        }
      }

      async function triggerN100Refresh() {
        const nb = document.getElementById("refreshN100Btn");
        nb.disabled = true; nb.textContent = "⟳ Scanning NIFTY 100...";
        try {
          const res = await fetch("/api/refresh_nifty100", { method: "POST" });
          const out = await res.json();
          if (res.ok && out.ok && out.data) renderN100Payload(out.data);
          else alert("NIFTY 100 scan error: " + (out.error || res.status));
        } catch (e) {
          alert("Network error: " + e);
        } finally {
          nb.disabled = false; nb.textContent = "⟳ Scan NIFTY 100";
        }
      }

      function patCard(item, rank, side) {
        const key = side === "buy" ? "up" : "down";
        const d = item[key];
        const badge = d.score >= 7 ? "high" : (d.score >= 5 ? "mid" : "low");
        const accent = side === "buy" ? "#22c55e" : "#ef4444";
        const tags = (d.patterns || []).map(t => `<span class="tag">${t}</span>`).join("");
        return `<article class="setup-card ${side}">
          <div class="card-top">
            <div class="rank-sym">
              <span class="rank">#${rank}</span>
              <div>
                <div class="sym-row"><span class="sym">${item.symbol}</span><span class="sector">${item.sector}</span></div>
                <div class="sub-row">
                  <span class="ltp">₹${item.price.toLocaleString('en-IN')}</span>
                  <span class="${item.chg1d>=0?'pos':'neg'}">${item.chg1d>=0?'+':''}${item.chg1d.toFixed(2)}%</span>
                  <span class="${item.rs20>=0?'pos':'neg'}">RS20 ${item.rs20>=0?'+':''}${item.rs20.toFixed(1)}%</span>
                  <span class="muted">RSI ${item.rsi14.toFixed(1)}</span>
                </div>
              </div>
            </div>
            <div class="score-wrap">
              <div class="score-badge ${badge}">${d.score}<span>/10</span></div>
              <div class="side-pill" style="color:${accent}">${side==='buy'?'UP':'DOWN'}</div>
            </div>
          </div>
          <div class="mid-row"><div class="tags">${tags}</div></div>
          <div style="font-size:0.74rem;color:#cbd5e1;margin-bottom:7px;line-height:1.35;"><strong>Reason:</strong> ${d.reason}</div>
          <div class="levels-grid">
            <div><label>Entry</label><strong>₹${d.entry.toLocaleString('en-IN')}</strong></div>
            <div><label>Stop-Loss</label><strong class="sl-txt">₹${d.sl.toLocaleString('en-IN')}</strong></div>
            <div><label>TP1 (1.5R)</label><strong class="tp-txt">₹${d.tp1.toLocaleString('en-IN')}</strong></div>
            <div><label>TP2</label><strong class="tp-txt">₹${d.tp2.toLocaleString('en-IN')}</strong></div>
            <div><label>R:R</label><strong>1:${d.rr.toFixed(2)}</strong></div>
          </div>
          <div class="card-foot">
            <div class="bd">Up/Dn ${item.up_dn_vol.toFixed(2)}× · ${item.last_date}</div>
            <div class="foot-actions"><button class="copy-btn" onclick="copyTv('NSE:${item.symbol}', this)">Copy TV</button></div>
          </div>
        </article>`;
      }

      function renderOtherPatRows(elId, rows, key) {
        document.getElementById(elId).innerHTML = (rows || []).map(r => {
          const d = r[key];
          return `<tr>
            <td><strong>${r.symbol}</strong></td>
            <td><strong>${d.score}/10</strong></td>
            <td>₹${r.price.toLocaleString('en-IN')}</td>
            <td class="muted">${(d.patterns||[]).slice(0,3).join(', ')}</td>
            <td style="white-space:normal;min-width:200px;font-size:0.75rem;">${d.reason}</td>
            <td class="sl-txt">₹${d.sl.toLocaleString('en-IN')}</td>
            <td class="tp-txt">₹${d.tp2.toLocaleString('en-IN')}</td>
          </tr>`;
        }).join("") || '<tr><td colspan="7" class="muted">None found.</td></tr>';
      }

      function renderPatPayload(p) {
        const nf = p.nifty || {};
        document.getElementById("patMeta").innerHTML = `
          <div class="idx-pill"><span class="idx-name">High-Probability</span>
            <span class="pos">${(p.high_prob_up||[]).length} UP</span> · <span class="neg">${(p.high_prob_down||[]).length} DOWN</span>
            <span class="muted">Score ≥ 6/10</span>
          </div>
          <div class="idx-pill"><span class="idx-name">NIFTY 20D</span>
            <span class="${(nf.ret20||0)>=0?'pos':'neg'}">${(nf.ret20||0)>=0?'+':''}${(nf.ret20||0).toFixed(2)}%</span>
            <span class="muted">${p.analyzed} stocks · ${p.generated_at}</span>
          </div>`;
        document.getElementById("patHpUp").innerHTML = (p.high_prob_up||[]).length ? p.high_prob_up.map((x, i) => patCard(x, i+1, "buy")).join("") : '<div class="muted">No high-probability UP patterns right now.</div>';
        document.getElementById("patHpDn").innerHTML = (p.high_prob_down||[]).length ? p.high_prob_down.map((x, i) => patCard(x, i+1, "sell")).join("") : '<div class="muted">No high-probability DOWN patterns right now.</div>';
        document.getElementById("patOtherUpTitle").textContent = `▲ Other UP Possibilities (${(p.other_up||[]).length})`;
        document.getElementById("patOtherDnTitle").textContent = `▼ Other DOWN Possibilities (${(p.other_down||[]).length})`;
        renderOtherPatRows("patOtherUpBody", p.other_up, "up");
        renderOtherPatRows("patOtherDnBody", p.other_down, "down");
        patLoaded = true;
      }

      async function loadPatterns() {
        try {
          const res = await fetch("/api/patterns");
          if (res.ok) {
            const out = await res.json();
            if (out.ok && out.data) { renderPatPayload(out.data); return; }
          }
          await triggerPatRefresh();
        } catch (e) {
          document.getElementById("patHpUp").innerHTML = `<div class="muted">Error: ${e}</div>`;
        }
      }

      async function triggerPatRefresh() {
        const pb = document.getElementById("refreshPatBtn");
        pb.disabled = true; pb.textContent = "⟳ Scanning patterns...";
        try {
          const res = await fetch("/api/refresh_patterns", { method: "POST" });
          const out = await res.json();
          if (res.ok && out.ok && out.data) renderPatPayload(out.data);
          else alert("Pattern scan error: " + (out.error || res.status));
        } catch (e) {
          alert("Network error: " + e);
        } finally {
          pb.disabled = false; pb.textContent = "⟳ Scan Patterns";
        }
      }

      function wmCard(item, rank, side) {
        const key = side === "buy" ? "up" : "down";
        const d = item[key];
        const badge = d.score >= 7 ? "high" : (d.score >= 5 ? "mid" : "low");
        const accent = side === "buy" ? "#22c55e" : "#ef4444";
        const tags = (d.tags || []).map(t => `<span class="tag">${t}</span>`).join("");
        return `<article class="setup-card ${side}">
          <div class="card-top">
            <div class="rank-sym">
              <span class="rank">#${rank}</span>
              <div>
                <div class="sym-row"><span class="sym">${item.symbol}</span><span class="sector">${item.sector}</span></div>
                <div class="sub-row">
                  <span class="ltp">₹${item.price.toLocaleString('en-IN')}</span>
                  <span class="${item.chg_w>=0?'pos':'neg'}">1W ${item.chg_w>=0?'+':''}${item.chg_w.toFixed(2)}%</span>
                  <span class="${item.rs3m>=0?'pos':'neg'}">RS3M ${item.rs3m>=0?'+':''}${item.rs3m.toFixed(1)}%</span>
                  <span class="muted">W-RSI ${item.rsi_w.toFixed(1)}</span>
                </div>
              </div>
            </div>
            <div class="score-wrap">
              <div class="score-badge ${badge}">${d.score}<span>/10</span></div>
              <div class="side-pill" style="color:${accent}">${side==='buy'?'BO UP':'BD DOWN'}</div>
            </div>
          </div>
          <div class="mid-row"><div class="tags">${tags}</div></div>
          <div style="font-size:0.74rem;color:#cbd5e1;margin-bottom:7px;line-height:1.35;"><strong>Reason:</strong> ${d.reason}</div>
          <div class="levels-grid">
            <div><label>Entry</label><strong>₹${d.entry.toLocaleString('en-IN')}</strong></div>
            <div><label>Stop-Loss</label><strong class="sl-txt">₹${d.sl.toLocaleString('en-IN')}</strong></div>
            <div><label>TP1 (1.5R)</label><strong class="tp-txt">₹${d.tp1.toLocaleString('en-IN')}</strong></div>
            <div><label>TP2 (2.5R)</label><strong class="tp-txt">₹${d.tp2.toLocaleString('en-IN')}</strong></div>
            <div><label>R:R</label><strong>1:${d.rr.toFixed(2)}</strong></div>
          </div>
          <div class="card-foot">
            <div class="bd">ATH ${item.d_ath>=0?'+':''}${item.d_ath.toFixed(1)}% · 52H ${item.d_w52h>=0?'+':''}${item.d_w52h.toFixed(1)}% · 4W Coil ${item.w4_rng.toFixed(1)}%</div>
            <div class="foot-actions"><button class="copy-btn" onclick="copyTv('NSE:${item.symbol}', this)">Copy TV</button></div>
          </div>
        </article>`;
      }

      function renderOtherWmRows(elId, rows, key) {
        document.getElementById(elId).innerHTML = (rows || []).map(r => {
          const d = r[key];
          return `<tr>
            <td><strong>${r.symbol}</strong></td>
            <td><strong>${d.score}/10</strong></td>
            <td>₹${r.price.toLocaleString('en-IN')}</td>
            <td class="muted">${(d.tags||[]).slice(0,3).join(', ')}</td>
            <td style="white-space:normal;min-width:200px;font-size:0.75rem;">${d.reason}</td>
            <td class="sl-txt">₹${d.sl.toLocaleString('en-IN')}</td>
            <td class="tp-txt">₹${d.tp2.toLocaleString('en-IN')}</td>
          </tr>`;
        }).join("") || '<tr><td colspan="7" class="muted">None found.</td></tr>';
      }

      function renderWmPayload(p) {
        const nf = p.nifty || {};
        document.getElementById("wmMeta").innerHTML = `
          <div class="idx-pill"><span class="idx-name">High-Probability (1W/1M)</span>
            <span class="pos">${(p.high_prob_up||[]).length} BO UP</span> · <span class="neg">${(p.high_prob_down||[]).length} BD DOWN</span>
            <span class="muted">Score ≥ 5/10</span>
          </div>
          <div class="idx-pill"><span class="idx-name">NIFTY 3M</span>
            <span class="${(nf.ret3m||0)>=0?'pos':'neg'}">${(nf.ret3m||0)>=0?'+':''}${(nf.ret3m||0).toFixed(2)}%</span>
            <span class="muted">${p.analyzed} stocks · ${p.generated_at}</span>
          </div>`;
        document.getElementById("wmHpUp").innerHTML = (p.high_prob_up||[]).length ? p.high_prob_up.map((x, i) => wmCard(x, i+1, "buy")).join("") : '<div class="muted">No high-probability BO setups right now.</div>';
        document.getElementById("wmHpDn").innerHTML = (p.high_prob_down||[]).length ? p.high_prob_down.map((x, i) => wmCard(x, i+1, "sell")).join("") : '<div class="muted">No high-probability BD setups right now.</div>';
        document.getElementById("wmOtherUpTitle").textContent = `▲ Other UP Possibilities (${(p.other_up||[]).length})`;
        document.getElementById("wmOtherDnTitle").textContent = `▼ Other DOWN Possibilities (${(p.other_down||[]).length})`;
        renderOtherWmRows("wmOtherUpBody", p.other_up, "up");
        renderOtherWmRows("wmOtherDnBody", p.other_down, "down");
        wmLoaded = true;
      }

      async function loadWm() {
        try {
          const res = await fetch("/api/htf_bo");
          if (res.ok) {
            const out = await res.json();
            if (out.ok && out.data) { renderWmPayload(out.data); return; }
          }
          await triggerWmRefresh();
        } catch (e) {
          document.getElementById("wmHpUp").innerHTML = `<div class="muted">Error: ${e}</div>`;
        }
      }

      async function triggerWmRefresh() {
        const wb = document.getElementById("refreshWmBtn");
        wb.disabled = true; wb.textContent = "⟳ Scanning W/M...";
        try {
          const res = await fetch("/api/refresh_htf_bo", { method: "POST" });
          const out = await res.json();
          if (res.ok && out.ok && out.data) renderWmPayload(out.data);
          else alert("W/M scan error: " + (out.error || res.status));
        } catch (e) {
          alert("Network error: " + e);
        } finally {
          wb.disabled = false; wb.textContent = "⟳ Scan W/M BO-BD";
        }
      }

      function isIstAutoWindow() {
        const parts = new Intl.DateTimeFormat("en-GB", {
          timeZone: "Asia/Kolkata", weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false
        }).formatToParts(new Date());
        const map = Object.fromEntries(parts.map(p => [p.type, p.value]));
        if (map.weekday === "Sat" || map.weekday === "Sun") return false;
        const mins = parseInt(map.hour, 10) * 60 + parseInt(map.minute, 10);
        return mins >= 540 && mins <= 960; // 09:00 to 16:00 IST
      }

      setInterval(() => {
        const auto = document.getElementById("autoRefresh")?.checked;
        if (!auto) { cd().textContent = "Manual (Paused)"; return; }
        if (!isIstAutoWindow()) { cd().textContent = "Manual (Auto 9–4 IST)"; secLeft = 300; return; }
        secLeft -= 1;
        if (secLeft <= 0) { secLeft = 300; triggerRefresh(); return; }
        cd().textContent = "Next: " + String(Math.floor(secLeft / 60)).padStart(2, "0") + ":" + String(secLeft % 60).padStart(2, "0");
      }, 1000);
    </script>
    """

    # Inject live bar in header
    if '<div class="header-right">' in page_html:
        page_html = page_html.replace('<div class="header-right">', '<div class="header-right">' + controls, 1)
    # Wrap intraday content inside #intraView and add tab bar + positional panel
    if '<section class="idx-bar">' in page_html:
        page_html = page_html.replace('<section class="idx-bar">', tab_bar + '<div id="intraView"><section class="idx-bar">', 1)
    if "<footer>" in page_html:
        page_html = page_html.replace("<footer>", "</div>" + pos_panel + "<footer>", 1)
    if "</body>" in page_html:
        page_html = page_html.replace("</body>", script + "</body>", 1)
    return page_html


@app.route("/")
def index() -> Response:
    if not HTML_PATH.exists():
        with _refresh_lock:
            if not HTML_PATH.exists():
                _run_scan()
    return Response(_inject_live_and_tabs(HTML_PATH.read_text(encoding="utf-8")), mimetype="text/html")


@app.route("/api/data")
def api_data():
    if not DATA_PATH.exists():
        return jsonify({"ok": False, "error": "No scan data yet."}), 404
    return jsonify({"ok": True, "fyers": fp.status_info(), "last_error": _last_error, "data": json.loads(DATA_PATH.read_text(encoding="utf-8"))})


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    if not _refresh_lock.acquire(blocking=False):
        return jsonify({"ok": False, "error": "A refresh scan is already running."}), 429
    try:
        payload = _run_scan()
        return jsonify({"ok": True, "generated_at": payload["generated_at"], "source": payload["data_source"], "analyzed": len(payload["all_stocks"])})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    finally:
        _refresh_lock.release()


@app.route("/api/positional")
def api_positional():
    if not POS_PATH.exists():
        return jsonify({"ok": False, "error": "No positional scan yet."}), 404
    return jsonify({"ok": True, "data": json.loads(POS_PATH.read_text(encoding="utf-8"))})


@app.route("/api/refresh_positional", methods=["POST"])
def api_refresh_positional():
    if not _pos_lock.acquire(blocking=False):
        return jsonify({"ok": False, "error": "A positional scan is already running."}), 429
    try:
        payload = pos_scanner.run_positional_scan(force_source="auto", save_json=True)
        return jsonify({"ok": True, "data": payload})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    finally:
        _pos_lock.release()


@app.route("/api/nifty100")
def api_nifty100():
    if not N100_PATH.exists():
        return jsonify({"ok": False, "error": "No NIFTY 100 scan yet."}), 404
    return jsonify({"ok": True, "data": json.loads(N100_PATH.read_text(encoding="utf-8"))})


@app.route("/api/refresh_nifty100", methods=["POST"])
def api_refresh_nifty100():
    if not _n100_lock.acquire(blocking=False):
        return jsonify({"ok": False, "error": "A NIFTY 100 scan is already running."}), 429
    try:
        payload = n100_scanner.run_nifty100_scan(save_json=True)
        return jsonify({"ok": True, "data": payload})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    finally:
        _n100_lock.release()


@app.route("/api/patterns")
def api_patterns():
    if not PAT_PATH.exists():
        return jsonify({"ok": False, "error": "No pattern scan yet."}), 404
    return jsonify({"ok": True, "data": json.loads(PAT_PATH.read_text(encoding="utf-8"))})


@app.route("/api/refresh_patterns", methods=["POST"])
def api_refresh_patterns():
    if not _pat_lock.acquire(blocking=False):
        return jsonify({"ok": False, "error": "A pattern scan is already running."}), 429
    try:
        payload = pat_scanner.run_pattern_scan(save_json=True)
        return jsonify({"ok": True, "data": payload})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    finally:
        _pat_lock.release()


@app.route("/api/htf_bo")
def api_htf_bo():
    if not WM_PATH.exists():
        return jsonify({"ok": False, "error": "No W/M BO-BD scan yet."}), 404
    return jsonify({"ok": True, "data": json.loads(WM_PATH.read_text(encoding="utf-8"))})


@app.route("/api/refresh_htf_bo", methods=["POST"])
def api_refresh_htf_bo():
    if not _wm_lock.acquire(blocking=False):
        return jsonify({"ok": False, "error": "A W/M BO-BD scan is already running."}), 429
    try:
        payload = wm_scanner.run_htf_bo_scan(save_json=True)
        return jsonify({"ok": True, "data": payload})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    finally:
        _wm_lock.release()


@app.route("/fyers/login")
def fyers_login():
    if not fp.is_configured():
        guide = f"""
        <!DOCTYPE html><html><head><meta charset="utf-8"><title>Setup FYERS .env</title></head>
        <body style="font-family:Segoe UI,sans-serif;background:#0b1020;color:#e5ecf6;padding:40px;line-height:1.6;">
          <div style="max-width:680px;margin:0 auto;background:#121931;border:1px solid #263259;border-radius:14px;padding:28px;">
            <h2 style="margin-top:0;color:#38bdf8;">FYERS API v3 Local Setup (FREE)</h2>
            <ol>
              <li>Create a Non-Trading app at <a href="https://fyers.in/web/api-dashboard/user-apps" style="color:#22c55e;">FYERS API Dashboard</a>.</li>
              <li>Set <strong>Redirect URL</strong> to <code>{html.escape(fp.get_redirect_uri())}</code>.</li>
              <li>Copy <code>.env.example</code> to <code>.env</code> and fill App ID &amp; Secret ID locally.</li>
            </ol>
            <p><a href="/" style="color:#38bdf8;">← Back to Dashboard</a></p>
          </div>
        </body></html>
        """
        return Response(guide, mimetype="text/html", status=200)
    try:
        auth_url, _ = fp.get_auth_url()
        return redirect(auth_url)
    except Exception as exc:
        return Response(f"FYERS login error: {html.escape(str(exc))}", status=500)


@app.route("/fyers/callback")
def fyers_callback():
    auth_code = request.args.get("auth_code") or request.args.get("code")
    if not auth_code:
        err = request.args.get("message") or request.args.get("error") or "No auth_code received."
        return Response(f"<body style='background:#0b1020;color:#fca5a5;padding:40px;'><h2>FYERS Login Failed</h2><p>{html.escape(err)}</p></body>", status=400)
    try:
        fp.exchange_auth_code(auth_code)
        if _refresh_lock.acquire(blocking=False):
            try:
                _run_scan()
            finally:
                _refresh_lock.release()
        return redirect("/")
    except Exception as exc:
        return Response(f"<body style='background:#0b1020;color:#fca5a5;padding:40px;'><h2>FYERS Token Error</h2><p>{html.escape(str(exc))}</p></body>", status=500)


def main() -> None:
    port = 8787
    url = f"http://127.0.0.1:{port}/"
    print(f"Starting NSE Live Dashboard (Intraday + Positional) at {url}")
    print(f"FYERS status: {fp.status_info()}")
    if "--no-browser" not in __import__("sys").argv:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
