@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONNOUSERSITE=1"
set "PATH=D:\conda_env;D:\conda_env\Library\bin;D:\conda_env\Scripts;%PATH%"
echo Checking D:\conda_env\python.exe
if not exist "D:\conda_env\python.exe" goto absent
"D:\conda_env\python.exe" -X utf8 -c "import sys; print('Python:',sys.executable,sys.version.split()[0],str(64 if sys.maxsize>2**32 else 32)+' bit',flush=True); import sqlite3; print('SQLite:',sqlite3.sqlite_version); print('Compatible' if ((3,13,5)<=sys.version_info[:3]<(3,14,0) or (3,14,3)<=sys.version_info[:3]<(3,15,0)) and sys.maxsize>2**32 else 'Requires Python 3.13.5+ (3.13) or 3.14.3+ (3.14), 64 bit')"
goto paths
:absent
echo File not found.
:paths
echo Python locations:
where python.exe
if defined CONDA_PREFIX echo Active environment: "%CONDA_PREFIX%"
if exist "%USERPROFILE%\.conda\environments.txt" type "%USERPROFILE%\.conda\environments.txt"
pause
