#!/usr/bin/env bash
# Проверка живого сервера активации. Запуск на сервере:
#   sudo bash deploy/smoke_test.sh http://127.0.0.1:8080 "КЛЮЧ"
set -euo pipefail

BASE="${1:-http://127.0.0.1:8080}"
KEY="${2:-}"
ADMIN="${BRUT_ADMIN_SECRET:-}"

say() { printf '%s\n' "$*"; }
post() {
  curl -sS -m 10 -X POST "$BASE$1" -H "Content-Type: application/json" -d "$2" \
    -w "\nHTTP %{http_code}\n"
}

say "== проверка сервера $BASE =="

say "-- пустой запрос /activate (ожидаем 400 и bad_request)"
post /activate '{}'

if [ -z "$KEY" ]; then
  say "ключ не передан: проверены только отказы"
  exit 0
fi

say "-- активация ключа"
post /activate "{\"key\":\"$KEY\",\"machine_id\":\"smoke-1\"}"

say "-- повторная активация того же устройства (ожидаем ok)"
post /activate "{\"key\":\"$KEY\",\"machine_id\":\"smoke-1\"}"

say "-- активация со второго устройства"
post /activate "{\"key\":\"$KEY\",\"machine_id\":\"smoke-2\"}"

say "-- активация с третьего устройства (при лимите 2 ожидаем device_limit)"
post /activate "{\"key\":\"$KEY\",\"machine_id\":\"smoke-3\"}"

if [ -n "$ADMIN" ]; then
  say "-- отзыв ключа"
  post /admin/revoke "{\"key\":\"$KEY\",\"secret\":\"$ADMIN\"}"
  say "-- активация после отзыва (ожидаем revoked)"
  post /activate "{\"key\":\"$KEY\",\"machine_id\":\"smoke-1\"}"
else
  say "BRUT_ADMIN_SECRET не задан: шаг отзыва пропущен"
fi

say "== готово =="
