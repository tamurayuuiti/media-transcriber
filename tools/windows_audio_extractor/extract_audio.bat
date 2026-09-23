@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel% equ 0 goto run_py

where python >nul 2>nul
if %errorlevel% equ 0 goto run_python

echo [エラー] Python が見つかりません。
echo Python をインストールして、PATH に追加してください。
pause
exit /b 1

:run_py
py -3 extract_audio.py %*
set EXIT_CODE=%ERRORLEVEL%
goto end

:run_python
python extract_audio.py %*
set EXIT_CODE=%ERRORLEVEL%
goto end

:end
echo.
pause
exit /b %EXIT_CODE%