@echo off
setlocal
cd /d "%~dp0"
set "PATH=%LOCALAPPDATA%\cursor-agent;%PATH%"
set "STATIONCREW_PYTHON=python"
if exist "%~dp0local.cmd" call "%~dp0local.cmd"
if "%~1"=="" (
  "%STATIONCREW_PYTHON%" -m stationcrew shell
) else (
  "%STATIONCREW_PYTHON%" -m stationcrew %*
)
