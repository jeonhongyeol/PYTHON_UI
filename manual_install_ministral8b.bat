@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "PYNOTE_AUTO_DOWNLOAD=0"
set "PYNOTE_LOCAL_URL="
set "PYNOTE_LOCAL_MODEL=phi4-mini"
call "%~dp0windows_python.bat" offline || goto failed
"%PY%" -X utf8 manual_install.py --ministral8b --start
if errorlevel 1 goto failed
exit /b 0
:failed
echo Offline Ministral installation failed. Check file names, SHA-256 and RAM.
pause
exit /b 1
