@echo off
setlocal EnableExtensions

title SEO Blog Posting Automation - Setup
cd /d "%~dp0"

echo.
echo ================================================
echo    SEO Blog Posting Automation - One-Click Setup
echo ================================================
echo.

where py >nul 2>&1
if not errorlevel 1 goto :python_py
where python >nul 2>&1
if not errorlevel 1 goto :python_command
echo Python was not found. Install Python 3.11 or newer from https://www.python.org/downloads/
echo During installation, enable ^"Add Python to PATH^".
pause
exit /b 1

:python_py
set "PYTHON=py"
goto :python_ready

:python_command
set "PYTHON=python"

:python_ready

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating virtual environment...
    %PYTHON% -m venv .venv
    if errorlevel 1 goto :failed
) else (
    echo [1/4] Virtual environment already exists.
)

echo [2/4] Updating pip...
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto :failed

echo [3/4] Installing Python dependencies...
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto :failed

echo [4/4] Creating required folders...
if not exist "credentials" mkdir credentials
if not exist "data" mkdir data
if not exist "logs" mkdir logs
if not exist "substack_auth" mkdir substack_auth

if not exist ".env" (
    if exist ".env.example" (
        copy /Y ".env.example" ".env" >nul
        echo Created .env from .env.example. Update its values before running.
    )
) else (
    echo Existing .env preserved.
)

echo Checking setup files...
if not exist "credentials\credentials.json" (
    echo WARNING: credentials\credentials.json is missing.
    echo Download your Google OAuth desktop credentials and place the file there.
)

set "CHROME_PATH="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "CHROME_PATH=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not defined CHROME_PATH if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "CHROME_PATH=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not defined CHROME_PATH if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" set "CHROME_PATH=%LocalAppData%\Google\Chrome\Application\chrome.exe"
if not defined CHROME_PATH (
    echo WARNING: Google Chrome was not found in its standard locations.
    echo Substack publishing needs Google Chrome for manual sign-in.
    echo Install Chrome, or set SUBSTACK_CHROME_EXECUTABLE in .env.
) else (
    echo Google Chrome found for Substack manual sign-in.
)

echo.
echo Setup completed successfully.
echo.
echo Before first run, verify:
echo   1. Your API keys and settings are filled in .env
echo   2. credentials\credentials.json exists
echo   3. GROQ_API_KEY is configured for blog generation
echo   4. Add DEVTO_API_KEY only when posting to Dev.to
echo   5. Add the four TUMBLR values only when posting to Tumblr
echo   6. For Substack, set SUBSTACK_PUBLICATION_SUBDOMAIN in .env
echo   7. Substack opens dedicated Google Chrome for manual sign-in on first use
echo      and reuses its private profile in substack_auth on later runs
echo.
echo Start the application with:
echo   .venv\Scripts\python.exe main.py
echo.
pause
exit /b 0

:failed
echo.
echo Setup failed. Read the error above, then run install.bat again.
pause
exit /b 1
