#!/usr/bin/env bash
# Установка сервера активации BRUT на Linux (Debian/Ubuntu, Alma/RHEL).
# Запуск: sudo bash deploy/install.sh
set -euo pipefail

APP_DIR=/opt/brut
ETC_DIR=/etc/brut
SERVICE_USER=brut
PORT="${BRUT_PORT:-8080}"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "== BRUT license server =="

if [ "$(id -u)" -ne 0 ]; then
  echo "Нужны права root: sudo bash deploy/install.sh" >&2
  exit 1
fi

command -v python3 >/dev/null || { echo "Не найден python3 (нужен 3.9+)" >&2; exit 1; }
python3 - <<'PY' || { echo "Нужен Python 3.9 или новее" >&2; exit 1; }
import sys
raise SystemExit(0 if sys.version_info >= (3, 9) else 1)
PY

if ! id "$SERVICE_USER" >/dev/null 2>&1; then
  useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
  echo "создан пользователь $SERVICE_USER"
fi

install -d -m 755 "$APP_DIR" "$ETC_DIR"
install -m 644 "$SRC_DIR/tools/license_server.py" "$APP_DIR/license_server.py"
install -m 755 "$SRC_DIR/deploy/register_key.py" "$APP_DIR/register_key.py"

if [ ! -f "$ETC_DIR/env" ]; then
  SECRET="$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')"
  ADMIN="$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')"
  cat > "$ETC_DIR/env" <<EOF
BRUT_SECRET=$SECRET
BRUT_ADMIN_SECRET=$ADMIN
BRUT_DB=$APP_DIR/licenses.sqlite3
BRUT_MAX_DEVICES=2
EOF
  chmod 600 "$ETC_DIR/env"
  chown root:root "$ETC_DIR/env"
  echo "создан $ETC_DIR/env со случайными секретами"
else
  echo "$ETC_DIR/env уже существует — не трогаю"
fi

chown -R "$SERVICE_USER":"$SERVICE_USER" "$APP_DIR"
chmod 750 "$APP_DIR"

install -m 644 "$SRC_DIR/deploy/brut-license.service" /etc/systemd/system/brut-license.service
sed -i "s/__PORT__/$PORT/" /etc/systemd/system/brut-license.service

systemctl daemon-reload
systemctl enable --now brut-license.service
sleep 1

if systemctl is-active --quiet brut-license.service; then
  echo "сервис запущен на 127.0.0.1:$PORT"
else
  echo "сервис не поднялся, смотрите: journalctl -u brut-license -n 50" >&2
  exit 1
fi

echo
echo "Проверка:"
curl -s -o /dev/null -w "HTTP %{http_code}\n" -X POST "http://127.0.0.1:$PORT/activate" \
  -H "Content-Type: application/json" -d '{"key":"none","machine_id":"test"}' || true

echo
echo "Дальше:"
echo " 1) поставьте HTTPS-прокси (см. deploy/Caddyfile.example)"
echo " 2) внесите ключи: sudo -u $SERVICE_USER $APP_DIR/register_key.py <ключ> --email ... --days 30"
echo " 3) секреты лежат в $ETC_DIR/env — сделайте бэкап"
