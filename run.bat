@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if exist "dist\sc-unfollow.exe" (
    start "" "dist\sc-unfollow.exe"
    exit /b 0
)
if exist "sc-unfollow.exe" (
    start "" "sc-unfollow.exe"
    exit /b 0
)

where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw app.py
    exit /b 0
)
where py >nul 2>nul
if %errorlevel%==0 (
    py app.py
    if errorlevel 1 pause
    exit /b 0
)

echo.
echo   Python не найден.
echo   Скачайте готовый sc-unfollow.exe из раздела Releases на GitHub
echo   или установите Python 3.10+ с https://www.python.org/downloads/
echo.
pause
exit /b 1
