@echo off
REM TraceLayer one-click start for Windows. First run creates .venv and installs requirements.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 ( echo Python 3.11+ is required: https://www.python.org/downloads/ & pause & exit /b 1 )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 ( echo Installing requirements failed. & pause & exit /b 1 )
)
".venv\Scripts\python.exe" run.py %*
pause
