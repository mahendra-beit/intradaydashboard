#!/usr/bin/env python3
"""
Auto Paper Trading Engine & General Report Generator (SIMULATED — Zero Real Orders).

Books tracked in SQLite (paper_trades.db):
  1. BTST/STBT   — End-of-day high-prob reversal / momentum setups (Fib 61-78 1D, Patterns 1D, strong Intraday)
  2. INTRADAY    — >= 7/10 setups from Tab 1 (5m / 15m), auto square-off rule 15:10 IST
  3. POSITIONAL  — >= 7/10 setups from Tab 2 (1H/1D), Tab 3 (Monthly), Tab 5 (W/M BO-BD), Tab 6 (1D Fib)

Features:
  - Fixed simulated risk per trade (default ₹5,000) for realistic qty sizing
  - Automatic duplicate prevention per (category, symbol, side) for OPEN trades
  - Automatic SL / TP1 (50% partial + move SL to BE) / TP2 hit tracking using live yfinance LTP
  - Full comments (reason, pattern, timeframe), Entry Time, Exit Time, Realized & Unrealized MTM P&L
  - General Report (overall + per-category breakdown) exported to CSV and standalone HTML
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import math
import sqlite3
import warnings
from datetime import datetime, time as dtime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

warnings.simplefilter("ignore")

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "paper_trades.db"
CSV_REPORT = BASE_DIR / "paper_trade_report.csv"
HTML_REPORT = BASE_DIR / "paper_trade_general_report.html"

DEFAULT_RISK_INR = 5000.0


def _conn(db_path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path or DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS paper_trades (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            category        TEXT NOT NULL,          -- BTST/STBT | INTRADAY | POSITIONAL
            source_tab      TEXT NOT NULL,
            symbol          TEXT NOT NULL,
            yf_ticker       TEXT NOT NULL,
            side            TEXT NOT NULL,          -- BUY | SELL
            qty             INTEGER NOT NULL,
            rem_qty         INTEGER NOT NULL,
            entry_price     REAL NOT NULL,
            entry_time_ist  TEXT NOT NULL,
            orig_sl         REAL NOT NULL,
            current_sl      REAL NOT NULL,
            tp1             REAL NOT NULL,
            tp2             REAL NOT NULL,
            rr              REAL NOT NULL,
            score           INTEGER NOT NULL,
            tp1_hit         INTEGER NOT NULL DEFAULT 0,
            last_ltp        REAL NOT NULL,
            status          TEXT NOT NULL DEFAULT 'OPEN',   -- OPEN | TP1_HIT | TP2_HIT | SL_HIT | CLOSED | SQOFF
            exit_price      REAL,
            exit_time_ist   TEXT,
            realized_pnl    REAL NOT NULL DEFAULT 0.0,
            unrealized_pnl  REAL NOT NULL DEFAULT 0.0,
            comment         TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.commit()
    return conn


def _yf_ticker(symbol: str) -> str:
    s = symbol.strip().upper()
    if s == "NIFTY":
        return "^NSEI"
    if s == "BANKNIFTY":
        return "^NSEBANK"
    if s == "GOLD":
        return "GC=F"
    if s == "SILVER":
        return "SI=F"
    if s in ("CRUDE", "CRUDEOIL"):
        return "CL=F"
    if s in ("NG", "NATURALGAS"):
        return "NG=F"
    return f"{s}.NS"


def _calc_qty(entry: float, sl: float, risk_inr: float = DEFAULT_RISK_INR) -> int:
    risk_pts = abs(entry - sl)
    if risk_pts <= 0.01:
        return 1
    return max(1, int(math.floor(risk_inr / risk_pts)))


def _has_open_trade(conn: sqlite3.Connection, category: str, symbol: str, side: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM paper_trades WHERE category=? AND symbol=? AND side=? AND status IN ('OPEN','TP1_HIT') LIMIT 1",
        (category, symbol, side),
    ).fetchone()
    return row is not None


def add_paper_trade(
    category: str,
    source_tab: str,
    symbol: str,
    side: str,
    entry: float,
    sl: float,
    tp1: float,
    tp2: float,
    rr: float,
    score: int,
    comment: str,
    risk_inr: float = DEFAULT_RISK_INR,
    entry_time: str | None = None,
    db_path: Path | None = None,
) -> int | None:
    """Insert a simulated trade unless an identical open trade already exists."""
    conn = _conn(db_path)
    try:
        side_u = side.upper()
        cat_u = category.upper()
        sym_u = symbol.upper()
        if entry <= 0 or sl <= 0 or side_u not in ("BUY", "SELL"):
            return None
        if side_u == "BUY" and sl >= entry:
            return None
        if side_u == "SELL" and sl <= entry:
            return None
        if _has_open_trade(conn, cat_u, sym_u, side_u):
            return None

        qty = _calc_qty(entry, sl, risk_inr)
        ts = entry_time or datetime.now(IST).strftime("%d-%b-%Y %H:%M IST")
        cur = conn.execute(
            """
            INSERT INTO paper_trades (
                category, source_tab, symbol, yf_ticker, side, qty, rem_qty,
                entry_price, entry_time_ist, orig_sl, current_sl, tp1, tp2, rr, score,
                tp1_hit, last_ltp, status, realized_pnl, unrealized_pnl, comment
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 'OPEN', 0.0, 0.0, ?)
            """,
            (
                cat_u, source_tab, sym_u, _yf_ticker(sym_u), side_u, qty, qty,
                round(entry, 2), ts, round(sl, 2), round(sl, 2), round(tp1, 2), round(tp2, 2),
                round(rr, 2), int(score), round(entry, 2), comment[:500],
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def _load_json(name: str) -> dict[str, Any]:
    p = BASE_DIR / name
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def auto_log_fib_paper_trades(
    fib_payload: dict[str, Any] | None = None,
    timeframes: tuple[str, ...] = ("1D", "1H", "15m"),
    risk_inr: float = DEFAULT_RISK_INR,
    min_score_swing: int = 6,
    min_score_15m: int = 5,
    db_path: Path | None = None,
) -> dict[str, int]:
    """Auto-log Fibonacci 61.8%-78.6% paper trades separately into FIB_1D, FIB_1H, and FIB_15M books."""
    payload = fib_payload if fib_payload is not None else _load_json("fib_data.json")
    counts = {"FIB_1D": 0, "FIB_1H": 0, "FIB_15M": 0}
    now_ts = datetime.now(IST).strftime("%d-%b-%Y %H:%M IST")

    # 1D & 1H setups from high_prob_up / high_prob_down (plus other watchlist if high enough score)
    if "1D" in timeframes or "1H" in timeframes:
        for side_key, side_lbl in (("high_prob_up", "BUY"), ("high_prob_down", "SELL")):
            for r in payload.get(side_key, []):
                tf = str(r.get("tf", "")).upper()
                if tf not in ("1D", "1H"):
                    continue
                if tf not in [t.upper() for t in timeframes]:
                    continue
                if int(r.get("score", 0)) < min_score_swing:
                    continue
                cat = f"FIB_{tf}"
                src_tab = f"Tab 6: Fib {tf}"
                comment = f"{tf} FIB 61.8-78.6 | {r.get('reason', '')}"
                tid = add_paper_trade(
                    cat, src_tab, r["symbol"], side_lbl,
                    r["entry"], r["sl"], r["tp1"], r["tp2"], r["rr"], r["score"],
                    comment, risk_inr=risk_inr, entry_time=now_ts, db_path=db_path,
                )
                if tid:
                    counts[cat] += 1

    # 15m intraday Fib setups
    if any(t.lower() == "15m" for t in timeframes):
        f15 = payload.get("fib_15m") or (payload if str(payload.get("tf", "")).lower() == "15m" else {})
        for side_key, side_lbl in (("high_prob_up", "BUY"), ("high_prob_down", "SELL")):
            for r in f15.get(side_key, []):
                if int(r.get("score", 0)) < min_score_15m:
                    continue
                comment = f"15m FIB 61.8-78.6 (Intraday SqOff 15:10) | {r.get('reason', '')}"
                tid = add_paper_trade(
                    "FIB_15M", "Tab 10: Fib 15m", r["symbol"], side_lbl,
                    r["entry"], r["sl"], r["tp1"], r["tp2"], r["rr"], r["score"],
                    comment, risk_inr=risk_inr, entry_time=now_ts, db_path=db_path,
                )
                if tid:
                    counts["FIB_15M"] += 1

    return counts


def auto_log_all_suggestions(risk_inr: float = DEFAULT_RISK_INR, db_path: Path | None = None) -> dict[str, int]:
    """Read latest scanner JSON files and auto-log qualifying BTST/STBT, Intraday, Positional & Fib (1D/1H/15m) trades."""
    added = {"BTST/STBT": 0, "INTRADAY": 0, "POSITIONAL": 0, "FIB_1D": 0, "FIB_1H": 0, "FIB_15M": 0}
    now_ts = datetime.now(IST).strftime("%d-%b-%Y %H:%M IST")

    # 1) INTRADAY (from Tab 1 dashboard_data.json — Score >= 7)
    intra = _load_json("dashboard_data.json")
    for side_key, side_lbl in (("top_5_buy", "BUY"), ("top_5_sell", "SELL")):
        for r in intra.get(side_key, []):
            s = r["buy" if side_lbl == "BUY" else "sell"]
            if s["score"] >= 7:
                tags = ", ".join(s.get("tags", []))
                comment = f"Intraday 5m/15m | {r['htf_bias']} | {tags or 'Structure'} | Score {s['score']}/10"
                tid = add_paper_trade(
                    "INTRADAY", "Tab 1: Intraday", r["symbol"], side_lbl,
                    s["entry"], s["sl"], s["tp1"], s["tp2"], s["rr"], s["score"],
                    comment, risk_inr=risk_inr, entry_time=now_ts, db_path=db_path,
                )
                if tid:
                    added["INTRADAY"] += 1

    # 2) POSITIONAL (from Tab 2 positional_data.json Score >= 7 & Tab 5 htf_bo_data.json Score >= 8)
    pos = _load_json("positional_data.json")
    for side_key, side_lbl in (("top_5_buy", "BUY"), ("top_5_sell", "SELL")):
        for r in pos.get(side_key, []):
            s = r["buy" if side_lbl == "BUY" else "sell"]
            if s["score"] >= 7:
                tags = ", ".join(s.get("tags", []))
                comment = f"Positional 1H/1D (3-10D) | {tags} | RS20 {r['rs20_vs_nifty']:+.1f}% | RSI {r['rsi14']:.1f}"
                tid = add_paper_trade(
                    "POSITIONAL", "Tab 2: Swing 1H/1D", r["symbol"], side_lbl,
                    s["entry"], s["sl"], s["tp1"], s["tp2"], s["rr"], s["score"],
                    comment, risk_inr=risk_inr, entry_time=now_ts, db_path=db_path,
                )
                if tid:
                    added["POSITIONAL"] += 1

    wm = _load_json("htf_bo_data.json")
    for side_key, side_lbl in (("high_prob_up", "BUY"), ("high_prob_down", "SELL")):
        for r in wm.get(side_key, [])[:5]:
            s = r["up" if side_lbl == "BUY" else "down"]
            if s["score"] >= 8:
                comment = f"W/M BO-BD | {s['reason']}"
                tid = add_paper_trade(
                    "POSITIONAL", "Tab 5: W/M BO-BD", r["symbol"], side_lbl,
                    s["entry"], s["sl"], s["tp1"], s["tp2"], s["rr"], s["score"],
                    comment, risk_inr=risk_inr, entry_time=now_ts, db_path=db_path,
                )
                if tid:
                    added["POSITIONAL"] += 1

    # 3) BTST / STBT (high-conviction 1D Fib 61-78 Score >= 6 & 1D Patterns Score >= 9)
    fib = _load_json("fib_data.json")
    for side_key, side_lbl, tag in (("high_prob_up", "BUY", "BTST"), ("high_prob_down", "SELL", "STBT")):
        for r in fib.get(side_key, []):
            if r["tf"] == "1D" and r["score"] >= 6:
                comment = f"{tag} (Exit next day 09:30-10:30 or SL/TP) | {r['reason']}"
                tid = add_paper_trade(
                    "BTST/STBT", "Tab 6: Fib 61-78 1D", r["symbol"], side_lbl,
                    r["entry"], r["sl"], r["tp1"], r["tp2"], r["rr"], r["score"],
                    comment, risk_inr=risk_inr, entry_time=now_ts, db_path=db_path,
                )
                if tid:
                    added["BTST/STBT"] += 1

    pat = _load_json("pattern_data.json")
    for side_key, side_lbl, tag in (("high_prob_up", "BUY", "BTST"), ("high_prob_down", "SELL", "STBT")):
        for r in pat.get(side_key, [])[:4]:
            s = r["up" if side_lbl == "BUY" else "down"]
            if s["score"] >= 9:
                comment = f"{tag} (Exit next day 09:30-10:30 or SL/TP) | {s['reason']}"
                tid = add_paper_trade(
                    "BTST/STBT", "Tab 4: Patterns 1D/1H", r["symbol"], side_lbl,
                    s["entry"], s["sl"], s["tp1"], s["tp2"], s["rr"], s["score"],
                    comment, risk_inr=risk_inr, entry_time=now_ts, db_path=db_path,
                )
                if tid:
                    added["BTST/STBT"] += 1

    fib_added = auto_log_fib_paper_trades(fib_payload=fib, risk_inr=risk_inr, db_path=db_path)
    for k, v in fib_added.items():
        added[k] = added.get(k, 0) + v

    return added


def fetch_latest_ltps(tickers: list[str]) -> dict[str, float]:
    """Fetch latest prices cleanly in one yfinance batch call."""
    if not tickers:
        return {}
    import yfinance as yf

    uniq = sorted(set(tickers))
    raw = yf.download(uniq, period="5d", interval="15m", group_by="ticker", auto_adjust=False, progress=False, threads=True)
    out: dict[str, float] = {}
    for t in uniq:
        try:
            if isinstance(raw.columns, pd.MultiIndex):
                if t in raw.columns.get_level_values(0):
                    s = raw[t]["Close"].dropna()
                elif t in raw.columns.get_level_values(1):
                    s = raw.xs(t, axis=1, level=1)["Close"].dropna()
                else:
                    continue
            else:
                s = raw["Close"].dropna()
            if not s.empty:
                out[t] = round(float(s.iloc[-1]), 2)
        except Exception:
            continue
    return out


def apply_price_update(
    ltp_map: dict[str, float],
    now_ist: datetime | None = None,
    auto_sqoff_intraday: bool = True,
    db_path: Path | None = None,
) -> dict[str, int]:
    """Evaluate all OPEN/TP1_HIT trades against latest prices and auto-book SL/TP1/TP2/SqOff."""
    conn = _conn(db_path)
    now = now_ist or datetime.now(IST)
    ts = now.strftime("%d-%b-%Y %H:%M IST")
    stats = {"checked": 0, "tp1_hits": 0, "tp2_hits": 0, "sl_hits": 0, "sqoff": 0}
    try:
        rows = conn.execute(
            "SELECT * FROM paper_trades WHERE status IN ('OPEN','TP1_HIT')"
        ).fetchall()
        for row in rows:
            t = row["yf_ticker"]
            if t not in ltp_map:
                continue
            ltp = float(ltp_map[t])
            stats["checked"] += 1
            side = row["side"]
            entry = float(row["entry_price"])
            cur_sl = float(row["current_sl"])
            tp1 = float(row["tp1"])
            tp2 = float(row["tp2"])
            rem = int(row["rem_qty"])
            tp1_hit = int(row["tp1_hit"])
            realized = float(row["realized_pnl"])
            comment = row["comment"]
            status = row["status"]
            exit_px = None
            exit_ts = None

            dir_mult = 1.0 if side == "BUY" else -1.0

            # Check SL hit
            sl_hit = (ltp <= cur_sl) if side == "BUY" else (ltp >= cur_sl)
            tp2_hit = (ltp >= tp2) if side == "BUY" else (ltp <= tp2)
            tp1_now = (not tp1_hit) and ((ltp >= tp1) if side == "BUY" else (ltp <= tp1))

            if sl_hit:
                realized += (cur_sl - entry) * dir_mult * rem
                rem = 0
                status = "SL_HIT" if not tp1_hit else "CLOSED"
                exit_px = cur_sl
                exit_ts = ts
                tag = f" [BE Stop @ {cur_sl:.2f} {ts}]" if tp1_hit else f" [SL HIT @ {cur_sl:.2f} {ts}]"
                comment = (comment + tag)[:500]
                stats["sl_hits"] += 1
            elif tp2_hit:
                realized += (tp2 - entry) * dir_mult * rem
                rem = 0
                status = "TP2_HIT"
                exit_px = tp2
                exit_ts = ts
                comment = (comment + f" [TP2 HIT @ {tp2:.2f} {ts}]")[:500]
                stats["tp2_hits"] += 1
            else:
                if tp1_now:
                    book_qty = max(1, rem // 2) if rem >= 2 else rem
                    realized += (tp1 - entry) * dir_mult * book_qty
                    rem -= book_qty
                    tp1_hit = 1
                    cur_sl = entry  # Move SL to breakeven
                    if rem == 0:
                        status = "TP2_HIT"
                        exit_px = tp1
                        exit_ts = ts
                    else:
                        status = "TP1_HIT"
                    comment = (comment + f" [TP1 Booked @ {tp1:.2f}, SL→BE {entry:.2f}]")[:500]
                    stats["tp1_hits"] += 1

                # Mandatory intraday square-off after 15:10 IST (INTRADAY & FIB_15M)
                if auto_sqoff_intraday and row["category"] in ("INTRADAY", "FIB_15M") and rem > 0 and now.time() >= dtime(15, 10):
                    realized += (ltp - entry) * dir_mult * rem
                    rem = 0
                    status = "SQOFF"
                    exit_px = ltp
                    exit_ts = ts
                    comment = (comment + f" [Intraday SqOff @ {ltp:.2f} {ts}]")[:500]
                    stats["sqoff"] += 1

            unreal = (ltp - entry) * dir_mult * rem if rem > 0 else 0.0
            conn.execute(
                """
                UPDATE paper_trades
                SET rem_qty=?, current_sl=?, tp1_hit=?, last_ltp=?, status=?,
                    exit_price=?, exit_time_ist=?, realized_pnl=?, unrealized_pnl=?, comment=?
                WHERE id=?
                """,
                (rem, round(cur_sl, 2), tp1_hit, round(ltp, 2), status,
                 exit_px, exit_ts, round(realized, 2), round(unreal, 2), comment, row["id"]),
            )
        conn.commit()
        return stats
    finally:
        conn.close()


def update_live_prices(db_path: Path | None = None) -> dict[str, int]:
    conn = _conn(db_path)
    try:
        rows = conn.execute("SELECT DISTINCT symbol, yf_ticker FROM paper_trades WHERE status IN ('OPEN','TP1_HIT')").fetchall()
        mcx_syms = {"GOLD", "SILVER", "CRUDE", "CRUDEOIL", "NG", "NATURALGAS"}
        eq_tickers = [r["yf_ticker"] for r in rows if r["symbol"] not in mcx_syms]
        has_mcx = any(r["symbol"] in mcx_syms for r in rows)
    finally:
        conn.close()
    ltp_map = fetch_latest_ltps(eq_tickers) if eq_tickers else {}
    if has_mcx:
        try:
            import commodity_scanner as cs
            cp = cs.run_commodity_scan(force_source="auto", save_json=False)
            for item in cp.get("items", []):
                sym = item["symbol"]
                ltp_map[_yf_ticker(sym)] = float(item["price"])
        except Exception:
            pass
    return apply_price_update(ltp_map, db_path=db_path)


def close_trade_manual(trade_id: int, exit_price: float | None = None, note: str = "", db_path: Path | None = None) -> bool:
    conn = _conn(db_path)
    try:
        row = conn.execute("SELECT * FROM paper_trades WHERE id=?", (trade_id,)).fetchone()
        if not row or row["status"] not in ("OPEN", "TP1_HIT"):
            return False
        px = float(exit_price) if (exit_price and exit_price > 0) else float(row["last_ltp"])
        dir_mult = 1.0 if row["side"] == "BUY" else -1.0
        realized = float(row["realized_pnl"]) + (px - float(row["entry_price"])) * dir_mult * int(row["rem_qty"])
        ts = datetime.now(IST).strftime("%d-%b-%Y %H:%M IST")
        cmt = row["comment"] + f" [Manual Close @ {px:.2f} {ts}" + (f": {note}" if note else "") + "]"
        conn.execute(
            """
            UPDATE paper_trades SET rem_qty=0, last_ltp=?, status='CLOSED',
                exit_price=?, exit_time_ist=?, realized_pnl=?, unrealized_pnl=0.0, comment=?
            WHERE id=?
            """,
            (round(px, 2), round(px, 2), ts, round(realized, 2), cmt[:500], trade_id),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def list_trades(category: str | None = None, status: str | None = None, db_path: Path | None = None) -> list[dict[str, Any]]:
    conn = _conn(db_path)
    try:
        q = "SELECT * FROM paper_trades WHERE 1=1"
        args: list[Any] = []
        if category and category != "ALL":
            q += " AND category=?"
            args.append(category)
        if status and status != "ALL":
            q += " AND status=?"
            args.append(status)
        q += " ORDER BY id DESC"
        return [dict(r) for r in conn.execute(q, args).fetchall()]
    finally:
        conn.close()


def generate_general_report(db_path: Path | None = None, export_files: bool = True) -> dict[str, Any]:
    trades = list_trades(db_path=db_path)

    def summarize(subset: list[dict[str, Any]]) -> dict[str, Any]:
        open_t = [t for t in subset if t["status"] in ("OPEN", "TP1_HIT")]
        closed_t = [t for t in subset if t["status"] not in ("OPEN", "TP1_HIT")]
        wins = [t for t in closed_t if t["realized_pnl"] > 0]
        losses = [t for t in closed_t if t["realized_pnl"] < 0]
        gross_win = sum(t["realized_pnl"] for t in wins)
        gross_loss = abs(sum(t["realized_pnl"] for t in losses))
        realized = round(sum(t["realized_pnl"] for t in subset), 2)
        unreal = round(sum(t["unrealized_pnl"] for t in open_t), 2)
        win_rate = round((len(wins) / len(closed_t) * 100.0), 1) if closed_t else 0.0
        pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)
        best = max(subset, key=lambda x: x["realized_pnl"] + x["unrealized_pnl"]) if subset else None
        worst = min(subset, key=lambda x: x["realized_pnl"] + x["unrealized_pnl"]) if subset else None
        return {
            "total": len(subset),
            "open": len(open_t),
            "closed": len(closed_t),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": win_rate,
            "realized_pnl": realized,
            "unrealized_pnl": unreal,
            "net_pnl": round(realized + unreal, 2),
            "profit_factor": pf,
            "best_trade": f"{best['symbol']} (₹{best['realized_pnl']+best['unrealized_pnl']:+,.0f})" if best else "—",
            "worst_trade": f"{worst['symbol']} (₹{worst['realized_pnl']+worst['unrealized_pnl']:+,.0f})" if worst else "—",
        }

    overall = summarize(trades)
    by_cat = {
        cat: summarize([t for t in trades if t["category"] == cat])
        for cat in ("BTST/STBT", "INTRADAY", "POSITIONAL", "FIB_1D", "FIB_1H", "FIB_15M")
    }

    report = {
        "generated_at": datetime.now(IST).strftime("%d-%b-%Y %H:%M IST"),
        "overall": overall,
        "by_category": by_cat,
        "trades": trades,
    }

    if export_files:
        # Export CSV
        cols = [
            "id", "category", "source_tab", "symbol", "side", "qty", "rem_qty",
            "entry_price", "entry_time_ist", "orig_sl", "current_sl", "tp1", "tp2",
            "rr", "score", "last_ltp", "status", "exit_price", "exit_time_ist",
            "realized_pnl", "unrealized_pnl", "comment",
        ]
        with open(CSV_REPORT, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for t in trades:
                w.writerow({k: t.get(k, "") for k in cols})

        # Export clean standalone HTML General Report
        cat_rows = "".join(
            f"<tr><td><b>{c}</b></td><td>{s['total']}</td><td>{s['open']}</td><td>{s['closed']}</td>"
            f"<td>{s['wins']}/{s['losses']}</td><td>{s['win_rate']:.1f}%</td>"
            f"<td style='color:{'#22c55e' if s['realized_pnl']>=0 else '#ef4444'}'>₹{s['realized_pnl']:+,.0f}</td>"
            f"<td style='color:{'#22c55e' if s['unrealized_pnl']>=0 else '#ef4444'}'>₹{s['unrealized_pnl']:+,.0f}</td>"
            f"<td><b>₹{s['net_pnl']:+,.0f}</b></td><td>{s['profit_factor']:.2f}</td></tr>"
            for c, s in by_cat.items()
        )
        t_rows = "".join(
            f"<tr><td>#{t['id']}</td><td>{t['category']}</td><td><b>{html.escape(t['symbol'])}</b></td>"
            f"<td>{t['side']}</td><td>{t['qty']}</td><td>₹{t['entry_price']:,.2f}</td>"
            f"<td>₹{t['current_sl']:,.2f}</td><td>₹{t['tp1']:,.2f} / ₹{t['tp2']:,.2f}</td>"
            f"<td>{t['status']}</td><td>₹{t['realized_pnl']+t['unrealized_pnl']:+,.0f}</td>"
            f"<td>{html.escape(t['entry_time_ist'])}</td><td style='font-size:11px'>{html.escape(t['comment'])}</td></tr>"
            for t in trades
        )
        doc_html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Paper Trade General Report</title>
        <style>body{{font-family:Segoe UI,sans-serif;background:#0b1020;color:#e5ecf6;padding:24px;}}
        table{{width:100%;border-collapse:collapse;margin:14px 0;font-size:13px;}}
        th,td{{border:1px solid #263259;padding:7px 9px;text-align:left;}} th{{background:#121931;color:#7dd3fc;}}</style></head>
        <body><h1>Paper Trade General Report (Simulated)</h1>
        <p style="color:#94a3b8;">Generated {report['generated_at']} · Total: {overall['total']} · Open: {overall['open']} · Closed: {overall['closed']} · Win Rate: {overall['win_rate']:.1f}% · Net P&amp;L: ₹{overall['net_pnl']:+,.0f}</p>
        <h2>Summary by Strategy Book</h2>
        <table><tr><th>Book</th><th>Total</th><th>Open</th><th>Closed</th><th>W/L</th><th>Win %</th><th>Realized</th><th>MTM</th><th>Net P&amp;L</th><th>PF</th></tr>{cat_rows}</table>
        <h2>Trade Journal</h2>
        <table><tr><th>ID</th><th>Book</th><th>Symbol</th><th>Side</th><th>Qty</th><th>Entry</th><th>SL</th><th>TP1/TP2</th><th>Status</th><th>P&amp;L</th><th>Time</th><th>Comment / Reason</th></tr>{t_rows}</table>
        </body></html>"""
        HTML_REPORT.write_text(doc_html, encoding="utf-8")

    return report


def reset_all_trades(db_path: Path | None = None) -> None:
    conn = _conn(db_path)
    try:
        conn.execute("DELETE FROM paper_trades")
        conn.commit()
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto Paper Trader (BTST/STBT, Intraday, Positional)")
    parser.add_argument("--auto-log", action="store_true", help="Auto-log latest high-probability suggestions")
    parser.add_argument("--update", action="store_true", help="Fetch live prices and check SL/TP hits")
    parser.add_argument("--report", action="store_true", help="Generate CSV + HTML general report")
    args = parser.parse_args()

    if args.auto_log:
        print("AUTO_LOGGED:", auto_log_all_suggestions())
    if args.update:
        print("PRICE_UPDATE:", update_live_prices())
    rep = generate_general_report(export_files=True)
    ov = rep["overall"]
    print(f"=== PAPER TRADE GENERAL REPORT ({rep['generated_at']}) ===")
    print(f"Total: {ov['total']} | Open: {ov['open']} | Closed: {ov['closed']} | Win Rate: {ov['win_rate']:.1f}% | Realized: ₹{ov['realized_pnl']:+,.0f} | MTM: ₹{ov['unrealized_pnl']:+,.0f} | Net: ₹{ov['net_pnl']:+,.0f}")
    for cat, s in rep["by_category"].items():
        print(f"  {cat:11s} -> Total {s['total']:2d} | Open {s['open']:2d} | W/L {s['wins']}/{s['losses']} | Net ₹{s['net_pnl']:+,.0f}")
    print(f"CSV: {CSV_REPORT} | HTML: {HTML_REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
