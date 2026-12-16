@echo off
setlocal
cd /d "%~dp0" || exit /b 1
call "%~dp0windows_python.bat" check || exit /b 1
"%PY%" -X utf8 autostart.py check
exit /b %errorlevel%
