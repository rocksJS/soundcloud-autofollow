@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if not %errorlevel%==0 (
    echo Python не найден. Установите Python 3.10+ с https://www.python.org/downloads/
    pause
    exit /b 1
)

py -m pip install --upgrade pyinstaller
if errorlevel 1 (
    pause
    exit /b 1
)

py -m PyInstaller --noconsole --onefile --clean --name sc-unfollow app.py
if errorlevel 1 (
    pause
    exit /b 1
)

echo.
echo Готово: dist\sc-unfollow.exe
pause
