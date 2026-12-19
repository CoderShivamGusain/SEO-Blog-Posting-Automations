@echo off
setlocal EnableExtensions

title SEO Blog Posting Automation
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo The virtual environment is not set up yet.
    echo.
    echo Run install.bat first, then run this file again.
    pause
    exit /b 1
)

if not exist "main.py" (
    echo main.py was not found in the project folder.
    pause
    exit /b 1
)

if not exist ".env" (
    echo .env was not found.
    echo Run install.bat first. It creates .env from .env.example.
    pause
    exit /b 1
)

echo Starting SEO Blog Posting Automation...
echo.
".venv\Scripts\python.exe" main.py

set "EXIT_CODE=%errorlevel%"
echo.
if not "%EXIT_CODE%"=="0" (
    echo The application exited with code %EXIT_CODE%.
)
echo The application closes its dedicated Substack Chrome window when it exits.
pause
exit /b %EXIT_CODE%
