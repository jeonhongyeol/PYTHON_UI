@echo off
rem Select a compatible interpreter without changing the user's Conda environment.
set "PYTHONUTF8=1"
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONNOUSERSITE=1"
set "PY="
if defined CONDA_PREFIX (
  set "PATH=%CONDA_PREFIX%\Library\bin;%PATH%"
  call :candidate "%CONDA_PREFIX%\python.exe"
)
if defined PY goto ready
call :candidate "%~dp0.venv314\Scripts\python.exe"
if defined PY goto ready
for %%D in ("%USERPROFILE%\anaconda3" "%USERPROFILE%\miniconda3" "%ProgramData%\anaconda3" "%ProgramData%\miniconda3" "%LOCALAPPDATA%\Programs\Python\Python314" "%LOCALAPPDATA%\PyNote\Python314") do if not defined PY call :candidate "%%~D\python.exe"
if defined PY goto ready
if exist "%USERPROFILE%\.conda\environments.txt" for /f "usebackq delims=" %%D in ("%USERPROFILE%\.conda\environments.txt") do if not defined PY call :candidate "%%D\python.exe"
if defined PY goto ready
for /f "delims=" %%I in ('where python.exe 2^>nul ^| findstr /i /v "WindowsApps"') do if not defined PY call :candidate "%%I"
if defined PY goto ready
if /I "%~1"=="check" goto missing
if /I "%~1"=="offline" goto missing
echo Installing verified Python 3.14.3 x64 for this Windows user...
set "PYNOTE_SETUP=%TEMP%\pynote-python-%RANDOM%-%RANDOM%.exe"
"%SystemRoot%\System32\curl.exe" --fail --location --retry 2 --connect-timeout 20 --max-time 300 --output "%PYNOTE_SETUP%" https://www.python.org/ftp/python/3.14.3/python-3.14.3-amd64.exe || goto missing
powershell.exe -NoProfile -NonInteractive -Command "if ((Get-FileHash -LiteralPath $env:PYNOTE_SETUP -Algorithm SHA256).Hash -ne 'B68AD91421AFBBD1A628105199C8C5F6179B21BA799067A8D8C0BBAC3B7DEFB0') { exit 1 }" || goto missing
start "" /wait "%PYNOTE_SETUP%" /quiet /norestart InstallAllUsers=0 Include_launcher=0 Include_pip=1 Include_test=0 AssociateFiles=0 Shortcuts=0 PrependPath=0 TargetDir="%LOCALAPPDATA%\PyNote\Python314"
del /q "%PYNOTE_SETUP%"
call :candidate "%LOCALAPPDATA%\PyNote\Python314\python.exe"
if not defined PY goto missing
:ready
for %%I in ("%PY%") do set "PATH=%%~dpI;%%~dpILibrary\bin;%%~dpIScripts;%PATH%"
"%PY%" -X utf8 "%~dp0script\windows_check.py" || exit /b 1
exit /b 0

:candidate
if not exist "%~1" exit /b 1
setlocal
set "PATH=%~dp1;%~dp1Library\bin;%~dp1Scripts;%PATH%"
"%~1" -X utf8 "%~dp0script\windows_check.py" >nul 2>&1
if errorlevel 1 exit /b 1
endlocal & set "PY=%~1"
exit /b 0

:missing
echo No working Python 3.14.3 x64 found. Check your connection or activate the target Anaconda environment.
exit /b 1
