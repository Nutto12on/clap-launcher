@echo off
rem Remove Clap Launcher from the Windows startup (login) list.
setlocal
cd /d "%~dp0"
chcp 65001 >nul
python "%~dp0clap_launcher.py" --remove-startup
echo.
pause
