@echo off
setlocal EnableExtensions

set "SCRIPT_DIR=%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%tools\Start-Shujucaiji.ps1"
if errorlevel 1 (
    echo.
    echo The platform launcher reported an error. Please review the message above.
    pause
)
