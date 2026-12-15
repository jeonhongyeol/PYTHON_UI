@echo off
setlocal
cd /d "%~dp0" || exit /b 1
call "%~dp0windows_python.bat" start || exit /b 1
"%PY%" -X utf8 script\windows_check.py --smoke
exit /b %errorlevel%
