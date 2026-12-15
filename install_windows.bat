@echo off
setlocal
cd /d "%~dp0"
call "%~dp0windows_python.bat" install
if errorlevel 1 goto failed
"%PY%" -m pip install -r requirements-dev.txt
if errorlevel 1 goto failed
"%PY%" -X utf8 -c "import bs4, psutil, sqlite3, shutil, sys; sys.exit(0 if shutil.which('ruff') else 'Ruff missing from PATH')"
if errorlevel 1 goto failed
if /I "%~1"=="ollama" (
  powershell.exe -NoProfile -File "%~dp0install_allama.ps1"
) else if /I "%~1"=="single" (
  "%PY%" -X utf8 install_model.py --single
) else (
  "%PY%" -X utf8 install_model.py
)
if errorlevel 1 goto failed
echo Ready. Run start_windows.bat %~1
pause
exit /b 0
:failed
echo Installation failed. Check Python 3.14.3 x64 and network.
pause
exit /b 1
