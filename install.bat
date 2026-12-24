@echo off
rem One-click installer; the steps live in build_scripts\install.ps1.
rem Keep this file under 512 bytes: cmd.exe garbles UTF-8 text in longer ones.
chcp 65001 >nul
if not exist "%~dp0build_scripts\install.ps1" (
    echo [ERROR] 請先把 ZIP 完整解壓縮，再執行 install.bat
    pause
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_scripts\install.ps1"
pause
