@echo off
chcp 65001 >nul
cd /d "%~dp0"
".\.venv\Scripts\python.exe" "src\win_tools.py" firewall
echo.
pause
exit /b 0
