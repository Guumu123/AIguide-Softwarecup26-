@echo off
setlocal
set "ROOT=%~dp0"
where pwsh.exe >nul 2>nul
if %errorlevel%==0 (
    start "" pwsh.exe -NoProfile -STA -WindowStyle Hidden -File "%ROOT%tools\source-nav\Show-SourceNavigator.ps1"
) else (
    start "" powershell.exe -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File "%ROOT%tools\source-nav\Show-SourceNavigator.ps1"
)
endlocal
