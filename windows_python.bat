@echo off
rem Select a compatible interpreter without changing the user's Conda environment.
set "PYTHONUTF8=1"
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONNOUSERSITE=1"
set "PY="
chcp 65001 >nul
if not exist "%~dp0script\windows_check.py" (
  echo 설치 파일 누락 - ZIP 전체를 압축 해제한 폴더에서 실행하세요.
  exit /b 1
)
set "PYNOTE_SHOW_CHECK=1"
call :candidate "D:\conda_env\python.exe"
if defined PY goto ready
set "PYNOTE_SHOW_CHECK="
if not exist "D:\conda_env\python.exe" echo 기본 경로에 파일이 없습니다. D:\conda_env\python.exe
if /I "%~1"=="check" goto saved
if /I "%~1"=="offline" goto saved
if /I "%PYNOTE_CONFIGURE%"=="1" goto choose
:saved
if not exist ".pynote\python.txt" goto first
set /p "PY="<".pynote\python.txt"
if defined PY goto validate
:first
if /I "%~1"=="check" goto detect
if /I "%~1"=="offline" goto detect
:choose
set "PY="
echo 기존 Anaconda 또는 Python 3.13.5 이상 3.13.x 또는 3.14.3 이상 3.14.x 64비트 환경을 선택하세요.
set /p "PY=python.exe 또는 환경 폴더 경로 [Enter = 자동 검색 후 없으면 설치] : "
if not defined PY goto detect
:validate
set "PY=%PY:"=%"
set "PY=%PY:/=\%"
if "%PY:~1,3%"==":\\" set "PY=%PY:~0,2%%PY:~3%"
if "%PY:~-1%"=="\" set "PY=%PY:~0,-1%"
if not defined PY goto choose
if /I not "%PY:~-10%"=="python.exe" set "PY=%PY%\python.exe"
if not exist "%PY%" if exist "%PY:~0,-10%Scripts\python.exe" set "PY=%PY:~0,-10%Scripts\python.exe"
if not exist "%PY%" goto invalid
for %%I in ("%PY%") do set "PY=%%~fI"
setlocal
for %%I in ("%PY%") do set "PATH=%%~dpI;%%~dpILibrary\bin;%%~dpIScripts;%PATH%"
"%PY%" -X utf8 "%~dp0script\windows_check.py"
if errorlevel 1 goto badversion
endlocal
goto ready
:badversion
endlocal
echo 파일은 있으나 Python 실행 또는 환경 검사에 실패했습니다. 위 진단을 확인하세요.
goto retry_path
:invalid
echo 파일을 찾지 못했습니다. "%PY%"
echo 환경의 실제 python.exe 경로를 입력하거나 Enter로 자동 검색하세요.
:retry_path
if /I "%~1"=="check" goto missing
if /I "%~1"=="offline" goto missing
goto choose
:detect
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
if defined PYNOTE_SHOW_CHECK (
  "%~1" -X utf8 "%~dp0script\windows_check.py"
) else (
  "%~1" -X utf8 "%~dp0script\windows_check.py" >nul 2>&1
)
if errorlevel 1 exit /b 1
endlocal & set "PY=%~1"
exit /b 0

:missing
echo No compatible Python 3.13.5+ or 3.14.3+ x64 found. Check your connection or activate the target Anaconda environment.
exit /b 1
