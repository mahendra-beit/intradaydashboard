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

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "dashboard_data.json"
HTML_PATH = BASE_DIR / "nse_ms_dashboard.html"
POS_PATH = BASE_DIR / "positional_data.json"

app = Flask(__name__)
_refresh_lock = threading.Lock()
_pos_lock = threading.Lock()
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
      <button id="refreshPosBtn" onclick="triggerPosRefresh()" style="
        display:none;background:#d97706;color:#fff;border:none;border-radius:8px;padding:7px 13px;
        font-size:0.8rem;font-weight:700;cursor:pointer;margin-left:auto;">⟳ Scan 1H / 1D Swings</button>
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
    """

    script = """
    <script>
      let secLeft = 300;
      let posLoaded = false;
      let POS_ROWS = [];
      const btn = () => document.getElementById("refreshBtn");
      const msg = () => document.getElementById("liveMsg");
      const cd  = () => document.getElementById("countdown");

      function switchTab(mode) {
        const isIntra = mode === "intra";
        document.getElementById("intraView").style.display = isIntra ? "" : "none";
        document.getElementById("posView").style.display = isIntra ? "none" : "";
        document.getElementById("refreshPosBtn").style.display = isIntra ? "none" : "";
        document.getElementById("tabIntra").style.background = isIntra ? "#0284c7" : "#121931";
        document.getElementById("tabIntra").style.color = isIntra ? "#fff" : "#8ea0c0";
        document.getElementById("tabPos").style.background = isIntra ? "#121931" : "#d97706";
        document.getElementById("tabPos").style.color = isIntra ? "#8ea0c0" : "#fff";
        if (!isIntra && !posLoaded) loadPositional();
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
