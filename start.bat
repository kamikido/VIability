@echo off
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel% equ 0 (
    start "" pythonw app.py
    exit /b 0
)
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [Error] Python 3.10+ not found. Install Python from python.org ^(check "Add to PATH"^).
    pause
    exit /b 1
)
python app.py
if %errorlevel% neq 0 pause