@echo off
:: ============================================================
:: ERA Blog Scheduler — Register as Windows Scheduled Task
:: Run this ONCE as Administrator to register both daily tasks.
:: After registration, the tasks run automatically even if this
:: window is closed.
:: ============================================================
setlocal

set PYTHON=python
set SCRIPT_DIR=%~dp0
set SCRIPT=%SCRIPT_DIR%blog_agent.py

:: Task names
set TASK_AM=ERA_Blog_10AM
set TASK_PM=ERA_Blog_5PM

echo Registering Windows Scheduled Tasks...
echo.

:: Delete old tasks if they exist
schtasks /delete /tn "%TASK_AM%" /f 2>nul
schtasks /delete /tn "%TASK_PM%" /f 2>nul

:: 10:00 AM IST
schtasks /create /tn "%TASK_AM%" ^
  /tr "\"%PYTHON%\" \"%SCRIPT%\"" ^
  /sc daily /st 10:00 ^
  /ru "%USERNAME%" ^
  /rl highest ^
  /f
if errorlevel 1 (
    echo [ERROR] Failed to create 10AM task.
) else (
    echo [OK] Registered: %TASK_AM% — runs daily at 10:00 AM
)

:: 5:00 PM IST
schtasks /create /tn "%TASK_PM%" ^
  /tr "\"%PYTHON%\" \"%SCRIPT%\"" ^
  /sc daily /st 17:00 ^
  /ru "%USERNAME%" ^
  /rl highest ^
  /f
if errorlevel 1 (
    echo [ERROR] Failed to create 5PM task.
) else (
    echo [OK] Registered: %TASK_PM% — runs daily at 05:00 PM
)

echo.
echo Done. Use Task Scheduler (taskschd.msc) to verify.
pause
