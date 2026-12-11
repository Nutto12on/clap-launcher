@echo off
rem Clap Launcher - run the unit tests (synthetic audio, no microphone needed).
setlocal
cd /d "%~dp0"
chcp 65001 >nul
python -m unittest discover -s tests -v
echo.
pause
