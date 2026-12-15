@echo off
setlocal
cd /d "%~dp0"
if not exist "source" mkdir "source"
set "ROOT=source"
set "OUT=craweld"
if exist "D:\das\" (
  set "ROOT=D:\das"
  set "OUT=D:\pynote-craweld"
)
set "PYNOTE_AUTO_DOWNLOAD=0"
set "PYNOTE_LOCAL_URL="
set "PYNOTE_LOCAL_MODEL=phi4-mini"
if /I "%~1"=="ollama" set "PYNOTE_LOCAL_URL=http://127.0.0.1:11434/api/chat"
echo PyNote - offline mode. Phi loads on demand.
call "%~dp0windows_python.bat" start
if errorlevel 1 goto failed
"%PY%" -X utf8 script\server.py --root "%ROOT%" --output "%OUT%" --browser
if errorlevel 1 goto failed
pause
exit /b 0
:failed
echo Check the active Anaconda environment and run install_windows.bat if needed.
pause
exit /b 1
