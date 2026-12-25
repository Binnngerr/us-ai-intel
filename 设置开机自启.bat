@echo off
chcp 65001 >nul
cd /d "%~dp0"
".\.venv\Scripts\python.exe" "src\win_tools.py" autostart-on
timeout /t 3 /nobreak >nul
exit /b 0
