#!/usr/bin/env python3
"""Внесение ключа в базу сервера активации BRUT.

Запуск на сервере:
    sudo -u brut /opt/brut/register_key.py "КЛЮЧ" --email buyer@mail.ru --days 30
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import license_server  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Регистрация ключа BRUT на сервере")
    parser.add_argument("key", help="ключ активации из tools/make_license.py")
    parser.add_argument("--email", default="", help="почта покупателя")
    parser.add_argument("--days", type=int, default=30,
                        help="срок в днях (0 — бессрочно)")
    parser.add_argument("--plan", default="pro", help="название плана")
    parser.add_argument("--db", default="", help="путь к базе (иначе BRUT_DB)")
    parser.add_argument("--revoke", action="store_true", help="отозвать ключ")
    args = parser.parse_args(argv)

    db = args.db or license_server.default_db_path()
    license_server.init_db(db)

    if args.revoke:
        key_id = license_server.key_id_for(args.key)
        if license_server.revoke_license(db, args.key):
            print(f"ключ отозван: {key_id}")
            return 0
        print(f"ключ не найден в базе: {key_id}")
        return 1

    days = None if args.days == 0 else args.days
    key_id = license_server.register_license(
        db, args.key, email=args.email, days=days, plan=args.plan
    )
    print(f"ключ добавлен: {key_id}")
    print(f"база: {db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
