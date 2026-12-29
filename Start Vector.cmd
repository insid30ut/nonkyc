@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -c "import fastapi,uvicorn,websockets,httpx,keyring,windows_toasts" 2>nul
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto failed
)
if not exist "web\dist\index.html" (
  pushd web
  call npm.cmd ci
  if errorlevel 1 goto failed
  call npm.cmd run build
  if errorlevel 1 goto failed
  popd
)
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto failed
exit /b 0
:failed
echo Vector could not start. Check the messages above and close any other Vector engine.
pause
exit /b 1
