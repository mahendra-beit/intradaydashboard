#!/usr/bin/env python3
"""
Live auto-refreshing local web server for the NSE 5m/15m Market Structure Dashboard.

Data Priority:
  1. FYERS API v3 (FREE Standard Plan) when configured in .env and logged in today
  2. Automatic fallback to yfinance (5m / 15m NSE) when Fyers token isn't active yet

Routes:
  GET  /                -> Interactive dark-mode dashboard (Top 5 Buy, Top 5 Sell, full F&O table)
  GET  /api/data        -> Latest dashboard_data.json payload + Fyers auth status
  POST /api/refresh     -> Re-runs the live scan (Fyers-first, yfinance fallback)
  GET  /fyers/login     -> Starts local FYERS browser OAuth login
  GET  /fyers/callback  -> Receives auth_code, saves daily token locally, triggers Fyers scan

Run:
  python nse_live_dashboard.py
Then open http://127.0.0.1:8787 in your browser.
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

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "dashboard_data.json"
HTML_PATH = BASE_DIR / "nse_ms_dashboard.html"

app = Flask(__name__)
_refresh_lock = threading.Lock()
_last_error: str | None = None


def _run_scan() -> dict[str, Any]:
    """Execute one live scan (FYERS API v3 if daily token is valid, else yfinance)."""
    global _last_error
    try:
        now = datetime.now(IST)
        if not fp.is_token_valid() and fp.is_totp_configured():
            fp.auto_login_totp()
        if fp.is_token_valid():
            d5_map, d15_map, skipped = fp.fetch_fyers_data(scanner.UNIVERSE)
            data_source = "Live Server · FYERS API v3 (Exact NSE 5m/15m)"
            if not d5_map:
                # Fallback gracefully if token was revoked or API temporarily unreachable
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


def _inject_live_controls(page_html: str) -> str:
    """Inject live Refresh button, FYERS Login/Status badge & 5-min auto-refresh bar."""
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
    <div id="live-bar" style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:6px;">
      {fyers_btn}
      <button id="refreshBtn" onclick="triggerRefresh()" style="
        background:#0284c7;color:#fff;border:none;border-radius:8px;padding:6px 13px;
        font-size:0.8rem;font-weight:700;cursor:pointer;">⟳ Refresh Live Data</button>
      <label style="font-size:0.78rem;color:#8ea0c0;display:flex;align-items:center;gap:5px;cursor:pointer;">
        <input id="autoRefresh" type="checkbox" checked /> Auto (5 min)
      </label>
      <span id="countdown" style="font-size:0.76rem;color:#8ea0c0;">Next: 05:00</span>
      <span id="liveMsg" style="font-size:0.76rem;color:#38bdf8;"></span>
    </div>
    <script>
      let secLeft = 300;
      const btn = () => document.getElementById("refreshBtn");
      const msg = () => document.getElementById("liveMsg");
      const cd  = () => document.getElementById("countdown");
      async function triggerRefresh() {{
        btn().disabled = true;
        btn().textContent = "⟳ Scanning 36 symbols...";
        msg().textContent = "";
        try {{
          const res = await fetch("/api/refresh", {{ method: "POST" }});
          const out = await res.json();
          if (!res.ok || !out.ok) {{
            msg().style.color = "#ef4444";
            msg().textContent = "Error: " + (out.error || res.status);
          }} else {{
            msg().style.color = "#22c55e";
            msg().textContent = "Updated " + out.generated_at + " (" + out.source + ")";
            setTimeout(() => window.location.reload(), 400);
            return;
          }}
        }} catch (e) {{
          msg().style.color = "#ef4444";
          msg().textContent = "Network error: " + e;
        }} finally {{
          btn().disabled = false;
          btn().textContent = "⟳ Refresh Live Data";
          secLeft = 300;
        }}
      }}
      setInterval(() => {{
        const auto = document.getElementById("autoRefresh")?.checked;
        if (!auto) {{ cd().textContent = "Auto: Off"; return; }}
        secLeft -= 1;
        if (secLeft <= 0) {{ secLeft = 300; triggerRefresh(); return; }}
        const m = String(Math.floor(secLeft / 60)).padStart(2, "0");
        const s = String(secLeft % 60).padStart(2, "0");
        cd().textContent = "Next: " + m + ":" + s;
      }}, 1000);
    </script>
    """
    marker = '<div class="header-right">'
    if marker in page_html:
        return page_html.replace(marker, marker + controls, 1)
    return page_html


@app.route("/")
def index() -> Response:
    if not HTML_PATH.exists():
        with _refresh_lock:
            if not HTML_PATH.exists():
                _run_scan()
    return Response(_inject_live_controls(HTML_PATH.read_text(encoding="utf-8")), mimetype="text/html")


@app.route("/api/data")
def api_data():
    if not DATA_PATH.exists():
        return jsonify({"ok": False, "error": "No scan data yet. POST /api/refresh first."}), 404
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    return jsonify({"ok": True, "fyers": fp.status_info(), "last_error": _last_error, "data": data})


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    if not _refresh_lock.acquire(blocking=False):
        return jsonify({"ok": False, "error": "A refresh scan is already running."}), 429
    try:
        payload = _run_scan()
        return jsonify(
            {
                "ok": True,
                "generated_at": payload["generated_at"],
                "source": payload["data_source"],
                "analyzed": len(payload["all_stocks"]),
                "skipped": payload["skipped_symbols"],
            }
        )
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    finally:
        _refresh_lock.release()


@app.route("/fyers/login")
def fyers_login():
    if not fp.is_configured():
        guide = f"""
        <!DOCTYPE html><html><head><meta charset="utf-8"><title>Setup FYERS .env</title></head>
        <body style="font-family:Segoe UI,sans-serif;background:#0b1020;color:#e5ecf6;padding:40px;line-height:1.6;">
          <div style="max-width:680px;margin:0 auto;background:#121931;border:1px solid #263259;border-radius:14px;padding:28px;">
            <h2 style="margin-top:0;color:#38bdf8;">FYERS API v3 Local Setup (FREE)</h2>
            <ol>
              <li>In FYERS API Dashboard, click <strong>Create App</strong> (under <em>My Apps</em>).</li>
              <li>Set <strong>Redirect URL</strong> to exactly:<br>
                  <code style="background:#0b1020;padding:4px 8px;border-radius:6px;color:#22c55e;">{html.escape(fp.get_redirect_uri())}</code>
              </li>
              <li>Copy <code>c:\\Tradingview-2027\\.env.example</code> to <code>c:\\Tradingview-2027\\.env</code>.</li>
              <li>Paste your own <strong>App ID</strong> and <strong>Secret ID</strong> into <code>.env</code> locally (never share them in chat).</li>
              <li>Come back here and click <a href="/fyers/login" style="color:#22c55e;">Retry Login with Fyers</a>.</li>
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
        err = request.args.get("message") or request.args.get("error") or "No auth_code received from FYERS."
        return Response(
            f"<body style='font-family:Segoe UI,sans-serif;background:#0b1020;color:#fca5a5;padding:40px;'>"
            f"<h2>FYERS Login Failed</h2><p>{html.escape(err)}</p><p><a href='/' style='color:#38bdf8;'>← Back to Dashboard</a></p></body>",
            status=400,
        )
    try:
        fp.exchange_auth_code(auth_code)
        # Immediately refresh dashboard with exact FYERS candles
        if _refresh_lock.acquire(blocking=False):
            try:
                _run_scan()
            finally:
                _refresh_lock.release()
        return redirect("/")
    except Exception as exc:
        return Response(
            f"<body style='font-family:Segoe UI,sans-serif;background:#0b1020;color:#fca5a5;padding:40px;'>"
            f"<h2>FYERS Token Exchange Error</h2><p>{html.escape(str(exc))}</p>"
            f"<p><a href='/fyers/login' style='color:#22c55e;'>Retry Login</a> · <a href='/' style='color:#38bdf8;'>← Back to Dashboard</a></p></body>",
            status=500,
        )


def main() -> None:
    port = 8787
    url = f"http://127.0.0.1:{port}/"
    print(f"Starting NSE Live Market Structure Dashboard at {url}")
    print(f"FYERS status: {fp.status_info()}")
    print("Press Ctrl+C to stop.")
    if "--no-browser" not in __import__("sys").argv:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
