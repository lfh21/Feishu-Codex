@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto failed
)
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, importlib.util; assert importlib.util.find_spec('lark_oapi')" 2>nul
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
)
".venv\Scripts\python.exe" run.py --open %*
if not errorlevel 1 exit /b
:failed
pause
