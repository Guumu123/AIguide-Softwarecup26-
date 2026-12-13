@echo off
setlocal EnableExtensions EnableDelayedExpansion
rem One-click launcher for the SQLite demo (demo_db.ps1).
rem Runs on a read-only temp copy; the live guide.db is never modified.
rem Usage: double-click, or run "open-db-demo.cmd full" for the 12-step version.

set "ROOT=%~dp0"
set "PS1=%ROOT%scenic-guide\backend\scripts\demo_db.ps1"
set "VENV=%ROOT%scenic-guide\backend\.venv\Scripts\python.exe"
set "MODE=-Fast"

if /I "%~1"=="full" set "MODE="
if /I "%~1"=="fast" set "MODE=-Fast"

if not exist "%PS1%" goto no_script
if not exist "%VENV%" goto no_venv

if not "%~1"=="" goto run
echo.
echo   Press F for FULL demo (12 steps), or wait 5 seconds for FAST (9 steps).
choice /c FQ /n /t 5 /d Q >nul 2>nul
if errorlevel 2 goto fast
set "MODE="
echo   Mode: FULL (12 steps)
goto run
:fast
set "MODE=-Fast"
echo   Mode: FAST (9 steps)

:run
echo.
echo ================================================================
echo   Database demo - SQLite tables, keys, constraints, integrity
echo   Working on a temp copy. The live guide.db stays untouched.
echo ================================================================
echo.

where pwsh.exe >nul 2>nul
if !errorlevel!==0 (
    pwsh.exe -NoProfile -ExecutionPolicy Bypass -File "%PS1%" %MODE%
) else (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%PS1%" %MODE%
)
set "RC=!errorlevel!"

echo.
if "!RC!"=="0" (
    echo   [OK] demo finished, exit code 0
) else (
    echo   [FAILED] exit code !RC!
    echo   Check that scenic-guide\backend\.venv is present and guide.db exists.
)
echo.
pause
exit /b 0

:no_script
echo.
echo   [ERROR] demo_db.ps1 not found:
echo   %PS1%
echo.
pause
exit /b 2

:no_venv
echo.
echo   [ERROR] backend virtualenv not found:
echo   %VENV%
echo   Create it first, e.g.  cd scenic-guide\backend  ^&^&  python -m venv .venv
echo.
pause
exit /b 3
