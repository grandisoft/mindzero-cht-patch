@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=C:\Users\wknet\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
echo ==========================================================
echo  Mind Zero - Auto Integer Scaling (2x, 1920x1080 fullscreen)
echo  Watching for MIND.exe. Start the game normally (Steam).
echo  Close this window / press Ctrl+C to stop scaling.
echo  Log: MindZero_CN\mzscale.log
echo ==========================================================
echo.
"%PY%" tools\mzscale.py run
echo.
echo Scaling stopped.
pause
