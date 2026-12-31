@echo off
setlocal
pushd "%~dp0"
if /i "%~1"=="codex" goto codex
wsl.exe -d AutorunDev -u autorun --exec bash ./pc.sh %*
set "result=%errorlevel%"
goto done
:codex
powershell.exe -NoProfile -File "%~dp0codex.ps1"
set "result=%errorlevel%"
:done
popd
exit /b %result%
