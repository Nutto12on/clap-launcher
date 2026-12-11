@echo off
rem Quick check: run the "2 claps" action right now, without clapping.
setlocal
cd /d "%~dp0"
chcp 65001 >nul
where python >nul 2>nul
if errorlevel 1 (
    echo Python not found in PATH. Run setup.bat first.
    pause
    exit /b 1
)
python "%~dp0clap_launcher.py" --test-action 2
echo.
echo (ถ้าแอปไม่ขึ้น ให้ดูข้อความด้านบนและ log ที่ logs\clap-launcher.log)
pause
