@echo off
cd /d "%~dp0\.."
if exist "dist\CreatorFill\CreatorFill.exe" (
  start "" "dist\CreatorFill\CreatorFill.exe"
  exit /b
)
if not exist ".venv-win\Scripts\pythonw.exe" (
  echo Run scripts\build_windows.cmd once first.
  pause
  exit /b 1
)
start "" ".venv-win\Scripts\pythonw.exe" main.py
