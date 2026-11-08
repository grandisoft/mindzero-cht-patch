@echo off
chcp 65001 >nul
echo Stopping the background scaler ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*mzscale.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo Done.
timeout /t 2 >nul
