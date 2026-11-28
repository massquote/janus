@echo off
title Janus
cd /d "%~dp0"

rem Use uv from PATH, or from winget's install folder if PATH isn't refreshed yet.
set "UV=uv"
where uv >nul 2>nul || set "UV=%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe"

echo Starting Janus with a log console. Close this window to stop it.
echo.
"%UV%" run janus

echo.
echo Janus stopped.
pause
