"""Выпуск ключей активации из бота.

Ключ подписывается приватным ключом продавца (``tools/private_key.pem``),
поэтому бот должен работать на машине продавца или на сервере, где лежит
этот ключ. В сборку приложения приватный ключ не попадает.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAKE_LICENSE = ROOT / "tools" / "make_license.py"


class IssueError(RuntimeError):
    """Ключ выпустить не удалось."""


def issue_key(email: str, days: int, order_id: int, plan: str = "pro") -> str:
    """Выпускает ключ и возвращает его строкой ``payload.signature``."""
    if not MAKE_LICENSE.is_file():
        raise IssueError(f"Не найден инструмент выпуска: {MAKE_LICENSE}")
    command = [
        sys.executable, str(MAKE_LICENSE), "issue",
        "--email", str(email),
        "--days", str(int(days)),
        "--plan", str(plan),
        "--order", str(int(order_id)),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise IssueError(f"Не удалось запустить выпуск ключа: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise IssueError(f"Выпуск ключа не удался: {detail or 'без вывода'}")
    lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    key = lines[-1] if lines else ""
    if key.count(".") != 1 or len(key) < 40:
        raise IssueError("Выпуск ключа вернул неожиданный результат.")
    return key
