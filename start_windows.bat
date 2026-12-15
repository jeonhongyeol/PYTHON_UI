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
if exist ".venv\Scripts\python.exe" (
  set "PATH=%CD%\.venv\Scripts;%PATH%"
  .venv\Scripts\python.exe -X utf8 script\server.py --root "%ROOT%" --output "%OUT%" --browser
  pause
  exit /b
)
where py >nul 2>&1
if errorlevel 1 (
  python -X utf8 script\server.py --root "%ROOT%" --output "%OUT%" --browser
) else (
  py -3 -X utf8 script\server.py --root "%ROOT%" --output "%OUT%" --browser
)
pause
