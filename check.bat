@echo off
rem Diagnose "why does the app not open?" - runs two independent tests.
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo   Clap Launcher - launch check
echo ============================================
echo.

if not exist "%~dp0logs" mkdir "%~dp0logs"

taskkill /f /im CalculatorApp.exe >nul 2>&1
echo [1/3] Windows shell can open Calculator:
start "" calc.exe
timeout /t 5 >nul
tasklist /fi "imagename eq CalculatorApp.exe" 2>nul | find /i "CalculatorApp" >nul
if errorlevel 1 (echo       FAIL - Windows itself cannot open Calculator) else (echo       OK - Calculator opened)
echo.

taskkill /f /im CalculatorApp.exe >nul 2>&1
timeout /t 1 >nul
echo [2/3] Python can open Calculator:
python -c "import os; os.startfile('calc.exe')" 2>nul
timeout /t 5 >nul
tasklist /fi "imagename eq CalculatorApp.exe" 2>nul | find /i "CalculatorApp" >nul
if errorlevel 1 (echo       FAIL - Python cannot open Calculator) else (echo       OK - Calculator opened)
echo.

echo [3/3] Python environment:
python -c "import ctypes,sys; print('      exe     :', sys.executable); print('      elevated:', bool(ctypes.windll.shell32.IsUserAnAdmin()))" 2>nul
echo.
echo ============================================
echo   Done. Please report the 2 results above.
echo ============================================
pause
