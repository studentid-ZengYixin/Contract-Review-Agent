@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\stop_docker.ps1" %*
if errorlevel 1 (
  pause
) else (
  timeout /t 3 /nobreak >nul
)
