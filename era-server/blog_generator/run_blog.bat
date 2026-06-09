@echo off
title Automated SEO Blog Generator

:: Logging setup
set LOG_DIR=%~dp0logs
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

:: Build timestamp: YYYYMMDD_HHMM
set DT=%date:~-4,4%%date:~-7,2%%date:~0,2%_%time:~0,2%%time:~3,2%
set DT=%DT: =0%
set LOG_FILE=%LOG_DIR%\blog_%DT%.log

echo ================================================================== > "%LOG_FILE%"
echo  AUTOMATED SEO BLOG GENERATOR >> "%LOG_FILE%"
echo  Started: %date% %time% >> "%LOG_FILE%"
echo ================================================================== >> "%LOG_FILE%"

echo ==================================================================
echo       AUTOMATED SEO BLOG GENERATOR - INITIALIZING
echo ==================================================================
echo.

cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

:: Optional: accept topic as a parameter
set "TOPIC=%~1"
if "%~1"=="" (
    echo No topic provided. Agent will find a trending topic automatically. >> "%LOG_FILE%"
    python seo_blog_agent.py >> "%LOG_FILE%" 2>&1
) else (
    echo Custom topic provided: "%~1" >> "%LOG_FILE%"
    python seo_blog_agent.py "%~1" >> "%LOG_FILE%" 2>&1
)

set EXIT_CODE=%ERRORLEVEL%

:: Show log on screen
type "%LOG_FILE%"

echo. >> "%LOG_FILE%"
if %EXIT_CODE%==0 (
    color 0A
    echo ==================================================================
    echo  SUCCESS: Blog generated.
    echo ==================================================================
) else (
    color 0C
    echo ==================================================================
    echo  FAILED: Exit code: %EXIT_CODE%
    echo  Check log: %LOG_FILE%
    echo ==================================================================
)

echo Finished: %date% %time% >> "%LOG_FILE%"

exit /b %EXIT_CODE%
