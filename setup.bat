@echo off
rem Clap Launcher - one-time setup: check Python and the required packages.
setlocal
cd /d "%~dp0"
echo === Clap Launcher setup ===

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not in PATH. Install Python 3.10 or newer first.
    pause
    exit /b 1
)

python -c "import numpy, sounddevice" >nul 2>nul
if errorlevel 1 (
    echo Installing numpy, sounddevice and pywin32 ...
    python -m pip install --upgrade numpy sounddevice pywin32
    if errorlevel 1 (
        echo [ERROR] pip install failed. Check your internet connection.
        pause
        exit /b 1
    )
)

python -c "import numpy, sounddevice, win32api; print('OK: numpy', numpy.__version__, '| sounddevice', sounddevice.__version__)"
if errorlevel 1 (
    echo [ERROR] pywin32 is missing. Run: python -m pip install pywin32
    pause
    exit /b 1
)

echo.
echo Done. Next:
echo   1. check.bat        - one-click test that apps can open
echo   2. start-debug.bat  - clap and watch the level meter
echo   3. start.bat        - run quietly in the background
echo   4. stop.bat         - stop it
echo.
pause
