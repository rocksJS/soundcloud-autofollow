@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title SoundCloud Unfollow

:menu
cls
echo.
echo   SoundCloud Unfollow
echo   ===================
echo.
echo   1. Войти в аккаунт (node auth.mjs)
echo   2. Показать подписки (list)
echo   3. Пробный прогон — ничего не удаляет (unfollow)
echo   4. Отписаться по-настоящему (unfollow --apply)
echo   5. Справка по опциям
echo   0. Выход
echo.
set "choice="
set /p "choice=Выберите пункт: "

if "%choice%"=="1" goto login
if "%choice%"=="2" goto list
if "%choice%"=="3" goto dry
if "%choice%"=="4" goto apply
if "%choice%"=="5" goto help
if "%choice%"=="0" goto end
goto menu

:login
call :checknode || goto menu
node auth.mjs
echo.
pause
goto menu

:list
call :checknode || goto menu
node unfollow.mjs list
echo.
pause
goto menu

:dry
call :checknode || goto menu
node unfollow.mjs unfollow
echo.
pause
goto menu

:apply
call :checknode || goto menu
node unfollow.mjs unfollow --apply
echo.
pause
goto menu

:help
call :checknode || goto menu
node unfollow.mjs --help
echo.
pause
goto menu

:checknode
where node >nul 2>nul
if not errorlevel 1 exit /b 0
echo.
echo   Node.js не найден. Установите Node.js 18 или новее: https://nodejs.org
echo.
pause
exit /b 1

:end
endlocal
