@echo off
title NSE 5m/15m Market Structure Scanner
cd /d "c:\Tradingview-2027"
"C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe" "c:\Tradingview-2027\nse_ms_scanner.py"
if %ERRORLEVEL% EQU 0 (
    start "" "c:\Tradingview-2027\nse_ms_dashboard.html"
) else (
    echo.
    echo Scanner encountered an error. Check the output above.
    pause
)
