@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-agent.ps1" %*
set "EXIT_CODE=%ERRORLEVEL%"
if %EXIT_CODE% neq 0 (
    echo.
    echo [ERROR] Local AI Agent startup encountered an error ^(exit code %EXIT_CODE%^).
)
exit /b %EXIT_CODE%
