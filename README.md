# NSE 5m / 15m Market Structure Intraday Dashboard

Intraday market-structure scanner and dashboard for **NIFTY**, **BANKNIFTY**, and **34 liquid NSE F&O stocks**.

## Features
- **Two Separate Tabs** (both Streamlit Cloud and local Flask dashboard):
  - **⚡ Intraday (5m / 15m):** `NIFTY`, `BANKNIFTY`, and 34 liquid F&O stocks
  - **📊 Positional Swing (1H / 1D):** 34 liquid NSE equity stocks (3–10 trading days, EMA20/50, RSI14, 20D RS vs NIFTY, min 1.2% SL buffer)
- **10-Point High-Probability Scoring** for both **Top 5 BUY** and **Top 5 SELL** setups:
  1. 15m Market Structure (`HH/HL` or `LH/LL` + body-close BOS)
  2. Relative Strength / Weakness vs. `NIFTY`
  3. Location (`≤50%` discount / `≥50%` premium, PDH/PDL, ORB) + Intraday VWAP
  4. 5m Liquidity Sweep + Displacement MSS
  5. Risk:Reward to nearest 15m swing target (`min` SL buffer enforced)
- **Streamlit Cloud Dashboard** (`streamlit_app.py`) — ready for free 1-click deployment
- **Local Live Server** (`nse_live_dashboard.py` + `start_live_dashboard.bat`) — Flask server with **FYERS API v3 (FREE Standard Plan)** live OAuth / optional TOTP auto-login & automatic `yfinance` fallback
- **TradingView Pine Script v6 Strategy** (`nse_market_structure_5m_15m.pine`) — non-repainting 15m bias + 5m Sweep/MSS/FVG bracket strategy for NSE IST sessions

## Deploy on Streamlit Community Cloud
1. Go to [share.streamlit.io](https://share.streamlit.io/) and sign in with GitHub.
2. Click **Create app**.
3. Select:
   - **Repository:** `mahendra-beit/intradaydashboard`
   - **Branch:** `main`
   - **Main file path:** `streamlit_app.py`
4. Click **Deploy** (uses free `yfinance` data out of the box — zero secrets required!).

## Optional: Local FYERS API v3 Live Feed (Free)
1. Copy `.env.example` to `.env` locally (never commit `.env` or tokens).
2. Fill in your `FYERS_APP_ID`, `FYERS_SECRET_KEY`, and Redirect URL `http://127.0.0.1:8787/fyers/callback`.
3. Double-click `start_live_dashboard.bat` and click **Login with Fyers (Free)**.

## Disclaimer
Educational and tracking tool only — not SEBI-registered investment advice. Always verify prices and structure on your live TradingView / broker chart before trading.
