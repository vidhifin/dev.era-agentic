@echo off
setlocal

cd /d "%~dp0"
set LOG_DIR=logs
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

echo.
echo ====================================================================
echo   ERA Blog Scheduler — 10:00 AM + 5:00 PM IST (runs forever)
echo   Press Ctrl+C to stop.
echo ====================================================================
echo.

python blog_scheduler.py

pause
