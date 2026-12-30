@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
where python.exe >nul 2>nul
if errorlevel 1 (
    py -3 -B server.py --open
) else (
    python -B server.py --open
)
if errorlevel 1 pause
endlocal
