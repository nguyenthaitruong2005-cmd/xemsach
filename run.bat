@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Chua cai dat. Chay: powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
  pause & exit /b 1
)
.venv\Scripts\pythonw.exe -m app
