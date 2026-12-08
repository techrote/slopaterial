@echo off
setlocal DisableDelayedExpansion
if not exist "%~dp0gallery\index.html" (
    echo The material browser is missing. Extract the complete Slopaterial archive first.
    pause
    exit /b 1
)
start "" "%~dp0gallery\index.html"
exit /b %errorlevel%

