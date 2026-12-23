@echo off
rem Double-click: updates, rebuilds and restarts the live simulator, then opens its page. Keep the window open.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run-sim.ps1" -Update -Restart -Phone %* & if errorlevel 1 pause
