@echo off
rem Starts both bots in their own minimized console windows (each with auto-restart).
start "downloader_bot" /min cmd /k call "%~dp0run_downloader.bat"
start "publisher_bot" /min cmd /k call "%~dp0run_publisher.bat"
echo Both bots started in minimized windows. Close those windows to stop them.
