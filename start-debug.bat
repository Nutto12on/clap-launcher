@echo off
rem Clap Launcher - console + live level meter (use this to tune sensitivity).
setlocal
cd /d "%~dp0"
chcp 65001 >nul
where python >nul 2>nul
if errorlevel 1 (
    echo Python not found in PATH. Run setup.bat first.
    pause
    exit /b 1
)
python "%~dp0clap_launcher.py" --monitor %*
echo.
pause
