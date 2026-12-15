@echo off
rem ORBITAL launcher - double-click to start. Close this window (or Ctrl+C) to stop safely.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
pause
