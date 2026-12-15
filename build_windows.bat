@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    py -3.12 -m venv .venv || goto fail
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install -r requirements.txt pyinstaller==6.22.3 || goto fail
set "PYTHONPATH=script"
"%PY%" -m unittest discover -s tests || goto fail
"%PY%" -m PyInstaller --noconfirm --windowed --onedir --name PyNote --paths script --add-data "script/app/knowledge.json:app" --add-data "script/app/guide.json:app" --add-data "script/app/recipes.py:app" --add-data "script/app/workflows.py:app" --add-data "script/das_common.py:." --hidden-import lxml.html script/app/main.py || goto fail
start "" /wait "dist\PyNote\PyNote.exe" --smoke-test
if errorlevel 1 goto fail
echo Ready: dist\PyNote\PyNote.exe
pause
exit /b 0
:fail
echo Build failed. Check Python 3.12 and the messages above.
pause
exit /b 1
