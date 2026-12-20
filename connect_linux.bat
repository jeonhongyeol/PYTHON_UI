@echo off
setlocal
cd /d "%~dp0" || exit /b 1
python -X utf8 "%~dp0connect_linux.py"
if errorlevel 1 pause
