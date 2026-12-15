@echo off
rem Called by install, start and build. Return PY and PATH to the caller.
set "PYTHONUTF8=1"
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONNOUSERSITE=1"
if defined CONDA_PREFIX goto conda
set "PY=%~dp0.venv314\Scripts\python.exe"
if exist "%PY%" goto check
if /I "%~1"=="start" goto missing
where py.exe >nul 2>&1
if errorlevel 1 goto frompath
py -3.14 -c "import sys; sys.exit(sys.version_info[:2] != (3,14) or sys.version_info.micro < 3 or sys.maxsize <= 2**32)" >nul 2>&1
if errorlevel 1 goto frompath
py -3.14 -m venv "%~dp0.venv314" || exit /b 1
goto check
:frompath
python -c "import sys; sys.exit(sys.version_info[:2] != (3,14) or sys.version_info.micro < 3 or sys.maxsize <= 2**32)" || goto missing
python -m venv "%~dp0.venv314" || exit /b 1
goto check
:conda
set "PY=%CONDA_PREFIX%\python.exe"
set "PATH=%CONDA_PREFIX%;%CONDA_PREFIX%\Library\bin;%CONDA_PREFIX%\Scripts;%PATH%"
:check
if not exist "%PY%" goto missing
for %%I in ("%PY%") do set "PATH=%%~dpI;%PATH%"
"%PY%" -X utf8 "%~dp0script\windows_check.py" || exit /b 1
exit /b 0
:missing
echo Activate your Python 3.14.3 x64 environment in Anaconda Prompt, then run install_windows.bat.
exit /b 1
