@echo off
setlocal
cd /d "%~dp0"
set "ROOT=%CD%"

if not exist "venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    py -m venv venv
    if errorlevel 1 (
        echo Could not create the virtual environment.
        exit /b 1
    )
)

echo Installing/updating backend dependencies...
"%ROOT%\venv\Scripts\python.exe" -m pip install -r "%ROOT%\backend\requirements.txt"
if errorlevel 1 (
    echo Dependency installation failed.
    exit /b 1
)

cd backend
"%ROOT%\venv\Scripts\python.exe" app.py
