#!/usr/bin/env bash
# Запуск Media Buyer Brain на своём компьютере (macOS / Linux).
# Первый запуск ставит всё нужное (1–3 минуты), следующие — несколько секунд.
set -e
cd "$(dirname "$0")"
PORT="${PORT:-8877}"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Не найден Python. Установите его с https://www.python.org/downloads/ и запустите этот файл снова."
  read -r -p "Нажмите Enter, чтобы закрыть"; exit 1
fi
if [ ! -d .venv ]; then
  echo "Первый запуск: устанавливаю нужные компоненты..."
  python3 -m venv .venv
fi
. .venv/bin/activate
python -m pip install -q --upgrade pip >/dev/null
python -m pip install -q -r requirements.txt
python scripts/local_setup.py
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo ""
  echo "ВНИМАНИЕ: не найден ffmpeg — без него не будет разбора видео (остальное работает)."
  echo "На Mac установите командой:  brew install ffmpeg   (если нет brew: https://brew.sh)"
  echo ""
fi
TOKEN=$(grep '^ADMIN_TOKEN=' .env | cut -d= -f2-)
URL="http://127.0.0.1:${PORT}/?token=${TOKEN}"
echo ""
echo "Программа запущена. Откройте в браузере:  http://127.0.0.1:${PORT}/"
echo "Ваш пароль для входа (токен):  ${TOKEN}"
echo "Чтобы остановить — закройте это окно или нажмите Ctrl+C."
echo ""
( sleep 3; (open "$URL" 2>/dev/null || xdg-open "$URL" 2>/dev/null || true) ) &
exec python -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
