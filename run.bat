@echo off
setlocal
cd /d "%~dp0"

where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw app.py
) else (
    py app.py
)

if errorlevel 1 pause
