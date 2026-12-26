@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\start_docker.ps1" %*
if errorlevel 1 (
  pause
) else (
  echo.
  echo [ContractGuard] Containers are running. Press any key to close this window.
  pause >nul
)
