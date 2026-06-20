@echo off
setlocal EnableExtensions

set "SCRIPT_DIR=%~dp0"
start "" powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%SCRIPT_DIR%tools\Shujucaiji-Tray.ps1"
