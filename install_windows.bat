@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3.12 -m venv .venv
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if errorlevel 1 goto failed
if /I "%~1"=="ollama" (
  powershell.exe -NoProfile -File "%~dp0install_allama.ps1"
) else if /I "%~1"=="single" (
  .venv\Scripts\python.exe -X utf8 install_model.py --single
) else (
  .venv\Scripts\python.exe -X utf8 install_model.py
)
if errorlevel 1 goto failed
echo Ready. Run start_windows.bat %~1
pause
exit /b 0
:failed
echo Installation failed. Check Python 3.12 x64 and network.
pause
exit /b 1
