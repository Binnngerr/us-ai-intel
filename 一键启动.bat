@echo off
chcp 65001 >nul
cd /d "%~dp0"
netstat -ano | findstr ":8765 " | findstr "LISTENING" >nul 2>&1
if errorlevel 1 (
    start "" ".\.venv\Scripts\pythonw.exe" "src\silent_launch.py"
    timeout /t 2 /nobreak >nul
)
start "" "http://127.0.0.1:8765"
exit /b 0
