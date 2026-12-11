@echo off
rem Clap Launcher - run silently in the background (no console window).
setlocal
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
    echo Python not found in PATH. Run setup.bat first.
    pause
    exit /b 1
)
start "" pythonw "%~dp0clap_launcher.py" --quiet
exit /b 0
