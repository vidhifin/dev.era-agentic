@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"
set LOG_DIR=logs
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

for /f "tokens=1-3 delims=/ " %%a in ('date /t') do set D=%%c%%b%%a
for /f "tokens=1-2 delims=: " %%a in ('time /t') do set T=%%a%%b
set LOGFILE=%LOG_DIR%\run_%D%_%T%.log

echo.
echo ====================================================================
echo   ERA Blog Agent — Run Once
echo   %DATE% %TIME%
echo ====================================================================
echo.

if "%1"=="" (
    echo [INFO] No topic specified — auto-detecting trending topic...
    python blog_agent.py 2>&1 | tee "%LOGFILE%"
) else (
    echo [INFO] Topic: %*
    python blog_agent.py "%*" 2>&1 | tee "%LOGFILE%"
)

if errorlevel 1 (
    echo.
    echo [FAILED] Blog agent exited with an error. Check %LOGFILE%
    exit /b 1
) else (
    echo.
    echo [SUCCESS] Blog published. Log saved to %LOGFILE%
    exit /b 0
)
