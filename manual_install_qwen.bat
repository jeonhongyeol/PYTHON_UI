@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "PYNOTE_AUTO_DOWNLOAD=0"
set "PYNOTE_LOCAL_URL="
set "PYNOTE_LOCAL_MODEL=phi4-mini"
call "%~dp0windows_python.bat" offline || goto failed
"%PY%" -X utf8 manual_install.py --qwen --start
if errorlevel 1 goto failed
exit /b 0
:failed
echo Offline Qwen installation failed. Check the downloaded file names and SHA-256.
pause
exit /b 1
