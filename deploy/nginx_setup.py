#!/usr/bin/env python3
"""Подключает сервер активации BRUT к существующему HTTPS-блоку nginx.

Запуск на сервере: python3 nginx_setup.py [--port 8099] [--path /license/]
Скрипт делает резервную копию конфига, добавляет include и проверяет nginx -t.
"""

import argparse
import datetime
import shutil
import subprocess
import sys
from pathlib import Path

SITES = Path("/etc/nginx/sites-enabled/brut")
SNIPPET = Path("/etc/nginx/snippets/brut-license.conf")
MARK = "include /etc/nginx/snippets/brut-license.conf;"


def find_https_block(text: str):
    """Возвращает (начало, конец) тела server-блока, слушающего 443."""
    start = 0
    while True:
        index = text.find("server", start)
        if index == -1:
            return None
        brace = text.find("{", index)
        if brace == -1:
            return None
        depth = 0
        for position in range(brace, len(text)):
            if text[position] == "{":
                depth += 1
            elif text[position] == "}":
                depth -= 1
                if depth == 0:
                    body = text[brace:position]
                    if "listen 443" in body:
                        return brace, position
                    start = position + 1
                    break


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", default="8099")
    parser.add_argument("--path", default="/license/")
    parser.add_argument("--site", default=str(SITES))
    args = parser.parse_args()

    site = Path(args.site)
    if not site.is_file():
        print(f"нет конфига {site}", file=sys.stderr)
        return 1

    text = site.read_text(encoding="utf-8")
    if MARK in text:
        print("include уже добавлен, конфиг не меняю")
    else:
        block = find_https_block(text)
        if block is None:
            print("не найден server-блок с listen 443", file=sys.stderr)
            return 1
        _brace, close = block
        backup = site.with_suffix(
            site.suffix + "." + datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        )
        shutil.copy2(site, backup)
        print(f"бэкап: {backup}")
        updated = text[:close] + f"    {MARK}\n" + text[close:]
        site.write_text(updated, encoding="utf-8")
        print("include добавлен в HTTPS-блок")

    SNIPPET.parent.mkdir(parents=True, exist_ok=True)
    location = args.path.rstrip("/")
    SNIPPET.write_text(
        "# Активация подписок BRUT: проксирует /license/* на локальный сервис\n"
        f"location {location}/ {{\n"
        f"    proxy_pass http://127.0.0.1:{args.port}/;\n"
        "    proxy_http_version 1.1;\n"
        "    proxy_set_header Host $host;\n"
        "    proxy_set_header X-Real-IP $remote_addr;\n"
        "    proxy_read_timeout 15s;\n"
        "    client_max_body_size 8k;\n"
        "}\n",
        encoding="utf-8",
    )
    print(f"snippet: {SNIPPET}")

    check = subprocess.run(["nginx", "-t"], capture_output=True, text=True)
    print(check.stdout.strip() or check.stderr.strip())
    if check.returncode != 0:
        print("nginx -t не прошёл: конфиг не применён", file=sys.stderr)
        return 1
    subprocess.run(["systemctl", "reload", "nginx"], check=False)
    print("nginx перезагружен")
    return 0


if __name__ == "__main__":
    sys.exit(main())
