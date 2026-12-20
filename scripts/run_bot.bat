@echo off
rem Usage: run_bot.bat downloader_bot|publisher_bot
rem Runs the bot and restarts it 10 s after any crash. Exit code 2 = bad .env, no restart.
setlocal
if "%~1"=="" (
    echo Usage: %~nx0 downloader_bot^|publisher_bot
    exit /b 1
)
set "BOT=%~1"
cd /d "%~dp0.."
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"

if not exist ".venv\Scripts\python.exe" (
    echo .venv not found - run scripts\setup.bat first.
    exit /b 2
)
title %BOT%

:loop
echo [%date% %time%] Starting %BOT%
".venv\Scripts\python.exe" -m %BOT%
set "CODE=%ERRORLEVEL%"
if "%CODE%"=="2" (
    echo [%date% %time%] %BOT%: configuration error, fix .env and start again. See logs\.
    exit /b 2
)
echo [%date% %time%] %BOT% exited with code %CODE%, restarting in 10 seconds...
timeout /t 10 /nobreak >nul
goto loop
