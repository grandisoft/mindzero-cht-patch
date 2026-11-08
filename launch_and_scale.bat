@echo off
chcp 65001 >nul
set "PY=C:\Users\wknet\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
cd /d "%~dp0.."
echo Launching MIND.exe ...
start "" "MIND.exe"
cd /d "%~dp0"
"%PY%" tools\mzscale.py run
echo.
echo Scaling stopped.
pause
