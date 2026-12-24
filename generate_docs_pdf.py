#!/usr/bin/env python3
"""
Generate comprehensive, styled PDF documentation covering all 7 tabs of the
NSE Market Structure Dashboard, scoring formulas, workflows, integrations,
and file reference map.

Output: c:\\Tradingview-2027\\NSE_Market_Structure_Dashboard_Documentation.pdf
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent
PDF_OUT = BASE_DIR / "NSE_Market_Structure_Dashboard_Documentation.pdf"

# Palette (professional dark-navy + slate + emerald/crimson accents matching dashboard)
NAVY = colors.HexColor("#0B1020")
NAVY_MID = colors.HexColor("#121931")
NAVY_LIGHT = colors.HexColor("#1E2A4A")
ACCENT = colors.HexColor("#0284C7")
TEAL = colors.HexColor("#0F766E")
GREEN_BG = colors.HexColor("#ECFDF5")
GREEN_TXT = colors.HexColor("#166534")
RED_BG = colors.HexColor("#FEF2F2")
RED_TXT = colors.HexColor("#991B1B")
AMBER_BG = colors.HexColor("#FFFBEB")
AMBER_TXT = colors.HexColor("#92400E")
SLATE_BG = colors.HexColor("#F1F5F9")
BORDER = colors.HexColor("#CBD5E1")
TEXT_DARK = colors.HexColor("#0F172A")
TEXT_MUTED = colors.HexColor("#475569")


def _build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "cover_kicker": ParagraphStyle("cover_kicker", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=10, textColor=colors.HexColor("#38BDF8"), spaceAfter=8),
        "cover_title": ParagraphStyle("cover_title", parent=base["Title"], fontName="Helvetica-Bold", fontSize=26, leading=32, textColor=colors.white, alignment=0, spaceAfter=10),
        "cover_sub": ParagraphStyle("cover_sub", parent=base["Normal"], fontName="Helvetica", fontSize=12, leading=17, textColor=colors.HexColor("#CBD5E1"), spaceAfter=18),
        "h1": ParagraphStyle("h1", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=14.5, leading=18, textColor=NAVY_MID, spaceBefore=4, spaceAfter=4),
        "h2": ParagraphStyle("h2", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=10.2, leading=13, textColor=ACCENT, spaceBefore=5, spaceAfter=2.5),
        "body": ParagraphStyle("body", parent=base["Normal"], fontName="Helvetica", fontSize=8.4, leading=11.6, textColor=TEXT_DARK, spaceAfter=3.5),
        "bullet": ParagraphStyle("bullet", parent=base["Normal"], fontName="Helvetica", fontSize=8.3, leading=11.5, textColor=TEXT_DARK, leftIndent=12, bulletIndent=3, spaceAfter=2),
        "small": ParagraphStyle("small", parent=base["Normal"], fontName="Helvetica", fontSize=6.9, leading=8.4, textColor=TEXT_MUTED, spaceAfter=1),
        "tbl_hdr": ParagraphStyle("tbl_hdr", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=7.6, leading=9.4, textColor=colors.white),
        "tbl_cell": ParagraphStyle("tbl_cell", parent=base["Normal"], fontName="Helvetica", fontSize=7.0, leading=8.7, textColor=TEXT_DARK),
        "callout": ParagraphStyle("callout", parent=base["Normal"], fontName="Helvetica", fontSize=7.9, leading=10.8, textColor=TEXT_DARK),
    }


def _styled_table(data: list[list[str]], col_widths: list[float], st: dict[str, ParagraphStyle], header_bg: colors.Color = NAVY_MID) -> Table:
    wrapped = []
    for r_idx, row in enumerate(data):
        style = st["tbl_hdr"] if r_idx == 0 else st["tbl_cell"]
        wrapped.append([Paragraph(str(c), style) for c in row])
    t = Table(wrapped, colWidths=col_widths, repeatRows=1)
    cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), header_bg),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 2.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
    ]
    for r in range(1, len(data)):
        if r % 2 == 0:
            cmds.append(("BACKGROUND", (0, r), (-1, r), SLATE_BG))
    t.setStyle(TableStyle(cmds))
    return t


def _callout(text: str, st: dict[str, ParagraphStyle], bg: colors.Color = AMBER_BG, border_c: colors.Color = colors.HexColor("#F59E0B"), width: float = 178 * mm) -> Table:
    t = Table([[Paragraph(text, st["callout"])]], colWidths=[width])
    t.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), bg),
            ("LINEBEFORE", (0, 0), (0, -1), 3.0, border_c),
            ("BOX", (0, 0), (-1, -1), 0.4, BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ])
    )
    return t


def _section_banner(tab_num: str, title: str, subtitle: str, bg: colors.Color = NAVY_MID) -> Table:
    html_txt = f'<font size="7.2" color="#7DD3FC"><b>{tab_num}</b></font><br/><font size="12.2" color="#FFFFFF"><b>{title}</b></font><br/><font size="7.8" color="#CBD5E1">{subtitle}</font>'
    t = Table([[Paragraph(html_txt, ParagraphStyle("bn", fontName="Helvetica", leading=13.5))]], colWidths=[178 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 5.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5.5),
        ("ROUNDEDCORNERS", [4, 4, 4, 4]),
    ]))
    return t


def _draw_footer(canvas, doc) -> None:
    page_num = canvas.getPageNumber()
    if page_num == 1:
        # Dark hero background on cover page
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)
        # Subtle accent strip on top
        canvas.setFillColor(ACCENT)
        canvas.rect(0, A4[1] - 6 * mm, A4[0], 6 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.HexColor("#162244"))
        canvas.rect(0, 0, A4[0], 22 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.HexColor("#94A3B8"))
        canvas.setFont("Helvetica", 8)
        canvas.drawString(16 * mm, 9 * mm, "NSE Market Structure Dashboard  ·  Complete Technical & Trading Reference Manual")
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, "Educational Documentation — Not SEBI Advice")
        canvas.restoreState()
        return

    canvas.saveState()
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.5)
    canvas.line(16 * mm, 13 * mm, A4[0] - 16 * mm, 13 * mm)
    canvas.setFillColor(TEXT_MUTED)
    canvas.setFont("Helvetica", 7.8)
    canvas.drawString(16 * mm, 8.5 * mm, "NSE Market Structure Dashboard  ·  All 7 Tabs Complete Documentation")
    canvas.drawRightString(A4[0] - 16 * mm, 8.5 * mm, f"Page {page_num}")
    canvas.restoreState()


def build_pdf() -> Path:
    st = _build_styles()
    now_str = datetime.now(IST).strftime("%d %B %Y, %H:%M IST")
    doc = SimpleDocTemplate(
        str(PDF_OUT),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=10 * mm,
        bottomMargin=14 * mm,
        title="NSE Market Structure Dashboard — Complete Documentation (All 7 Tabs)",
        author="TradingView-2027 Workspace",
    )

    story = []

    # ── PAGE 1: COVER PAGE ───────────────────────────────────────────────────
    story.append(Spacer(1, 24 * mm))
    story.append(Paragraph("COMPLETE USER &amp; TECHNICAL DOCUMENTATION  ·  ALL 7 TABS", st["cover_kicker"]))
    story.append(Paragraph("NSE Market Structure<br/>Trading Dashboard", st["cover_title"]))
    story.append(Paragraph(
        "Multi-timeframe market structure, institutional breakout coils, candlestick &amp; chart patterns, "
        "Fibonacci 61.8%–78.6% Golden Pocket setups, global commodity MACD divergence, "
        "Google Sheets sync, and Telegram alert automation.",
        st["cover_sub"],
    ))
    story.append(Spacer(1, 8 * mm))

    cover_meta = Table([
        [Paragraph('<font color="#7DD3FC" size="8"><b>GENERATED</b></font><br/><font color="#FFFFFF" size="9.5">' + now_str + '</font>', st["body"]),
         Paragraph('<font color="#7DD3FC" size="8"><b>PRIMARY APP (UNIFIED)</b></font><br/><font color="#FFFFFF" size="9.5">streamlit_app.py (7 Tabs)</font>', st["body"]),
         Paragraph('<font color="#7DD3FC" size="8"><b>LIVE DATA FEEDS</b></font><br/><font color="#FFFFFF" size="9.5">FYERS API v3 (Free) + yfinance</font>', st["body"])],
        [Paragraph('<font color="#7DD3FC" size="8"><b>LOCAL PREVIEW</b></font><br/><font color="#FFFFFF" size="9.5">http://127.0.0.1:8501/</font>', st["body"]),
         Paragraph('<font color="#7DD3FC" size="8"><b>CLOUD URL</b></font><br/><font color="#FFFFFF" size="9.5">dailytradewithmp.streamlit.app</font>', st["body"]),
         Paragraph('<font color="#7DD3FC" size="8"><b>GITHUB REPO</b></font><br/><font color="#FFFFFF" size="9.5">mahendra-beit/intradaydashboard</font>', st["body"])],
    ], colWidths=[59 * mm, 60 * mm, 59 * mm])
    cover_meta.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#141F3D")),
        ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#263A69")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#263A69")),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(cover_meta)
    story.append(Spacer(1, 14 * mm))

    toc_data = [
        ["Tab / Section", "Timeframes", "Universe", "Primary Goal"],
        ["1. Intraday", "5m / 15m", "NIFTY, BANKNIFTY + 34 F&amp;O", "Same-day Sweep → MSS → FVG setups (Top 5 Buy / Sell)"],
        ["2. Positional Swing", "1H / 1D", "34 F&amp;O Equities", "3–10 trading day equity swings aligned with Daily EMA"],
        ["3. NIFTY 100 Monthly", "1D (60D/20D)", "~104 NIFTY 50 + Next 50", "15–30D / rollover coils, breakouts & B→T / T→B reversals"],
        ["4. Patterns", "1D / 1H", "~104 NIFTY 50 + Next 50", "DB Bottom/Top, Flag-Pole, Stars, Hammers (Top 10 UP/DN)"],
        ["5. Weekly/Monthly BO-BD", "1W / 1M", "~104 NIFTY 50 + Next 50", "ATH, 12M/6M, 52W/26W major breakouts & breakdowns"],
        ["6. Fib 61–78 Pocket", "1H / 1D", "~104 NIFTY 50 + Next 50", "61.8%–78.6% retracement + candles + Sheet & Telegram"],
        ["7. Commodity", "1H", "Gold, Silver, Crude, NG", "MACD(12,26,9) divergence + 20H BO/BD + 1H patterns"],
    ]
    toc_tbl = Table([[Paragraph(f'<b>{c}</b>' if r == 0 else c, ParagraphStyle("tc", fontName="Helvetica-Bold" if r == 0 else "Helvetica", fontSize=8.1, leading=11, textColor=colors.white if r == 0 else colors.HexColor("#E2E8F0"))) for c in row] for r, row in enumerate(toc_data)],
                    colWidths=[42 * mm, 24 * mm, 42 * mm, 70 * mm])
    toc_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#111A33")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#111A33"), colors.HexColor("#162140")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#263A69")),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5.5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(Paragraph("INSIDE THIS MANUAL", st["cover_kicker"]))
    story.append(toc_tbl)
    story.append(Spacer(1, 14 * mm))
    story.append(Paragraph(
        '<font color="#94A3B8" size="8.5">Companion Modules Included: TradingView Pine Script v6 Strategy '
        '(nse_market_structure_5m_15m.pine), Google Sheets Integration (NSE Fib 61.8-78.6 Dashboard), '
        'Telegram Bot Alerts (notify_sync.py), Telegram Userbot Forwarder (telegram_forwarder/), '
        'and Daily 9:00 AM IST Scheduled Automation.</font>',
        st["body"],
    ))
    story.append(PageBreak())

    # ── PAGE 2: ARCHITECTURE & CORE FRAMEWORK ────────────────────────────────
    story.append(Paragraph("1. System Overview &amp; Core Market Structure Framework", st["h1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=ACCENT, spaceAfter=6))
    story.append(Paragraph(
        "The dashboard follows a <b>top-down multi-timeframe philosophy</b>: the higher timeframe defines market bias, "
        "value zones, and targets; the lower timeframe times entries after liquidity is swept and displacement confirms intent.",
        st["body"],
    ))

    story.append(Paragraph("1.1 Global Controls &amp; Data Feed Priority", st["h2"]))
    story.append(_styled_table([
        ["Control / Feature", "How It Works", "Notes"],
        ["Feed Selector (auto / yfinance / fyers)", "<b>auto</b> uses FYERS API v3 whenever a valid daily token (or TOTP config) exists; otherwise falls back automatically to free yfinance.", "FYERS Standard Plan is Rs.0 free (5 req/s, 50 req/min, 5,000 req/day)."],
        ["Auto 5m (9–4) Toggle", "Runs native Streamlit <b>@st.fragment(run_every=300)</b> with 285s cache TTL on NSE weekdays <b>09:00–16:00 IST</b>.", "Switches cleanly to Manual Mode outside 09:00–16:00 IST &amp; on weekends."],
        ["Refresh All Button", "Clears all Streamlit data caches and immediately rescans the active tab.", "Intraday cache 285s · Swing/Patterns/Fib 30m · Monthly/W-M 60m."],
        ["VWAP Arrow Indicator", "Compares running LTP vs intraday VWAP:<br/><b>Green [UP] Above VWAP (+diff)</b> if LTP ≥ VWAP<br/><b>Red [DN] Below VWAP (-diff)</b> if LTP &lt; VWAP", "Index spots on yfinance have 0 volume so TWAP is used as fallback."],
        ["FYERS Daily Reset", "FYERS tokens reset daily around <b>06:30 AM IST</b>. Cached tokens saved before 06:30 AM are automatically treated as expired.", "Browser OAuth keeps PIN/TOTP off disk; optional TOTP enables hands-free login."],
    ], [44 * mm, 82 * mm, 52 * mm], st))

    story.append(Paragraph("1.2 Market Structure Definitions Used Across All Tabs", st["h2"]))
    story.append(_styled_table([
        ["Concept", "Exact Rule Used in Code", "Trading Meaning"],
        ["Confirmed Swing Pivot", "Pivot High/Low with <b>left = right = 3</b> bars (HTF: 15m/1D/1W) or <b>2 bars</b> (LTF: 5m/1H).", "Filters micro-wick noise; non-repainting (confirmed after right bars close)."],
        ["BOS (Break of Structure)", "Candle <b>body closes</b> beyond the prior swing high (uptrend) or swing low (downtrend).", "Trend continuation confirmed. Wick-only breaks do NOT count."],
        ["Liquidity Sweep", "Wick breaks beyond swing high/low, PDH/PDL, or ORB, then candle <b>closes back inside</b>.", "Stop-hunt warning / setup fuel — not a trend change by itself."],
        ["MSS / CHoCH", "Displacement candle (body ≥ 0.90–1.0× ATR14) <b>body-closes</b> past the opposing LTF swing.", "Confirms institutional shift in order flow after a sweep."],
        ["Discount / Premium", "Active leg Equilibrium = (Leg High + Leg Low) / 2. Below 50% = <b>Discount</b>; above 50% = <b>Premium</b>.", "Buy pullbacks in Discount; sell rallies in Premium."],
        ["ATR Coil Ratio", "<b>ATR(10) / ATR(50)</b>. Values below <b>0.85–0.92</b> signal tight volatility compression.", "Price typically coils quietly before an explosive breakout/breakdown."],
        ["15D Up/Down Volume", "Sum of volume on green candles divided by sum of volume on red candles over last 15 days.", "<b>&gt; 1.30×</b> = stealth accumulation · <b>&lt; 0.78×</b> = stealth distribution."],
        ["Relative Strength (RS)", "Symbol return minus <b>NIFTY 50</b> return over same window (Intraday, 20D, or 3M).", "Identifies institutional leaders (positive) and laggards (negative)."],
    ], [38 * mm, 76 * mm, 64 * mm], st))

    story.append(Spacer(1, 5 * mm))
    story.append(_callout(
        "<b>Key Architecture Choice:</b> <b>streamlit_app.py</b> is the single unified UI for both local (<b>http://127.0.0.1:8501/</b>) "
        "and Streamlit Cloud (<b>https://dailytradewithmp.streamlit.app/</b>). All 7 tabs live in one codebase so fixes and features "
        "never drift apart. Legacy Flask server (<b>nse_live_dashboard.py</b> on port 8787) remains available as an optional local backup "
        "holding the first 5 tabs and FYERS browser OAuth callback.",
        st, bg=colors.HexColor("#EFF6FF"), border_c=ACCENT,
    ))

    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph("1.3 Score Interpretation Guide (0–10 Scale)", st["h2"]))
    story.append(_styled_table([
        ["Score Band", "Badge Color", "Interpretation &amp; Recommended Action"],
        ["7 – 10 / 10", "Green (High)", "High-probability multi-factor confluence (HTF bias + location + trigger + RS + R:R aligned). Primary focus list."],
        ["5 – 6 / 10", "Amber (Mid)", "Developing setup — wait for explicit BO/BD body-close trigger or LTF candle confirmation before entry."],
        ["0 – 4 / 10", "Slate (Low)", "Insufficient confluence or counter-trend. Keep on passive watchlist only."],
    ], [28 * mm, 28 * mm, 122 * mm], st))

    story.append(PageBreak())

    # ── PAGE 3: TAB 1 INTRADAY + TAB 2 POSITIONAL SWING ──────────────────────
    story.append(_section_banner("TAB 1 OF 7  ·  nse_ms_scanner.py", "Intraday (5m / 15m)", "NIFTY, BANKNIFTY &amp; 34 Liquid NSE F&amp;O Stocks  ·  Same-Day Execution  ·  Auto-Refresh 5 min (09:00-16:00 IST)", NAVY_MID))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        "Built for clean intraday trend continuation and liquidity-sweep reversals. <b>15m</b> sets the directional bias and "
        "50% equilibrium zone; <b>5m</b> identifies the sweep, displacement MSS, Fair Value Gap (FVG) entry, and structure stop-loss.",
        st["body"],
    ))
    story.append(Paragraph("10-Point Intraday Scoring Model", st["h2"]))
    story.append(_styled_table([
        ["Factor", "Max", "BUY (Long) Criteria", "SELL (Short) Criteria"],
        ["15m Structure", "2", "Confirmed HH/HL + body-close BOS (+2); neutral &gt; EQ (+1).", "Confirmed LH/LL + body-close BOS (+2); neutral &lt; EQ (+1)."],
        ["RS vs NIFTY", "2", "Intraday % − NIFTY % ≥ +0.25% (+2); ≥ −0.05% (+1). (NIFTY: +1 if &gt; +0.15%).", "Intraday % − NIFTY % ≤ −0.25% (+2); ≤ +0.05% (+1). (NIFTY: +1 if &lt; −0.15%)."],
        ["Location + VWAP", "2", "15m Discount (≤ 55%) or clean ORB hold (+1) + above/reclaim VWAP (+1).", "15m Premium (≥ 45%) or below ORB (+1) + below/reject VWAP (+1)."],
        ["5m Trigger", "2", "5m/PDL/ORB wick sweep (+1) + displacement Bull MSS (+1).", "5m/PDH/ORB wick sweep (+1) + displacement Bear MSS (+1)."],
        ["Risk : Reward", "2", "1:R to 15m swing high ≥ 2.0 (+2); 1.5–2.0 (+1). Min SL buffer enforced.", "1:R to 15m swing low ≥ 2.0 (+2); 1.5–2.0 (+1). Min SL buffer enforced."],
    ], [30 * mm, 12 * mm, 68 * mm, 68 * mm], st))
    story.append(Paragraph("Trade Levels &amp; NSE Session Windows (IST)", st["h2"]))
    story.append(_styled_table([
        ["IST Window", "Dashboard Status Badge", "Rule"],
        ["09:00 – 09:15", "PRE-OPEN", "Pre-market watchlist only (from prior session close)."],
        ["09:15 – 09:30", "OPENING RANGE (Observe Only)", "Let auction volatility settle; script records ORB High/Low."],
        ["09:30 – 11:30", "PRIME MORNING WINDOW (Live)", "Best window for PDH/PDL/ORB sweeps + 5m MSS entries."],
        ["11:30 – 13:15", "MID-DAY CHOP FILTER (Caution)", "Often sideways on non-event days; skip marginal setups."],
        ["13:15 – 14:45", "PRIME AFTERNOON WINDOW (Live)", "Second strong institutional trend/reversal window."],
        ["14:45 – 15:30", "CLOSING WINDOW (Square-Off Soon)", "Avoid new entries; square off intraday MIS by 15:10 IST."],
    ], [30 * mm, 58 * mm, 90 * mm], st, header_bg=TEAL))
    story.append(Paragraph(
        "<b>Entry / SL / Targets:</b> Entry uses recent 5m <b>FVG midpoint</b> (or 50% retrace of sweep leg). "
        "Minimum SL distance is <b>max(0.8 × ATR5(14), 0.20% of price)</b> to prevent noise stop-outs. "
        "<b>TP1</b> = 1.5R (book 50% partial, trail SL to breakeven after new 5m BOS). <b>TP2</b> = nearest 15m swing (or 2.5R fallback).",
        st["body"],
    ))
    story.append(Spacer(1, 2 * mm))
    story.append(_callout(
        "<b>Companion TradingView Strategy:</b> <i>nse_market_structure_5m_15m.pine</i> (Pine Script v6) runs the exact same "
        "non-repainting 15m bias (closed bar <b>[1]</b> with <b>lookahead_on</b>) + 5m Sweep → MSS → FVG limit bracket orders on a <b>5m</b> chart, "
        "with Rs.5,000 fixed risk per trade, max 3 trades/day, lunch-chop filter, and automatic 15:10 IST intraday square-off.",
        st, bg=GREEN_BG, border_c=colors.HexColor("#22C55E"),
    ))

    story.append(Spacer(1, 4 * mm))
    story.append(_section_banner("TAB 2 OF 7  ·  positional_scanner.py", "Positional Swing (1H / 1D)", "34 Liquid NSE F&amp;O Equities  ·  Holding Horizon: 3-10 Trading Days  ·  Cache: 30 min", colors.HexColor("#92400E")))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        "Designed for multi-day equity swing trades (cash or stock futures). Excludes index spots (NIFTY/BANKNIFTY) from picks "
        "while using <b>NIFTY Daily 20D return</b> as the relative strength benchmark.",
        st["body"],
    ))
    story.append(_styled_table([
        ["Factor (10 Pts Total)", "Max", "BUY Swing Criteria", "SELL Swing Criteria"],
        ["1D Structure + EMA", "2", "1D HH/HL BOS (+1) + Price &gt; EMA20 ≥ EMA50 (+1).", "1D LH/LL BOS (+1) + Price &lt; EMA20 ≤ EMA50 (+1)."],
        ["20D RS vs NIFTY", "2", "20D return − NIFTY 20D ≥ +3.0% (+2); ≥ 0% (+1).", "20D return − NIFTY 20D ≤ −3.0% (+2); ≤ 0% (+1)."],
        ["Value Zone &amp; MA", "2", "Daily Zone ≤ 60% (+1) + within 2.5%–3% of EMA20/50 (+1).", "Daily Zone ≥ 40% (+1) + rejecting near EMA20/50 (+1)."],
        ["1H Swing Trigger", "2", "1H swing wick sweep (+1) + 1H displacement MSS (+1).", "1H swing wick sweep (+1) + 1H displacement MSS (+1)."],
        ["Swing Risk : Reward", "2", "R:R ≥ 2.0 (+2); 1.5–2.0 (+1). Min 1.2% equity SL buffer.", "R:R ≥ 2.0 (+2); 1.5–2.0 (+1). Min 1.2% equity SL buffer."],
    ], [36 * mm, 12 * mm, 65 * mm, 65 * mm], st, header_bg=colors.HexColor("#B45309")))
    story.append(Paragraph(
        "<b>Key Displays &amp; FYERS Rate-Limit Protection:</b> Shows 20D return, RS20 vs NIFTY, Daily EMA20 &amp; EMA50, Daily RSI(14), "
        "inline 24-day Daily SVG sparkline, and TradingView symbol chip. When FYERS API v3 is active, requests pause briefly after call #44 "
        "with 429 retry/backoff to stay cleanly within FYERS' free 50 req/min limit. Always check upcoming earnings dates before carrying overnight.",
        st["body"],
    ))

    story.append(PageBreak())

    # ── PAGE 4: TAB 3 NIFTY 100 MONTHLY + TAB 4 PATTERNS ─────────────────────
    story.append(_section_banner("TAB 3 OF 7  ·  nifty100_breakout_scanner.py", "NIFTY 100 Monthly (15-30D / Rollover)", "~104 NIFTY 50 + NIFTY Next 50 Stocks  ·  Pre-Move Accumulation / Distribution Coils  ·  Cache: 60 min", colors.HexColor("#5B21B6")))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        "Answers the question: <i>\"Which stocks are reacting BEFORE a big 15–30+ day or month-to-month rollover move?\"</i> "
        "Scans ~104 large- and upper-mid-cap NSE leaders on Daily (14-month lookback) candles for volatility compression, "
        "stealth institutional volume shifts, fresh breakouts, and early reversals.",
        st["body"],
    ))
    story.append(_styled_table([
        ["Setup Bucket", "Exact Detection Criteria", "How to Trade It"],
        ["[UP] Recent 60D Breakout", "Body close broke above prior 60D High within last <b>1–5 trading days</b>, still ≤ +6.5% extended.", "Carry 15–30D / roll while Daily EMA20 holds; buy slight retest."],
        ["[UP] Near 60D Breakout (Coil)", "Price within <b>−3.8% to +0.5%</b> of 60D High + tight coil (ATR10/50 ≤ 0.92 or 20D range ≤ 10.5%).", "Alert just below 60D High; enter on Daily body-close breakout + RVOL ≥ 1.3×."],
        ["[UP] Bottom → Top Reversal", "≥ 12% below 52W High, Higher Low formed, reclaimed EMA20, breaking 10D high.", "Early base accumulation long; trail under higher lows."],
        ["[DN] Recent 60D Breakdown", "Body close broke below prior 60D Low within last <b>1–5 trading days</b>, ≤ 6.5% extended.", "Short futures carry / exit longs while below EMA20."],
        ["[DN] Near 60D Breakdown (Coil)", "Price within <b>−0.5% to +3.8%</b> of 60D Low + tight coil + weak Up/Dn volume.", "Heavy distribution watch; short on clean daily close below 60D Low."],
        ["[DN] Top → Bottom Reversal", "Within 18% of 52W High, Lower High formed, lost EMA20, breaking 10D low.", "Early distribution warning — trim longs or initiate positional short."],
    ], [42 * mm, 76 * mm, 60 * mm], st, header_bg=colors.HexColor("#6D28D9")))
    story.append(Paragraph(
        "<b>Risk Plan &amp; Scoring:</b> SL anchored to 20D Low/High or EMA50 (clamped between <b>3% and 8%</b> for monthly carry). "
        "TP1 = 1.5R; TP2 = max(52W High, 2.5R) for longs or min(52W Low, 2.5R) for shorts. "
        "Full searchable 104-stock table supports filtering by bucket and sorting by BO+, BD-, Accum Vol, Distrib Vol, or RS20.",
        st["body"],
    ))

    story.append(Spacer(1, 7 * mm))
    story.append(_section_banner("TAB 4 OF 7  ·  pattern_scanner.py", "Price Action &amp; Chart Patterns (1D / 1H)", "DB Bottom/Top · Flag-Pole · Morning/Evening Star · Hammers · Engulfing · Inside Bar  ·  Tiered Output", TEAL))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        "Scans both <b>1D</b> and <b>1H</b> charts across ~104 NIFTY 100 / Next 50 stocks. Output is cleanly split into "
        "<b>Tier 1 High-Probability cards (Top 10 UP &amp; Top 10 DOWN, Score ≥ 6/10)</b> with explicit <b>Reason</b> explanations, "
        "and <b>Tier 2 separate Other UP / Other DOWN watchlist tables</b> (never mixed into one giant table).",
        st["body"],
    ))
    story.append(_styled_table([
        ["Pattern", "Direction", "Exact Mathematical Detection Rule", "Pts"],
        ["Double Bottom (DB Bottom)", "Bullish", "2 confirmed swing lows within ≤ 2.5% (1D) / 1.2% (1H), ≥ 6 bars apart, neckline ≥ 4% (1D) / 1.8% (1H) above. Tags: BO / Near BO (≤ 3.8%) / Forming.", "2–3"],
        ["Double Top (DB Top)", "Bearish", "Mirror of DB Bottom using 2 swing highs. Tags: BD / Near BD (≤ 3.8%) / Forming.", "2–3"],
        ["Bull Flag &amp; Pole", "Bullish", "Prior pole ≥ +7.5% (1D) / +3.2% (1H) over 10/8 bars + tight flag (≤ 50% retrace). Tags: BO / Near BO.", "3"],
        ["Bear Flag &amp; Pole", "Bearish", "Prior drop ≥ −7.5% (1D) / −3.2% (1H) + tight counter-flag (≤ 50% retrace). Tags: BD / Near BD.", "3"],
        ["Morning Star (3-Bar)", "Bullish", "Strong red → small body (≤ 45% of bar 1) → strong green closing ≥ bar-1 midpoint in lower half of range.", "3"],
        ["Evening Star (3-Bar)", "Bearish", "Strong green → small body (≤ 45% of bar 1) → strong red closing ≤ bar-1 midpoint in upper half of range.", "3"],
        ["Bottom Hammer", "Bullish", "Lower wick ≥ 2.0× body, upper wick ≤ 0.65× body, closing in lower 48% of 18-bar range.", "1–2"],
        ["Top Hammer (Shooting Star)", "Bearish", "Upper wick ≥ 2.0× body, lower wick ≤ 0.65× body, closing in upper 48% of 18-bar range.", "1–2"],
        ["Bull / Bear Engulfing", "Bull / Bear", "Body completely engulfs opposite prior body (≥ 1.05× larger) on latest or prior bar.", "1–2"],
        ["Inside Bar Coil", "Either", "Latest High &lt; prior High AND latest Low &gt; prior Low (compression near top = Bull, near bottom = Bear).", "1"],
        ["60D BO / BD &amp; Near BO/BD", "Bull / Bear", "Fresh close past 60D High/Low or within 3.8% of 60D High/Low on Daily chart.", "2"],
    ], [42 * mm, 17 * mm, 108 * mm, 11 * mm], st, header_bg=TEAL))
    story.append(Paragraph(
        "<b>Bonus Points &amp; Risk Plan:</b> Adds +1 each for aligned Up/Down Volume (≥ 1.25× / ≤ 0.80×), RS20 (≥ +1.5% / ≤ −1.5%), "
        "and price vs EMA20. Swing SL clamped <b>2.5%–7%</b>; TP1 = 1.5R; TP2 = max(52W High, 2.5R) or min(52W Low, 2.5R).",
        st["body"],
    ))

    story.append(PageBreak())

    # ── PAGE 5: TAB 5 WEEKLY/MONTHLY + TAB 6 FIB 61-78 ───────────────────────
    story.append(_section_banner("TAB 5 OF 7  ·  htf_bo_scanner.py", "Weekly / Monthly BO-BD (1W / 1M)", "Multi-Month Institutional Breakouts &amp; Breakdowns  ·  ATH, 12M/6M, 52W/26W  ·  Top 10 UP / DOWN", colors.HexColor("#9D174D")))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        "Finds major structural winners and losers using <b>3 years of Weekly (1W)</b> and <b>10 years of Monthly (1M)</b> candles. "
        "Ideal for portfolio rotation, multi-month positional carry, and avoiding weak stocks breaking multi-year floors.",
        st["body"],
    ))
    story.append(_styled_table([
        ["Signal Tag", "Timeframe / Reference", "Points", "Meaning"],
        ["ATH BO / Near ATH", "10Y Monthly All-Time High (≤ +12% BO / −5% Near)", "+3 / +2", "Blue-sky price discovery (zero overhead supply)."],
        ["12M BO / Near 12M BO", "Prior 12-Month High (≤ +10% BO / −5% Near)", "+3 / +2", "Major yearly resistance broken or coiling below it."],
        ["6M BO / Near 6M BO", "Prior 6-Month High (≤ +8% BO / −4.5% Near)", "+2 / +1", "Half-year regime expansion upward."],
        ["52W / 26W BO (or Near)", "Weekly 52W / 26W High", "+2 / +1", "Weekly closing confirmation / pre-breakout tight base."],
        ["12M / 6M / 52W / 26W BD", "Mirror lows (Monthly &amp; Weekly)", "+1 to +3", "Structural multi-month floor lost — heavy downside risk."],
        ["Trend / Coil / Vol / RS3M", "W-EMA20 vs 50, 4W Range ≤ 10%, RVOL ≥ 1.15–1.2×, RS3M ±4%", "+1 each", "Confirms sustained institutional backing."],
    ], [38 * mm, 66 * mm, 16 * mm, 58 * mm], st, header_bg=colors.HexColor("#BE185D")))
    story.append(Paragraph(
        "<b>Tier Split &amp; Risk:</b> Tier 1 shows <b>Top 10 High-Probability BO UP</b> &amp; <b>Top 10 BD DOWN</b> (Score ≥ 5/10). "
        "Tier 2 shows separate Other UP &amp; Other DOWN tables. Multi-month SL uses 6-week swing low/high or W-EMA20 (clamped <b>4%–12%</b>), TP1 = 1.5R, TP2 = 2.5R.",
        st["body"],
    ))

    story.append(Spacer(1, 7 * mm))
    story.append(_section_banner("TAB 6 OF 7  ·  fib_scanner.py  +  notify_sync.py", "Fib 61-78 Golden Pocket (1H / 1D)", "61.8%-78.6% Retracement + Candlesticks + BO/BD Ready  ·  Google Sheet Sync &amp; Telegram Bot Alerts", colors.HexColor("#92400E")))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        "Identifies high-R:R pullbacks into the institutional <b>61.8%–78.6% Fibonacci Golden Pocket</b> on both <b>1D</b> and <b>1H</b>, "
        "paired with reversal candlestick patterns (Hammer, Engulfing, Morning/Evening Star, Inside Bar) and BO/BD trigger levels. "
        "Each card renders an <b>amber zone bar</b> visually pinning the current retracement % inside the 61.8%–78.6% window.",
        st["body"],
    ))
    story.append(_styled_table([
        ["Direction", "Impulse Leg Requirement", "Exact Fib Formulas", "Status Bands"],
        ["BUY (UP / BO)", "Swing Low → Swing High<br/>≥ 7.5% (1D) or ≥ 2.5% (1H)", "Fib 61.8% = High − 0.618 × (High − Low)<br/>Fib 78.6% = High − 0.786 × (High − Low)<br/>Fib 38.2% = High − 0.382 × (High − Low)", "<b>IN 61.8–78.6:</b> 61.8% ≤ ret ≤ 78.6%<br/><b>NEAR:</b> 55%–61.8% or 78.6%–84%"],
        ["SELL (DOWN / BD)", "Swing High → Swing Low<br/>≥ 7.5% (1D) or ≥ 2.5% (1H)", "Fib 61.8% = Low + 0.618 × (High − Low)<br/>Fib 78.6% = Low + 0.786 × (High − Low)<br/>Fib 38.2% = Low + 0.382 × (High − Low)", "<b>IN 61.8–78.6:</b> 61.8% ≤ ret ≤ 78.6%<br/><b>NEAR:</b> 55%–61.8% or 78.6%–84%"],
    ], [28 * mm, 42 * mm, 62 * mm, 46 * mm], st, header_bg=colors.HexColor("#B45309")))
    story.append(Paragraph(
        "<b>Scoring (0–10):</b> In Golden Pocket (+3) or Near (+2) · Candlestick reversal confluence (up to +3) · "
        "<b>BO/BD Ready</b> (close near/past prior bar high/low in direction, +2; within 1.5%, +1) · Aligned Up/Down Volume (+1) · Aligned RS20 (+1).<br/>"
        "<b>Invalidation &amp; Targets:</b> SL sits just beyond <b>Fib 78.6%</b> / 3-bar extreme (clamped <b>1.5%–7.5%</b>). "
        "TP1 = <b>Fib 38.2%</b> (or 1.5R), TP2 = <b>0% Swing High/Low</b> (or 2.5R). Filter toggle switches <b>All (1D+1H)</b> / <b>1D only</b> / <b>1H only</b>.",
        st["body"],
    ))
    story.append(Spacer(1, 2 * mm))
    story.append(_styled_table([
        ["Integration", "Status &amp; Config", "What It Does"],
        ["Google Sheet Sync Button", "Supports <b>Apps Script Webhook</b> (<code>GOOGLE_SHEET_WEBHOOK_URL</code>) OR <b>Service Account JSON</b> (<code>GOOGLE_SHEET_URL</code> + <code>GOOGLE_SHEET_CREDS_PATH</code>). Live Sheet already created: <b>NSE Fib 61.8-78.6 Dashboard</b> (ID: <code>1F3VJMaBFe1RnStciGCKeJPS3kntBhj9eFuoE-PP4GR8</code>, tab <code>Fib_61_78</code>).", "Exports all High-Prob UP/DOWN &amp; Other Watchlists (19 columns: Timestamp, Tier, Side, Symbol, Sector, TF, Score, Status, Ret%, Fib61.8, Fib78.6, LTP, Trigger, Candles, SL, TP1, TP2, R:R, Reason)."],
        ["Telegram Alert Button", "Reads <code>TELEGRAM_BOT_TOKEN</code> &amp; <code>TELEGRAM_CHAT_ID</code> from local <code>.env</code> / Streamlit Secrets (already detected as <b>Ready</b>).", "Posts formatted Markdown summary of Top High-Prob UP/DOWN setups with trigger, SL, TP2 &amp; R:R. Deduplication cache (<code>fib_alert_cache.json</code>) prevents duplicate spam."],
    ], [42 * mm, 72 * mm, 64 * mm], st, header_bg=NAVY_LIGHT))

    story.append(PageBreak())

    # ── PAGE 6: TAB 7 COMMODITY + WORKFLOW + FILE MAP ────────────────────────
    story.append(_section_banner("TAB 7 OF 7  ·  commodity_scanner.py", "Commodity (1H - Gold, Silver, Crude, NG)", "MACD(12,26,9) Divergence + 20H BO/BD + 1H Chart &amp; Candlestick Patterns  ·  Global Benchmarks + MCX Ref", colors.HexColor("#7C2D12")))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        "Tracks the 4 major commodities on the <b>1H</b> timeframe using global COMEX / NYMEX futures benchmarks (free yfinance, 60-day history). "
        "Each card displays both the global futures symbol and its matching <b>MCX TradingView reference</b> for Indian traders.",
        st["body"],
    ))
    story.append(_styled_table([
        ["Commodity", "yfinance Ticker", "Global TV Symbol", "MCX Reference", "Price Unit"],
        ["Gold", "GC=F", "COMEX:GC1!", "MCX:GOLD1!", "USD / oz"],
        ["Silver", "SI=F", "COMEX:SI1!", "MCX:SILVER1!", "USD / oz"],
        ["Crude Oil (WTI)", "CL=F", "NYMEX:CL1!", "MCX:CRUDEOIL1!", "USD / bbl"],
        ["Natural Gas", "NG=F", "NYMEX:NG1!", "MCX:NATURALGAS1!", "USD / MMBtu"],
    ], [36 * mm, 28 * mm, 38 * mm, 44 * mm, 32 * mm], st, header_bg=colors.HexColor("#9A3412")))
    story.append(Paragraph(
        "<b>1) MACD (12, 26, 9) Divergence + 20H BO/BD:</b> Compares the latest 2 confirmed 1H swing lows/highs (left=right=3, ≥ 5 bars apart). "
        "<b>Bullish Div</b> = Price lower/equal low while MACD or histogram makes a higher low (+3 pts). "
        "<b>Bearish Div</b> = Price higher/equal high while MACD or histogram makes a lower high (+3 pts). "
        "Fresh MACD signal-line cross adds +1 pt. Paired with <b>20H BO+ / BD-</b> status: FRESH BO↑/BD↓ (+2), NEAR BO↑/BD↓ within 1.5% (+1).<br/>"
        "<b>2) 1H Chart &amp; Candlestick Patterns:</b> Reuses Tab 4's exact detectors (DB Bottom/Top, Flag-Pole, Hammers, Stars, Engulfing, Inside Bar; up to +3 pts) plus EMA20 alignment (+1). "
        "<b>Risk Plan:</b> SL = max(1.4 × ATR14, 0.6% of price), TP1 = 1.5R, TP2 = 2.5R (1:2.50). <i>Always confirm exact INR execution prices on MCX due to USD/INR &amp; MCX basis.</i>",
        st["body"],
    ))

    story.append(Spacer(1, 1.5 * mm))
    story.append(Paragraph("2. Recommended Daily Trading Routine (IST)", st["h1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=ACCENT, spaceAfter=3))
    story.append(_styled_table([
        ["Time (IST)", "What to Do", "Tabs to Check"],
        ["09:00 – 09:15", "Pre-market check: refresh Fyers daily token if using Fyers locally. Review bias, PDH/PDL, and overnight global commodity moves.", "Tab 1 (Intraday) · Tab 7 (Commodity)"],
        ["09:15 – 09:30", "Observe Opening Range only — do NOT chase opening spike candles. Note gaps &amp; sector leaders vs NIFTY.", "Tab 1 (Intraday)"],
        ["09:30 – 11:30", "Prime morning window: take ≥ 7/10 setups after 5m Sweep → MSS → FVG pullback. Auto-refresh runs every 5 min.", "Tab 1 (Intraday) · Tab 6 (1H Fib)"],
        ["11:30 – 13:15", "Mid-day chop caution: skip low-R:R range trades; review swing/pattern alerts calmly instead.", "Tab 2 (Swing) · Tab 4 (Patterns)"],
        ["13:15 – 14:45", "Prime afternoon window: European flow &amp; fresh intraday continuations / reversals.", "Tab 1 (Intraday) · Tab 7 (Commodity)"],
        ["15:10 – 15:30", "Square off intraday MIS positions before broker auto-square-off.", "Tab 1"],
        ["16:00+ (Post-Close)", "Auto-refresh switches to Manual. Run EOD scans, sync Fib 61–78 to Google Sheet &amp; Telegram, plan next day / monthly rollovers.", "Tab 3 · Tab 4 · Tab 5 · Tab 6"],
    ], [28 * mm, 102 * mm, 48 * mm], st))

    story.append(Spacer(1, 1.5 * mm))
    story.append(Paragraph("3. Complete Workspace File Map &amp; Security Rules", st["h1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=ACCENT, spaceAfter=3))
    story.append(_styled_table([
        ["File / Folder", "Purpose", "Tracked in Git?"],
        ["streamlit_app.py", "Main unified 7-tab dashboard UI (local :8501 + Streamlit Cloud).", "Yes"],
        ["nse_ms_scanner.py", "Tab 1 Intraday 5m/15m market structure engine + HTML renderer.", "Yes"],
        ["positional_scanner.py", "Tab 2 1H/1D equity positional swing scanner (with FYERS 429 retry).", "Yes"],
        ["nifty100_breakout_scanner.py", "Tab 3 NIFTY 100 / Next 50 monthly coil, breakout &amp; reversal scanner.", "Yes"],
        ["pattern_scanner.py", "Tab 4 1D/1H candlestick &amp; chart pattern detector (shared by Tabs 6–7).", "Yes"],
        ["htf_bo_scanner.py", "Tab 5 Weekly/Monthly ATH/12M/6M/52W/26W BO-BD scanner.", "Yes"],
        ["fib_scanner.py", "Tab 6 Fibonacci 61.8%–78.6% Golden Pocket scanner (1H/1D).", "Yes"],
        ["commodity_scanner.py", "Tab 7 Gold, Silver, Crude, NG 1H MACD divergence &amp; pattern scanner.", "Yes"],
        ["notify_sync.py", "Google Sheets (Webhook / Service Account) + Telegram Bot alerts.", "Yes"],
        ["fyers_provider.py", "FYERS API v3 OAuth + optional TOTP auto-login &amp; candle fetcher.", "Yes"],
        ["nse_market_structure_5m_15m.pine", "Companion TradingView Pine Script v6 non-repainting strategy.", "Yes"],
        ["nse_live_dashboard.py", "Legacy Flask local backup server (port 8787, Tabs 1–5 + Fyers OAuth).", "Yes"],
        ["requirements.txt / .streamlit/config.toml", "Streamlit Cloud dependencies &amp; dark theme configuration.", "Yes"],
        [".env / fyers_token.json / *.session", "Private API keys, daily Fyers token, Telegram session.", "<b>NO (Gitignored)</b>"],
        ["google_service_account.json / fib_alert_cache.json", "Private Google Service Account JSON &amp; Telegram dedup cache.", "<b>NO (Gitignored)</b>"],
        ["telegram_forwarder/", "Private Telethon Chat A → Group B auto-forwarder + 6/6 unit tests.", "<b>NO (Private)</b>"],
    ], [60 * mm, 92 * mm, 26 * mm], st))

    story.append(Spacer(1, 1.5 * mm))
    story.append(_callout(
        "<b>Security &amp; Disclaimer:</b> Never paste API keys, Secret IDs, TOTP secrets, PINs, or bot tokens into chat or commit them to GitHub. "
        "Keep credentials strictly inside local <b>.env</b> or <b>Streamlit Cloud → App Settings → Secrets</b>. "
        "All scanners and alerts in this workspace are <b>educational &amp; market-tracking tools only</b> — not SEBI-registered investment advice. "
        "Always confirm live prices, lot sizes, liquidity, margins, and corporate events on TradingView or your broker terminal before trading.",
        st, bg=RED_BG, border_c=colors.HexColor("#EF4444"),
    ))

    story.append(Spacer(1, 1 * mm))
    story.append(Paragraph(
        f"<i>Generated {now_str} · c:\\Tradingview-2027 · Delisted/renamed yfinance ticker LTIM (and occasionally ICICIPRULI) are skipped cleanly.</i>",
        st["small"],
    ))

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return PDF_OUT


if __name__ == "__main__":
    out = build_pdf()
    print(f"PDF_CREATED={out} SIZE_BYTES={out.stat().st_size}")
