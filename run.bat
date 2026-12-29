@echo off
title AttendX
cd /d "%~dp0backend"

where py >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Get it from https://www.python.org and tick "Add to PATH".
  pause
  exit /b 1
)

if not exist venv\Scripts\python.exe (
  echo First start: creating the Python environment...
  py -m venv venv
)

if not exist venv\installed.txt (
  echo First start: installing packages. This needs internet...
  venv\Scripts\python.exe -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Package install failed. Check your internet and run this file again.
    pause
    exit /b 1
  )
  echo done> venv\installed.txt
)

echo.
echo Keep this window open. Press Ctrl+C to stop AttendX.
start "" /b cmd /c "timeout /t 4 /nobreak >nul & start http://127.0.0.1:5000"
venv\Scripts\python.exe app.py
pause
