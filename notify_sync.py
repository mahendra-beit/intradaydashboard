#!/usr/bin/env python3
"""
Google Sheets sync + Telegram Bot notification helper for Fib 61.8%-78.6% setups.

Credentials are read strictly from local .env (or Streamlit st.secrets), never hardcoded:
  Google Sheets (Service Account):
    GOOGLE_SHEET_URL=... (or GOOGLE_SHEET_ID=...)
    GOOGLE_SHEET_CREDS_PATH=c:\\Tradingview-2027\\google_service_account.json
      (or GOOGLE_SHEET_CREDS_JSON='{"type":"service_account",...}')
  Telegram Bot:
    TELEGRAM_BOT_TOKEN=...
    TELEGRAM_CHAT_ID=...
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
ALERT_CACHE = BASE_DIR / "fib_alert_cache.json"


def _load_env() -> None:
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH, override=False)


def status_summary() -> dict[str, bool]:
    _load_env()
    gs_webhook = bool(os.getenv("GOOGLE_SHEET_WEBHOOK_URL", "").strip())
    gs_sa = bool(os.getenv("GOOGLE_SHEET_URL", "").strip() or os.getenv("GOOGLE_SHEET_ID", "").strip()) and (
        bool(os.getenv("GOOGLE_SHEET_CREDS_JSON", "").strip())
        or (
            bool(os.getenv("GOOGLE_SHEET_CREDS_PATH", "").strip())
            and Path(os.getenv("GOOGLE_SHEET_CREDS_PATH", "").strip()).exists()
        )
    )
    tg_ok = bool(os.getenv("TELEGRAM_BOT_TOKEN", "").strip()) and bool(os.getenv("TELEGRAM_CHAT_ID", "").strip())
    return {"google_sheets_ready": gs_webhook or gs_sa, "telegram_ready": tg_ok}


def _build_fib_rows(payload: dict[str, Any]) -> list[list[Any]]:
    headers = [
        "Updated IST", "Tier", "Side", "Symbol", "Sector", "TF", "Score /10",
        "Status", "Retrace %", "Fib 61.8", "Fib 78.6", "LTP", "Trigger",
        "Candlesticks", "SL", "TP1", "TP2", "R:R", "Reason",
    ]
    rows: list[list[Any]] = [headers]
    ts = payload.get("generated_at", datetime.now(IST).strftime("%d-%b-%Y %H:%M IST"))

    def append_bucket(tier: str, items: list[dict[str, Any]]) -> None:
        for r in items:
            rows.append([
                ts, tier, r["side"], r["symbol"], r["sector"], r["tf"], r["score"],
                r["status"], r["ret_pct"], r["fib_618"], r["fib_786"], r["price"],
                r["trigger_label"], ", ".join(r["patterns"]), r["sl"], r["tp1"], r["tp2"],
                f"1:{r['rr']:.2f}", r["reason"],
            ])

    append_bucket("High-Prob", payload.get("high_prob_up", []))
    append_bucket("High-Prob", payload.get("high_prob_down", []))
    append_bucket("Other Watchlist", payload.get("other_up", []))
    append_bucket("Other Watchlist", payload.get("other_down", []))
    return rows


def sync_fib_to_google_sheet(payload: dict[str, Any], worksheet_name: str = "Fib_61_78") -> dict[str, Any]:
    """Write High-Probability UP/DOWN + Other watchlists via Apps Script Webhook OR Service Account."""
    _load_env()
    rows = _build_fib_rows(payload)

    # Option 1 (Easiest, no Google Cloud JSON needed): Apps Script Web App webhook
    webhook = os.getenv("GOOGLE_SHEET_WEBHOOK_URL", "").strip()
    if webhook:
        resp = requests.post(
            webhook,
            json={"worksheet": worksheet_name, "rows": rows},
            timeout=20,
        )
        if not resp.ok:
            raise RuntimeError(f"Webhook error ({resp.status_code}): {resp.text[:200]}")
        return {"ok": True, "rows_written": len(rows) - 1, "worksheet": worksheet_name, "sheet_title": "Google Sheet (Webhook)"}

    # Option 2: Direct gspread Service Account
    sheet_url = os.getenv("GOOGLE_SHEET_URL", "").strip()
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    creds_json = os.getenv("GOOGLE_SHEET_CREDS_JSON", "").strip()
    creds_path = os.getenv("GOOGLE_SHEET_CREDS_PATH", "").strip()

    if not (sheet_url or sheet_id):
        raise RuntimeError(
            "Add either GOOGLE_SHEET_WEBHOOK_URL (easiest Apps Script option) OR GOOGLE_SHEET_URL + Service Account JSON in local .env / Streamlit Secrets."
        )

    if not creds_json and not (creds_path and Path(creds_path).exists()):
        raise RuntimeError(
            "Missing Google Service Account credentials. Set GOOGLE_SHEET_CREDS_PATH or GOOGLE_SHEET_CREDS_JSON in .env / Streamlit Secrets."
        )

    try:
        import gspread
        from google.oauth2.service_account import Credentials
    except ImportError as exc:
        raise RuntimeError(
            "Missing Python packages for Service Account sync. Install with: pip install gspread google-auth (or use GOOGLE_SHEET_WEBHOOK_URL instead)."
        ) from exc

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    if creds_json:
        info = json.loads(creds_json)
        if isinstance(info.get("private_key"), str):
            info["private_key"] = info["private_key"].replace("\\n", "\n")
        creds = Credentials.from_service_account_info(info, scopes=scopes)
    else:
        creds = Credentials.from_service_account_file(creds_path, scopes=scopes)

    gc = gspread.authorize(creds)
    sh = gc.open_by_url(sheet_url) if sheet_url else gc.open_by_key(sheet_id)
    try:
        ws = sh.worksheet(worksheet_name)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=worksheet_name, rows=120, cols=20)

    ws.clear()
    ws.update(range_name="A1", values=rows)
    return {"ok": True, "rows_written": len(rows) - 1, "worksheet": worksheet_name, "sheet_title": sh.title}


def format_telegram_message(payload: dict[str, Any], max_per_side: int = 8) -> str:
    lines = [
        f"📐 *FIB 61.8%–78.6% GOLDEN POCKET (1H/1D)*",
        f"_{payload.get('generated_at', '')}_ | Analyzed: {payload.get('analyzed', 0)} stocks",
        "",
    ]
    hp_up = payload.get("high_prob_up", [])[:max_per_side]
    hp_dn = payload.get("high_prob_down", [])[:max_per_side]

    lines.append("▲ *HIGH-PROB UP (Ready for BO):*")
    if hp_up:
        for i, r in enumerate(hp_up, 1):
            c_txt = ", ".join(r["patterns"][:2]) or "Coil"
            lines.append(
                f"{i}. *{r['symbol']}* [{r['tf']}] *{r['score']}/10* | ₹{r['price']:,.2f} | "
                f"Ret {r['ret_pct']:.1f}% ({c_txt})\n"
                f"   Trig: `{r['trigger_label']}` | SL ₹{r['sl']:,.1f} | TP2 ₹{r['tp2']:,.1f} (1:{r['rr']:.2f})"
            )
    else:
        lines.append("• None right now")

    lines.append("")
    lines.append("▼ *HIGH-PROB DOWN (Ready for BD):*")
    if hp_dn:
        for i, r in enumerate(hp_dn, 1):
            c_txt = ", ".join(r["patterns"][:2]) or "Reject"
            lines.append(
                f"{i}. *{r['symbol']}* [{r['tf']}] *{r['score']}/10* | ₹{r['price']:,.2f} | "
                f"Ret {r['ret_pct']:.1f}% ({c_txt})\n"
                f"   Trig: `{r['trigger_label']}` | SL ₹{r['sl']:,.1f} | TP2 ₹{r['tp2']:,.1f} (1:{r['rr']:.2f})"
            )
    else:
        lines.append("• None right now")

    lines.append("\n_Educational alert only — verify on TradingView before trading._")
    return "\n".join(lines)


def send_telegram_fib_alert(payload: dict[str, Any], force: bool = False) -> dict[str, Any]:
    """Send formatted Fib 61.8%-78.6% alert via Telegram Bot API with dedup cache."""
    _load_env()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID in local .env / Streamlit Secrets.")

    msg = format_telegram_message(payload)
    digest = hashlib.sha256(
        json.dumps(
            [(r["symbol"], r["tf"], r["side"], r["score"]) for r in payload.get("high_prob_up", []) + payload.get("high_prob_down", [])],
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    if not force and ALERT_CACHE.exists():
        try:
            cache = json.loads(ALERT_CACHE.read_text(encoding="utf-8"))
            if cache.get("digest") == digest and cache.get("date_ist") == datetime.now(IST).strftime("%Y-%m-%d"):
                return {"ok": True, "skipped": True, "reason": "Identical alert already sent today."}
        except Exception:
            pass

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": chat_id, "text": msg, "parse_mode": "Markdown", "disable_web_page_preview": True},
        timeout=15,
    )
    data = resp.json() if resp.content else {}
    if not resp.ok or not data.get("ok"):
        raise RuntimeError(f"Telegram API error ({resp.status_code}): {data.get('description', resp.text[:200])}")

    ALERT_CACHE.write_text(
        json.dumps({"date_ist": datetime.now(IST).strftime("%Y-%m-%d"), "digest": digest, "sent_at": datetime.now(IST).isoformat()}),
        encoding="utf-8",
    )
    return {"ok": True, "skipped": False, "message_id": data.get("result", {}).get("message_id")}


def send_telegram_commodity_alert(payload: dict[str, Any]) -> dict[str, Any]:
    """Send Indian MCX Commodity (INR ₹) summary alert via Telegram Bot API."""
    _load_env()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID in local .env / Streamlit Secrets.")

    lines = [
        "🛢 *MCX INDIA COMMODITY (1H / 1D — INR ₹)*",
        f"_{payload.get('generated_at', '')}_ | {payload.get('data_source', '')}",
        "",
    ]
    for r in payload.get("items", []):
        d = r.get("decimals", 0)
        arrow = "▲" if r["vwap_diff"] >= 0 else "▼"
        pats = ", ".join(r.get("patterns", [])[:2]) or "—"
        lines.append(
            f"*{r['name']}* (`{r['contract']}`) — *{r['bias']} {r['score']}/10*\n"
            f"  LTP ₹{r['price']:,.{d}f} ({r['unit']}) | 1D {r['d_bias']} | {arrow} VWAP ₹{r['vwap']:,.{d}f}\n"
            f"  MACD Div: `{r['div_label']}` | `{r['bo_status']}` | Fib: {r['fib_label']}\n"
            f"  Pats: {pats} | SL ₹{r['sl']:,.{d}f} | TP2 ₹{r['tp2']:,.{d}f}"
        )
    lines.append("\n_Educational MCX alert only — verify exact contract price before trading._")
    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": "\n".join(lines), "parse_mode": "Markdown", "disable_web_page_preview": True},
        timeout=15,
    )
    data = resp.json() if resp.content else {}
    if not resp.ok or not data.get("ok"):
        raise RuntimeError(f"Telegram API error ({resp.status_code}): {data.get('description', resp.text[:200])}")
    return {"ok": True, "message_id": data.get("result", {}).get("message_id")}
