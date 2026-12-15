@echo off
chcp 65001 >nul
rem Запуск Media Buyer Brain на Windows. Двойной щелчок по этому файлу.
cd /d "%~dp0"
set PORT=8877
where python >nul 2>nul || (echo Не найден Python. Установите с https://www.python.org/downloads/ ^(галочка "Add Python to PATH"^) & pause & exit /b 1)
if not exist .venv (echo Первый запуск: устанавливаю нужные компоненты... & python -m venv .venv)
call .venv\Scripts\activate.bat
python -m pip install -q --upgrade pip >nul
python -m pip install -q -r requirements.txt
python scripts\local_setup.py
where ffmpeg >nul 2>nul || echo ВНИМАНИЕ: не найден ffmpeg - без него не будет разбора видео (остальное работает).
for /f "tokens=1,* delims==" %%a in ('findstr /b "ADMIN_TOKEN=" .env') do set TOKEN=%%b
echo.
echo Программа запущена. Откройте в браузере: http://127.0.0.1:%PORT%/
echo Ваш пароль для входа (токен): %TOKEN%
echo Чтобы остановить - закройте это окно.
start "" "http://127.0.0.1:%PORT%/?token=%TOKEN%"
python -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%
pause
