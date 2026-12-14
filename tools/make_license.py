"""Инструмент продавца: ключи активации BRUT (Ed25519).

Команды:
  keygen            — создать пару ключей (приватный у продавца, публичный вшивается)
  issue             — выпустить ключ активации на срок
  check             — проверить ключ
"""

import argparse
import base64
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent
# чтобы `python tools/make_license.py` видел пакет brand
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
PRIVATE_KEY = ROOT / "tools" / "private_key.pem"
PUBKEY_MODULE = ROOT / "brand" / "pubkey.py"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _load_private() -> Ed25519PrivateKey:
    if not PRIVATE_KEY.is_file():
        raise SystemExit(
            f"Нет приватного ключа {PRIVATE_KEY}. Сначала выполните: keygen"
        )
    return serialization.load_pem_private_key(PRIVATE_KEY.read_bytes(), password=None)


def cmd_keygen(args) -> int:
    if PRIVATE_KEY.exists() and not args.force:
        raise SystemExit(f"Ключ уже существует: {PRIVATE_KEY} (для замены: --force)")
    key = Ed25519PrivateKey.generate()
    PRIVATE_KEY.parent.mkdir(parents=True, exist_ok=True)
    PRIVATE_KEY.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    public_raw = key.public_key().public_bytes_raw()
    PUBKEY_MODULE.write_text(
        '"""Публичный ключ лицензий BRUT (можно распространять)."""\n\n'
        f'PUBLIC_KEY_B64 = "{_b64(public_raw)}"\n',
        encoding="utf-8",
    )
    print(f"Приватный ключ: {PRIVATE_KEY}")
    print(f"Публичный ключ: {PUBKEY_MODULE}")
    print("ВАЖНО: приватный ключ продавца нельзя никому передавать и нельзя "
          "включать в сборку приложения.")
    return 0


def cmd_issue(args) -> int:
    key = _load_private()
    expires = None
    if args.days:
        expires = (date.today() + timedelta(days=args.days)).isoformat()
    payload = {
        "v": 1,
        "plan": args.plan,
        "email": args.email.strip().lower(),
        "exp": expires,
        "id": args.order or _b64(datetime.now().strftime("%Y%m%d%H%M%S").encode()),
    }
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    signature = key.sign(raw)
    print(f"{_b64(raw)}.{_b64(signature)}")
    return 0


def cmd_check(args) -> int:
    from brand.licensing import LicenseError, verify_key, _info_from_data

    try:
        data = verify_key(args.key)
    except LicenseError as exc:
        print(f"Ключ недействителен: {exc}")
        return 1
    info = _info_from_data(data)
    print(f"План: {info.plan}")
    print(f"Email: {info.email or '—'}")
    print(f"Действует до: {info.expires or 'бессрочно'}")
    print(f"Осталось дней: {info.days_left}")
    print(f"Статус: {'активен' if info.valid else info.reason}")
    return 0 if info.valid else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ключи активации BRUT")
    sub = parser.add_subparsers(dest="command", required=True)

    keygen = sub.add_parser("keygen", help="создать пару ключей")
    keygen.add_argument("--force", action="store_true", help="перезаписать ключ")
    keygen.set_defaults(func=cmd_keygen)

    issue = sub.add_parser("issue", help="выпустить ключ активации")
    issue.add_argument("--email", required=True, help="почта покупателя")
    issue.add_argument("--days", type=int, default=30,
                       help="срок в днях (0 — бессрочно)")
    issue.add_argument("--plan", default="pro", help="название плана")
    issue.add_argument("--order", default="", help="номер заказа для сверки")
    issue.set_defaults(func=cmd_issue)

    check = sub.add_parser("check", help="проверить ключ")
    check.add_argument("key")
    check.set_defaults(func=cmd_check)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
