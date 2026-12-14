# Развёртывание сервера активации BRUT

Пакет для установки на Linux-сервер (Ubuntu/Debian, Alma/RHEL). Сервер написан на
стандартной библиотеке Python 3.9+, внешних зависимостей и базы данных-сервера не
требует: используется SQLite-файл.

## Состав

| Файл | Назначение |
|---|---|
| `install.sh` | установка в `/opt/brut`, секреты в `/etc/brut/env`, systemd-сервис |
| `brut-license.service` | unit-файл сервиса (слушает только 127.0.0.1) |
| `Caddyfile.example` | HTTPS-прокси с автоматическим сертификатом |
| `register_key.py` | внесение и отзыв ключей в базе сервера |
| `smoke_test.sh` | проверка эндпоинтов живого сервера |

## Установка

```bash
# на сервере, из корня проекта
sudo bash deploy/install.sh
```

Скрипт создаёт пользователя `brut`, раскладывает `license_server.py`, генерирует
случайные `BRUT_SECRET` и `BRUT_ADMIN_SECRET` в `/etc/brut/env` (права 600),
включает автозапуск и проверяет, что сервис отвечает.

## HTTPS

1. Поставьте Caddy: `apt install caddy` (или по инструкции caddyserver.com).
2. Скопируйте `deploy/Caddyfile.example` в `/etc/caddy/Caddyfile`, замените домен.
3. `systemctl reload caddy`.

Приложение в интерфейсе «ПОДПИСКА» получает адрес вида `https://license.example.com`
— без завершающего слэша.

## Выдача ключей

Ключ выпускается на машине продавца (там же, где лежит приватный ключ):

```powershell
.\.venv313\Scripts\python.exe tools\make_license.py issue --email buyer@mail.ru --days 30
```

Полученную строку нужно добавить в базу сервера:

```bash
sudo -u brut /opt/brut/register_key.py "КЛЮЧ" --email buyer@mail.ru --days 30
```

Отзыв:

```bash
sudo -u brut /opt/brut/register_key.py "КЛЮЧ" --revoke
```

## Проверка

```bash
sudo bash deploy/smoke_test.sh http://127.0.0.1:8080 "КЛЮЧ"
```

Скрипт проверяет отказ на пустой запрос, активацию, повторную активацию, лимит
устройств и отзыв (если задан `BRUT_ADMIN_SECRET`).

## Обслуживание

```bash
systemctl status brut-license        # состояние
journalctl -u brut-license -n 100    # логи
sqlite3 /opt/brut/licenses.sqlite3 "select count(*) from licenses;"   # ключи
cp /opt/brut/licenses.sqlite3 /backup/licenses-$(date +%F).sqlite3    # бэкап
```

`/etc/brut/env` содержит секреты: после смены `BRUT_SECRET` все токены становятся
недействительными, покупателям потребуется повторная активация (ключи остаются).

## Что нужно помнить

- Приватный ключ продавца (`tools/private_key.pem`) на сервер не копируется.
- Сервер слушает только `127.0.0.1`; наружу — только через HTTPS-прокси.
- База и `/etc/brut/env` требуют резервных копий: без них ключи придётся выдавать заново.
