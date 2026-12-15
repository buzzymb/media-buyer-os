@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PORT=8899
docker info >nul 2>nul || (echo Docker не запущен. Откройте Docker Desktop и запустите снова. & pause & exit /b 1)
if not exist .env (
  copy .env.example .env >nul
  powershell -NoProfile -Command "$t='mbb-'+[guid]::NewGuid().ToString('N').Substring(0,16); (Get-Content .env) -replace '^ADMIN_TOKEN=$',('ADMIN_TOKEN='+$t) | Set-Content -Encoding utf8 .env"
)
for /f "tokens=1,* delims==" %%a in ('findstr /b "ADMIN_TOKEN=" .env') do set TOKEN=%%b
echo Собираю и запускаю (первый раз 3-5 минут)...
set APP_PORT=%PORT%
docker compose up -d --build
timeout /t 20 >nul
echo Готово! Адрес: http://localhost:%PORT%/
echo Пароль для входа (токен): %TOKEN%
start "" "http://localhost:%PORT%/?token=%TOKEN%"
pause
