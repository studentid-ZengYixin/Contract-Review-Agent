@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\stop_local.ps1" %*
timeout /t 3 /nobreak >nul
