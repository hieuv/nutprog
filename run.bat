@echo off
REM Run the app on Windows.
setlocal
set "ROOT=%~dp0"

if not exist "%ROOT%.venv\Scripts\python.exe" (
    python -m venv "%ROOT%.venv"
)

"%ROOT%.venv\Scripts\python.exe" "%ROOT%main.py"
