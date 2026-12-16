@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "PYNOTE_AUTO_DOWNLOAD=0"
set "PYNOTE_LOCAL_URL="
set "PYNOTE_LOCAL_MODEL=phi4-mini"
set "MODE=%~1"
if not defined MODE set "MODE=offline"
call "%~dp0windows_python.bat" "%MODE%" || goto failed
"%PY%" -X utf8 autostart.py "%MODE%"
if errorlevel 1 goto failed
exit /b 0
:failed
echo PyNote could not start. See the message above and .pynote\startup.log.
pause
exit /b 1
