@echo off
rem Clap Launcher - stop the background instance started by start.bat.
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$p = Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' or Name='python.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match 'clap_launcher\.py' }; if ($p) { $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }; Write-Host 'Stopped Clap Launcher.' } else { Write-Host 'Clap Launcher is not running.' }"
timeout /t 2 >nul
