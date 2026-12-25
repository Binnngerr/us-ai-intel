@echo off
chcp 65001 >nul
cd /d "%~dp0"
".\.venv\Scripts\python.exe" "src\win_tools.py" autostart-off
timeout /t 2 /nobreak >nul
exit /b 0
