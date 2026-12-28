#!/usr/bin/env python3
"""
Official NSE Bulk Deals, Block Deals & Short Selling Scanner (Pure Exchange Data).

Strict Data Integrity Rules:
  - Source 1 (Primary): Official NSE API
      https://www.nseindia.com/api/snapshot-capital-market-largedeal
      (cookie warmup on https://www.nseindia.com/)
  - Source 2 (Official Archive Fallback — reliable on cloud hosts too):
      https://archives.nseindia.com/content/equities/block.csv
      https://archives.nseindia.com/content/equities/bulk.csv
  - Zero fabricated, interpolated, mocked, or hand-edited deal rows.
  - Every raw exchange field (Date, Symbol, Security Name, Client Name, Buy/Sell,
    Quantity Traded, Trade Price / Wght. Avg. Price, Remarks) is preserved verbatim.
  - Derived analytics (Deal Value in Rs Cr = qty * price / 1e7, Net Buy/Sell by symbol,
    NIFTY 100 membership tag) are computed purely from raw exchange rows and kept separate.
  - Daily-once caching in bulk_block_data.json:
      * Auto-fetches once per calendar day (IST).
      * Re-checks once after 18:30 IST if earlier fetch happened before 18:30 IST
        (NSE typically publishes evening bulk/block files after market close).
      * If both official NSE endpoints fail, returns an honest error state with official link.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import warnings
from datetime import datetime, time as dtime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

warnings.simplefilter("ignore")

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
OUT_JSON = BASE_DIR / "bulk_block_data.json"

NSE_HOME_URL = "https://www.nseindia.com/"
NSE_REPORT_URL = "https://www.nseindia.com/report-detail/display-bulk-and-block-deals"
NSE_API_URL = "https://www.nseindia.com/api/snapshot-capital-market-largedeal"
NSE_BLOCK_CSV_URL = "https://archives.nseindia.com/content/equities/block.csv"
NSE_BULK_CSV_URL = "https://archives.nseindia.com/content/equities/bulk.csv"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/csv, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": NSE_REPORT_URL,
}

# Reuse NIFTY 100 list strictly for tagging/filtering (never modifies exchange rows)
try:
    from nifty100_breakout_scanner import NIFTY_100 as _N100_LIST
    NIFTY_100_SET = {sym.upper() for sym, _ in _N100_LIST}
except Exception:
    NIFTY_100_SET = set()


def _to_int(val: Any) -> int:
    if val is None:
        return 0
    s = str(val).replace(",", "").strip()
    if not s or s == "-":
        return 0
    try:
        return int(round(float(s)))
    except ValueError:
        return 0


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).replace(",", "").strip()
    if not s or s == "-":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _norm_deal_row(
    deal_type: str,
    date_str: str,
    symbol: str,
    sec_name: str,
    client_name: str,
    buy_sell: str,
    qty_raw: Any,
    price_raw: Any,
    remarks: str,
) -> dict[str, Any]:
    sym = str(symbol or "").strip().upper()
    qty = _to_int(qty_raw)
    price = _to_float(price_raw)
    val_cr = round((qty * price) / 1e7, 4) if (qty > 0 and price is not None) else None
    bs = str(buy_sell or "").strip().upper()
    return {
        "deal_type": deal_type,
        "date": str(date_str or "").strip(),
        "symbol": sym,
        "security_name": str(sec_name or "").strip(),
        "client_name": str(client_name or "").strip(),
        "buy_sell": bs if bs else "-",
        "qty": qty,
        "price": price,
        "value_cr": val_cr,
        "remarks": str(remarks or "-").strip() or "-",
        "is_nifty100": sym in NIFTY_100_SET,
    }


def _fetch_from_nse_api(session: requests.Session) -> dict[str, Any]:
    """Primary: live official NSE JSON API with homepage cookie warmup."""
    session.get(NSE_HOME_URL, timeout=15)
    resp = session.get(NSE_API_URL, timeout=15)
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, dict) or (
        "BLOCK_DEALS_DATA" not in payload and "BULK_DEALS_DATA" not in payload
    ):
        raise ValueError("Unexpected NSE API response structure.")

    raw_block = payload.get("BLOCK_DEALS_DATA") or []
    raw_bulk = payload.get("BULK_DEALS_DATA") or []
    raw_short = payload.get("SHORT_DEALS_DATA") or []

    block_rows = [
        _norm_deal_row(
            "BLOCK",
            r.get("date", ""),
            r.get("symbol", ""),
            r.get("name", ""),
            r.get("clientName", ""),
            r.get("buySell", ""),
            r.get("qty"),
            r.get("watp"),
            r.get("remarks") or "-",
        )
        for r in raw_block
        if isinstance(r, dict) and r.get("symbol")
    ]
    bulk_rows = [
        _norm_deal_row(
            "BULK",
            r.get("date", ""),
            r.get("symbol", ""),
            r.get("name", ""),
            r.get("clientName", ""),
            r.get("buySell", ""),
            r.get("qty"),
            r.get("watp"),
            r.get("remarks") or "-",
        )
        for r in raw_bulk
        if isinstance(r, dict) and r.get("symbol")
    ]
    short_rows = [
        _norm_deal_row(
            "SHORT",
            r.get("date", ""),
            r.get("symbol", ""),
            r.get("name", ""),
            r.get("clientName") or "-",
            r.get("buySell") or "SHORT",
            r.get("qty"),
            r.get("watp"),
            r.get("remarks") or "-",
        )
        for r in raw_short
        if isinstance(r, dict) and r.get("symbol")
    ]

    digest = hashlib.sha256(
        json.dumps(
            {"block": block_rows, "bulk": bulk_rows, "short": short_rows},
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()[:16]

    return {
        "source": "NSE Official API (snapshot-capital-market-largedeal)",
        "source_url": NSE_API_URL,
        "as_on_date": str(payload.get("as_on_date") or "").strip(),
        "block_as_on_date": block_rows[0]["date"] if block_rows else str(payload.get("as_on_date") or ""),
        "bulk_as_on_date": bulk_rows[0]["date"] if bulk_rows else str(payload.get("as_on_date") or ""),
        "short_as_on_date": short_rows[0]["date"] if short_rows else "",
        "block_deals": block_rows,
        "bulk_deals": bulk_rows,
        "short_deals": short_rows,
        "data_hash": digest,
    }


def _parse_nse_csv(text: str, deal_type: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    # Strip any BOM
    cleaned = text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned))
    for r in reader:
        # Normalize header whitespace
        norm = {str(k).strip(): str(v).strip() for k, v in r.items() if k is not None}
        sym = norm.get("Symbol", "")
        if not sym:
            continue
        rows.append(
            _norm_deal_row(
                deal_type,
                norm.get("Date", ""),
                sym,
                norm.get("Security Name", ""),
                norm.get("Client Name", ""),
                norm.get("Buy/Sell", ""),
                norm.get("Quantity Traded", ""),
                norm.get("Trade Price / Wght. Avg. Price", ""),
                norm.get("Remarks", "-"),
            )
        )
    return rows


def _fetch_from_nse_archives(session: requests.Session) -> dict[str, Any]:
    """Official NSE CSV archive fallback (no cookie challenge, cloud-friendly)."""
    rb = session.get(NSE_BLOCK_CSV_URL, timeout=15)
    rb.raise_for_status()
    rl = session.get(NSE_BULK_CSV_URL, timeout=15)
    rl.raise_for_status()

    block_rows = _parse_nse_csv(rb.text, "BLOCK")
    bulk_rows = _parse_nse_csv(rl.text, "BULK")
    if not block_rows and not bulk_rows:
        raise ValueError("Official NSE archive CSV files returned zero rows.")

    digest = hashlib.sha256((rb.text + "||" + rl.text).encode("utf-8")).hexdigest()[:16]
    block_dt = block_rows[0]["date"] if block_rows else ""
    bulk_dt = bulk_rows[0]["date"] if bulk_rows else ""
    as_on = block_dt or bulk_dt

    return {
        "source": "NSE Official Archive CSV (archives.nseindia.com)",
        "source_url": f"{NSE_BLOCK_CSV_URL} | {NSE_BULK_CSV_URL}",
        "as_on_date": as_on,
        "block_as_on_date": block_dt,
        "bulk_as_on_date": bulk_dt,
        "short_as_on_date": "",
        "block_deals": block_rows,
        "bulk_deals": bulk_rows,
        "short_deals": [],
        "data_hash": digest,
    }


def _compute_symbol_summary(block_rows: list[dict[str, Any]], bulk_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pure mathematical aggregation of raw exchange rows (no estimation/alteration)."""
    agg: dict[str, dict[str, Any]] = {}
    for r in block_rows + bulk_rows:
        sym = r["symbol"]
        if sym not in agg:
            agg[sym] = {
                "symbol": sym,
                "security_name": r["security_name"],
                "is_nifty100": r["is_nifty100"],
                "block_count": 0,
                "bulk_count": 0,
                "buy_qty": 0,
                "sell_qty": 0,
                "buy_val_cr": 0.0,
                "sell_val_cr": 0.0,
                "clients": set(),
            }
        a = agg[sym]
        if r["deal_type"] == "BLOCK":
            a["block_count"] += 1
        elif r["deal_type"] == "BULK":
            a["bulk_count"] += 1
        v = float(r["value_cr"] or 0.0)
        if r["buy_sell"] == "BUY":
            a["buy_qty"] += int(r["qty"])
            a["buy_val_cr"] += v
        elif r["buy_sell"] == "SELL":
            a["sell_qty"] += int(r["qty"])
            a["sell_val_cr"] += v
        if r["client_name"] and r["client_name"] != "-":
            a["clients"].add(r["client_name"])

    out = []
    for a in agg.values():
        total_val = a["buy_val_cr"] + a["sell_val_cr"]
        net_val = a["buy_val_cr"] - a["sell_val_cr"]
        out.append(
            {
                "symbol": a["symbol"],
                "security_name": a["security_name"],
                "is_nifty100": a["is_nifty100"],
                "block_count": a["block_count"],
                "bulk_count": a["bulk_count"],
                "buy_qty": a["buy_qty"],
                "sell_qty": a["sell_qty"],
                "net_qty": a["buy_qty"] - a["sell_qty"],
                "buy_val_cr": round(a["buy_val_cr"], 2),
                "sell_val_cr": round(a["sell_val_cr"], 2),
                "net_val_cr": round(net_val, 2),
                "total_val_cr": round(total_val, 2),
                "unique_clients": len(a["clients"]),
            }
        )
    out.sort(key=lambda x: x["total_val_cr"], reverse=True)
    return out


def _is_cache_fresh(cached: dict[str, Any], now_ist: datetime) -> bool:
    """
    Daily-once update rule:
      - Fresh if fetched today (IST).
      - Exception: if it is now >= 18:30 IST (Mon-Fri) and the cached copy
        was fetched before 18:30 IST today, allow one evening refresh so the
        day's freshly published NSE bulk/block data is picked up automatically.
    """
    if not cached or not cached.get("ok"):
        return False
    today_str = now_ist.strftime("%Y-%m-%d")
    if cached.get("fetched_date_ist") != today_str:
        return False
    fetched_time_str = cached.get("fetched_time_ist", "00:00:00")
    try:
        ft = datetime.strptime(fetched_time_str, "%H:%M:%S").time()
    except ValueError:
        return True
    is_weekday = now_ist.weekday() < 5
    evening_cutoff = dtime(18, 30)
    if is_weekday and now_ist.time() >= evening_cutoff and ft < evening_cutoff:
        return False
    return True


def _load_cache() -> dict[str, Any] | None:
    if not OUT_JSON.exists():
        return None
    try:
        return json.loads(OUT_JSON.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save_cache(data: dict[str, Any]) -> None:
    try:
        OUT_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def fetch_bulk_block_deals(force_refresh: bool = False, save_json: bool = True) -> dict[str, Any]:
    """
    Returns pure official NSE Bulk & Block Deals with daily-once caching.
    Zero fabricated/mocked rows under any failure condition.
    """
    now_ist = datetime.now(IST)
    cached = _load_cache()
    if not force_refresh and cached and _is_cache_fresh(cached, now_ist):
        cached = dict(cached)
        cached["cache_status"] = "DAILY_CACHE_HIT"
        return cached

    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    errors: list[str] = []
    raw_result: dict[str, Any] | None = None

    # Priority 1: Live official NSE JSON API
    try:
        raw_result = _fetch_from_nse_api(session)
    except Exception as exc:
        errors.append(f"NSE API error: {exc}")

    # Priority 2: Official NSE Archive CSVs (exact same exchange data)
    if raw_result is None:
        try:
            raw_result = _fetch_from_nse_archives(session)
        except Exception as exc:
            errors.append(f"NSE Archive CSV error: {exc}")

    if raw_result is None:
        # Honest failure — never invent or alter data
        if cached and cached.get("ok"):
            # Return last verified official snapshot clearly flagged stale
            stale = dict(cached)
            stale["cache_status"] = "STALE_FALLBACK_AFTER_ERROR"
            stale["fetch_errors"] = errors
            stale["last_attempt_ist"] = now_ist.strftime("%d-%b-%Y %H:%M:%S IST")
            return stale
        return {
            "ok": False,
            "source": "Unavailable",
            "report_url": NSE_REPORT_URL,
            "fetched_date_ist": now_ist.strftime("%Y-%m-%d"),
            "fetched_time_ist": now_ist.strftime("%H:%M:%S"),
            "fetched_at_ist": now_ist.strftime("%d-%b-%Y %H:%M:%S IST"),
            "cache_status": "ERROR",
            "fetch_errors": errors,
            "as_on_date": "",
            "block_as_on_date": "",
            "bulk_as_on_date": "",
            "short_as_on_date": "",
            "block_deals": [],
            "bulk_deals": [],
            "short_deals": [],
            "symbol_summary": [],
            "stats": {
                "block_count": 0,
                "bulk_count": 0,
                "short_count": 0,
                "block_val_cr": 0.0,
                "bulk_val_cr": 0.0,
                "total_val_cr": 0.0,
                "block_buy_cr": 0.0,
                "block_sell_cr": 0.0,
                "bulk_buy_cr": 0.0,
                "bulk_sell_cr": 0.0,
                "nifty100_deals": 0,
            },
        }

    block_rows = raw_result["block_deals"]
    bulk_rows = raw_result["bulk_deals"]
    short_rows = raw_result["short_deals"]

    # Sort purely for readability by Deal Value desc (raw rows untouched)
    block_sorted = sorted(block_rows, key=lambda x: x["value_cr"] or 0.0, reverse=True)
    bulk_sorted = sorted(bulk_rows, key=lambda x: x["value_cr"] or 0.0, reverse=True)
    summary = _compute_symbol_summary(block_rows, bulk_rows)

    block_buy_cr = sum(float(r["value_cr"] or 0.0) for r in block_rows if r["buy_sell"] == "BUY")
    block_sell_cr = sum(float(r["value_cr"] or 0.0) for r in block_rows if r["buy_sell"] == "SELL")
    bulk_buy_cr = sum(float(r["value_cr"] or 0.0) for r in bulk_rows if r["buy_sell"] == "BUY")
    bulk_sell_cr = sum(float(r["value_cr"] or 0.0) for r in bulk_rows if r["buy_sell"] == "SELL")
    block_val_cr = sum(float(r["value_cr"] or 0.0) for r in block_rows)
    bulk_val_cr = sum(float(r["value_cr"] or 0.0) for r in bulk_rows)
    n100_cnt = sum(1 for r in (block_rows + bulk_rows) if r["is_nifty100"])

    prev_hash = cached.get("data_hash") if cached else None
    is_new_update = (prev_hash is not None and prev_hash != raw_result["data_hash"])

    result: dict[str, Any] = {
        "ok": True,
        "source": raw_result["source"],
        "source_url": raw_result["source_url"],
        "report_url": NSE_REPORT_URL,
        "fetched_date_ist": now_ist.strftime("%Y-%m-%d"),
        "fetched_time_ist": now_ist.strftime("%H:%M:%S"),
        "fetched_at_ist": now_ist.strftime("%d-%b-%Y %H:%M:%S IST"),
        "cache_status": "FRESH_UPDATE" if is_new_update else "FETCHED_LIVE",
        "data_hash": raw_result["data_hash"],
        "fetch_errors": errors,
        "as_on_date": raw_result["as_on_date"],
        "block_as_on_date": raw_result["block_as_on_date"],
        "bulk_as_on_date": raw_result["bulk_as_on_date"],
        "short_as_on_date": raw_result["short_as_on_date"],
        "block_deals": block_sorted,
        "bulk_deals": bulk_sorted,
        "short_deals": short_rows,
        "symbol_summary": summary,
        "stats": {
            "block_count": len(block_rows),
            "bulk_count": len(bulk_rows),
            "short_count": len(short_rows),
            "block_val_cr": round(block_val_cr, 2),
            "bulk_val_cr": round(bulk_val_cr, 2),
            "total_val_cr": round(block_val_cr + bulk_val_cr, 2),
            "block_buy_cr": round(block_buy_cr, 2),
            "block_sell_cr": round(block_sell_cr, 2),
            "bulk_buy_cr": round(bulk_buy_cr, 2),
            "bulk_sell_cr": round(bulk_sell_cr, 2),
            "nifty100_deals": n100_cnt,
        },
    }

    if save_json:
        _save_cache(result)
    return result


def fetch_related_news(
    symbols: list[str],
    name_map: dict[str, str] | None = None,
    max_per_symbol: int = 2,
) -> list[dict[str, Any]]:
    """
    Optional live news headlines for selected deal symbols (via Yahoo Finance .NS).
    Filters strictly to headlines mentioning the symbol or security name so unrelated
    articles are excluded. Never alters exchange deal data.
    """
    try:
        import yfinance as yf
    except Exception:
        return []

    stop_words = {"LTD", "LIMITED", "INDIA", "INDIAN", "CORP", "CORPORATION", "CO", "INC", "PVT", "PRIVATE", "THE", "AND", "OF"}
    seen_urls: set[str] = set()
    items: list[dict[str, Any]] = []
    for sym in symbols[:10]:
        su = sym.upper()
        sec_name = (name_map or {}).get(su, "")
        tokens = [su]
        for w in sec_name.upper().replace(".", " ").replace("'", " ").replace("&", " ").split():
            if len(w) >= 4 and w not in stop_words and w not in tokens:
                tokens.append(w)

        try:
            t = yf.Ticker(f"{su}.NS")
            raw_news = t.news or []
        except Exception:
            continue
        count = 0
        for entry in raw_news:
            if count >= max_per_symbol:
                break
            content = entry.get("content") if isinstance(entry, dict) else None
            if isinstance(content, dict):
                title = str(content.get("title") or "").strip()
                summary = str(content.get("summary") or "").strip()
                pub = str(content.get("pubDate") or "").strip()
                prov = (content.get("provider") or {}).get("displayName", "")
                url = (
                    (content.get("clickThroughUrl") or {}).get("url")
                    or (content.get("canonicalUrl") or {}).get("url")
                    or ""
                )
            else:
                title = str(entry.get("title") or "").strip()
                summary = ""
                pub = str(entry.get("providerPublishTime") or "").strip()
                prov = str(entry.get("publisher") or "").strip()
                url = str(entry.get("link") or "").strip()
            if not title or (url and url in seen_urls):
                continue
            hay = f"{title} {summary}".upper()
            if tokens and not any(tok in hay for tok in tokens[:3]):
                continue
            if url:
                seen_urls.add(url)
            items.append(
                {
                    "symbol": su,
                    "title": title,
                    "publisher": prov or "News",
                    "published": pub[:10] if len(pub) >= 10 else pub,
                    "url": url,
                }
            )
            count += 1
    return items


if __name__ == "__main__":
    res = fetch_bulk_block_deals(force_refresh=True, save_json=True)
    print("OK:", res["ok"], "| Source:", res["source"], "| Status:", res["cache_status"])
    print(
        "Dates — as_on:", res["as_on_date"],
        "| block:", res["block_as_on_date"],
        "| bulk:", res["bulk_as_on_date"],
        "| short:", res["short_as_on_date"],
    )
    print("Stats:", res["stats"])
    if res["block_deals"]:
        print("Top Block Deal:", res["block_deals"][0])
    if res["bulk_deals"]:
        print("Top Bulk Deal:", res["bulk_deals"][0])
