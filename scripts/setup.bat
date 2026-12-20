@echo off
rem One-time setup: create .venv, install dependencies, create .env from the template.
setlocal
cd /d "%~dp0.."

set "PY=python"
where py >nul 2>nul && set "PY=py -3"

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    %PY% -m venv .venv || goto :error
)

".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :error
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :error

if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo Created .env - open it and fill in the bot tokens and PUBLISH_CHAT_ID.
)

if not exist "downloads" mkdir downloads
if not exist "logs" mkdir logs

echo.
echo Setup complete. Next: edit .env, then run scripts\start_all.bat
exit /b 0

:error
echo.
echo Setup FAILED. Make sure Python 3.10+ is installed and on PATH.
exit /b 1
