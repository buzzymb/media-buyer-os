#!/usr/bin/env bash
# Запуск через Docker. Нужен установленный и запущенный Docker Desktop.
set -e
cd "$(dirname "$0")"
PORT="${APP_PORT:-8899}"
if ! docker info >/dev/null 2>&1; then
  echo "Docker не запущен. Откройте программу Docker Desktop, дождитесь зелёного значка и запустите снова."
  exit 1
fi
if [ ! -f .env ]; then
  cp .env.example .env
  TOKEN="mbb-$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 16)"
  sed -i.bak "s/^ADMIN_TOKEN=$/ADMIN_TOKEN=${TOKEN}/" .env && rm -f .env.bak
  echo "Создан файл настроек .env"
fi
TOKEN=$(grep '^ADMIN_TOKEN=' .env | cut -d= -f2-)
echo "Собираю и запускаю (первый раз 3–5 минут)..."
APP_PORT="$PORT" docker compose up -d --build
echo "Жду, пока программа запустится..."
for i in $(seq 1 90); do
  if curl -s "http://localhost:${PORT}/api/health" >/dev/null 2>&1; then break; fi
  sleep 2
done
URL="http://localhost:${PORT}/?token=${TOKEN}"
echo ""
echo "Готово! Адрес:  http://localhost:${PORT}/"
echo "Пароль для входа (токен):  ${TOKEN}"
echo "Остановить:  docker compose stop      Запустить снова:  bash docker-start.sh"
(open "$URL" 2>/dev/null || xdg-open "$URL" 2>/dev/null || true)
