@echo off
cd /d "%~dp0"
title Photo Curator
set HF_HUB_DISABLE_SYMLINKS_WARNING=1
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m photocurator %*
if errorlevel 1 pause
