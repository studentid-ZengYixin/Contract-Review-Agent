@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\start_local.ps1" %*
if errorlevel 1 (
  pause
) else (
  echo.
  echo [ContractGuard] The web service is running in background. Press any key to close this window.
  pause >nul
)
