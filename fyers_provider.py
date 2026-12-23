#!/usr/bin/env python3
"""
Local FYERS API v3 data & OAuth helper for the NSE 5m/15m Market Structure Dashboard.

Security:
  - Reads FYERS_APP_ID, FYERS_SECRET_KEY, FYERS_REDIRECT_URI strictly from local .env
  - Stores the daily access token strictly locally in fyers_token.json (gitignored)
  - Never logs or prints secret keys or access tokens
"""

from __future__ import annotations

import json
import secrets
import time
from datetime import datetime, timedelta, time as dtime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from dotenv import load_dotenv
import os

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
TOKEN_PATH = BASE_DIR / "fyers_token.json"
DEFAULT_REDIRECT = "http://127.0.0.1:8787/fyers/callback"


def _load_env() -> dict[str, str]:
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH, override=True)
    return {
        "app_id": os.getenv("FYERS_APP_ID", "").strip(),
        "secret_key": os.getenv("FYERS_SECRET_KEY", "").strip(),
        "redirect_uri": os.getenv("FYERS_REDIRECT_URI", DEFAULT_REDIRECT).strip() or DEFAULT_REDIRECT,
        "fy_id": os.getenv("FYERS_ID", "").strip(),
        "totp_secret": os.getenv("FYERS_TOTP_SECRET", "").strip(),
        "pin": os.getenv("FYERS_PIN", "").strip(),
    }


def is_configured() -> bool:
    cfg = _load_env()
    return (
        bool(cfg["app_id"])
        and bool(cfg["secret_key"])
        and "YOUR_APP_ID" not in cfg["app_id"]
        and "YOUR_SECRET_KEY" not in cfg["secret_key"]
    )


def get_redirect_uri() -> str:
    return _load_env()["redirect_uri"]


def is_totp_configured() -> bool:
    cfg = _load_env()
    return (
        is_configured()
        and bool(cfg["fy_id"])
        and bool(cfg["totp_secret"])
        and bool(cfg["pin"])
        and "YOUR_" not in cfg["fy_id"]
        and "YOUR_" not in cfg["totp_secret"]
        and "YOUR_" not in cfg["pin"]
    )


def _save_token(access_token: str) -> dict[str, Any]:
    now_ist = datetime.now(IST)
    TOKEN_PATH.write_text(
        json.dumps(
            {
                "date_ist": now_ist.strftime("%Y-%m-%d"),
                "saved_at_epoch": now_ist.timestamp(),
                "saved_at_ist": now_ist.strftime("%d-%b-%Y %H:%M:%S IST"),
                "access_token": access_token,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return {"ok": True, "date_ist": now_ist.strftime("%Y-%m-%d")}


def load_token() -> str | None:
    """Return active FYERS access token (accounts for ~06:30 AM IST daily reset)."""
    if not TOKEN_PATH.exists():
        return None
    try:
        data = json.loads(TOKEN_PATH.read_text(encoding="utf-8"))
        token = data.get("access_token")
        if not token:
            return None
        now_ist = datetime.now(IST)
        today_str = now_ist.strftime("%Y-%m-%d")
        if data.get("date_ist") != today_str:
            return None
        # FYERS tokens reset daily around 06:30 AM IST
        reset_dt = now_ist.replace(hour=6, minute=30, second=0, microsecond=0)
        saved_ep = data.get("saved_at_epoch")
        if saved_ep is not None and now_ist >= reset_dt and float(saved_ep) < reset_dt.timestamp():
            return None
        return str(token)
    except Exception:
        return None
    return None


def auto_login_totp() -> dict[str, Any]:
    """Optional hands-free daily login using local FYERS_ID, FYERS_TOTP_SECRET, FYERS_PIN."""
    import hashlib
    from urllib.parse import parse_qs, urlparse
    import pyotp
    import requests
    from fyers_apiv3 import fyersModel

    cfg = _load_env()
    if not is_totp_configured():
        raise RuntimeError(
            "TOTP auto-login not configured. Add FYERS_ID, FYERS_TOTP_SECRET, and FYERS_PIN to local .env."
        )

    base_v = "https://api-t2.fyers.in/vagator/v2"
    base_v3 = "https://api-t1.fyers.in/api/v3"

    r1 = requests.post(f"{base_v}/send_login_otp_v3", json={"fy_id": cfg["fy_id"], "app_id": "2"}, timeout=15).json()
    if r1.get("s") != "ok":
        raise RuntimeError(f"FYERS send_login_otp failed: {r1.get('message', r1)}")

    otp_code = pyotp.TOTP(cfg["totp_secret"]).now()
    r2 = requests.post(f"{base_v}/verify_otp", json={"request_key": r1["request_key"], "otp": otp_code}, timeout=15).json()
    if r2.get("s") != "ok":
        raise RuntimeError(f"FYERS verify_otp failed: {r2.get('message', r2)}")

    r3 = requests.post(
        f"{base_v}/verify_pin_v2",
        json={"request_key": r2["request_key"], "identity_type": "pin", "identifier": cfg["pin"]},
        timeout=15,
    ).json()
    if r3.get("s") != "ok":
        raise RuntimeError(f"FYERS verify_pin failed: {r3.get('message', r3)}")
    temp_token = r3["data"]["access_token"]

    session = fyersModel.SessionModel(
        client_id=cfg["app_id"],
        secret_key=cfg["secret_key"],
        redirect_uri=cfg["redirect_uri"],
        response_type="code",
        grant_type="authorization_code",
    )
    auth_url = session.generate_authcode()
    r4 = requests.get(auth_url, headers={"Authorization": f"Bearer {temp_token}"}, allow_redirects=True, timeout=15)
    qs = parse_qs(urlparse(r4.url).query)
    if "auth_code" not in qs:
        raise RuntimeError("FYERS TOTP flow did not return auth_code (check redirect_uri & app status).")
    auth_code = qs["auth_code"][0]

    app_hash = hashlib.sha256(f"{cfg['app_id']}:{cfg['secret_key']}".encode("utf-8")).hexdigest()
    r5 = requests.post(
        f"{base_v3}/token",
        json={"grant_type": "authorization_code", "appIdHash": app_hash, "code": auth_code},
        timeout=15,
    ).json()
    token = r5.get("access_token")
    if not token:
        raise RuntimeError(f"FYERS token exchange failed: {r5.get('message', r5)}")

    return _save_token(token)


def is_token_valid() -> bool:
    return is_configured() and load_token() is not None


def status_info() -> dict[str, Any]:
    return {
        "configured": is_configured(),
        "token_valid": is_token_valid(),
        "redirect_uri": get_redirect_uri(),
        "env_exists": ENV_PATH.exists(),
    }


def get_auth_url() -> tuple[str, str]:
    """Generate the official FYERS browser OAuth login URL and CSRF state."""
    from fyers_apiv3 import fyersModel

    cfg = _load_env()
    if not is_configured():
        raise RuntimeError(
            "FYERS credentials not configured. Copy .env.example to .env and fill FYERS_APP_ID and FYERS_SECRET_KEY."
        )
    state = secrets.token_urlsafe(16)
    session = fyersModel.SessionModel(
        client_id=cfg["app_id"],
        secret_key=cfg["secret_key"],
        redirect_uri=cfg["redirect_uri"],
        response_type="code",
        state=state,
    )
    return session.generate_authcode(), state


def exchange_auth_code(auth_code: str) -> dict[str, Any]:
    """Exchange OAuth auth_code for a daily access token and save locally."""
    from fyers_apiv3 import fyersModel

    cfg = _load_env()
    if not is_configured():
        raise RuntimeError("FYERS .env is not configured.")

    session = fyersModel.SessionModel(
        client_id=cfg["app_id"],
        secret_key=cfg["secret_key"],
        redirect_uri=cfg["redirect_uri"],
        response_type="code",
        grant_type="authorization_code",
    )
    session.set_token(auth_code)
    resp = session.generate_token()

    token = resp.get("access_token") if isinstance(resp, dict) else None
    if not token:
        msg = resp.get("message", "Unknown auth error") if isinstance(resp, dict) else str(resp)
        raise RuntimeError(f"FYERS token exchange failed: {msg}")

    return _save_token(token)


def to_fyers_symbol(meta: dict[str, str]) -> str:
    """Map universe entry to official FYERS v3 symbol format."""
    sym = meta["symbol"]
    if sym == "NIFTY":
        return "NSE:NIFTY50-INDEX"
    if sym == "BANKNIFTY":
        return "NSE:NIFTYBANK-INDEX"
    return f"NSE:{sym}-EQ"


def _candles_to_df(candles: list[list[float]]) -> pd.DataFrame:
    if not candles:
        return pd.DataFrame()
    df = pd.DataFrame(candles, columns=["Ts", "Open", "High", "Low", "Close", "Volume"])
    dt = pd.to_datetime(df["Ts"], unit="s", utc=True).dt.tz_convert(IST)
    df.index = dt
    df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float).sort_index()
    # Filter regular NSE session 09:15 - 15:30 IST
    times = df.index.time
    mask = [(t >= dtime(9, 15)) and (t <= dtime(15, 30)) for t in times]
    return df.loc[mask]


def _resample_15m(df5: pd.DataFrame) -> pd.DataFrame:
    """Resample NSE 5m candles into exact session-aligned 15m candles (09:15, 09:30, ...)."""
    if df5.empty:
        return pd.DataFrame()
    chunks: list[pd.DataFrame] = []
    for _, grp in df5.groupby(df5.index.date):
        r = (
            grp.resample("15min", origin="start", label="left", closed="left")
            .agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
            .dropna(subset=["Open", "High", "Low", "Close"])
        )
        chunks.append(r)
    return pd.concat(chunks).sort_index() if chunks else pd.DataFrame()


def fetch_fyers_data(
    universe: list[dict[str, str]],
    lookback_days: int = 10,
) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], list[str]]:
    """
    Fetch exact 5m NSE candles from FYERS API v3 and resample locally to 15m.
    Uses 1 API request per symbol (36 requests total), throttled under 5 req/sec.
    """
    from fyers_apiv3 import fyersModel

    cfg = _load_env()
    token = load_token()
    if not token:
        raise RuntimeError("FYERS daily token missing or expired. Click 'Login with Fyers' first.")

    fyers = fyersModel.FyersModel(
        client_id=cfg["app_id"],
        token=token,
        is_async=False,
        log_path="",
    )

    now = datetime.now(IST)
    range_to = now.strftime("%Y-%m-%d")
    range_from = (now - timedelta(days=lookback_days)).strftime("%Y-%m-%d")

    d5_map: dict[str, pd.DataFrame] = {}
    d15_map: dict[str, pd.DataFrame] = {}
    skipped: list[str] = []

    for u in universe:
        sym = u["symbol"]
        fsym = to_fyers_symbol(u)
        try:
            resp = fyers.history(
                data={
                    "symbol": fsym,
                    "resolution": "5",
                    "date_format": "1",
                    "range_from": range_from,
                    "range_to": range_to,
                    "cont_flag": "1",
                }
            )
            if isinstance(resp, dict) and resp.get("s") == "ok" and resp.get("candles"):
                df5 = _candles_to_df(resp["candles"])
                df15 = _resample_15m(df5)
                if not df5.empty and not df15.empty:
                    d5_map[sym] = df5
                    d15_map[sym] = df15
                else:
                    skipped.append(sym)
            else:
                skipped.append(sym)
        except Exception:
            skipped.append(sym)
        # Keep comfortably below FYERS free plan 5 req/s rate limit
        time.sleep(0.24)

    return d5_map, d15_map, skipped
