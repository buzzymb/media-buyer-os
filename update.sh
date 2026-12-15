#!/usr/bin/env bash
# Обновить программу до свежей версии. Твой файл .env и все данные остаются на месте.
# Запуск: bash update.sh
set -e
cd "$(dirname "$0")"
URL="https://github.com/buzzymb/media-buyer-os/archive/refs/heads/feature/brain-mvp.tar.gz"
echo "Скачиваю свежую версию..."
curl -fsSL "$URL" | tar xz --strip-components=1
echo "Пересобираю и перезапускаю..."
docker compose up -d --build --force-recreate
echo "Готово! Обнови страницу http://localhost:8899"
