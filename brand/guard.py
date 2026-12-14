"""Целостность сборки и защита локальных данных BRUT.

Модуль умышленно работает только на стандартной библиотеке и никогда не
прерывает работу программы: любая проблема описывается предупреждением,
решение остаётся за пользователем.
"""

import hashlib
import hmac
import json
import os
import secrets
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

APP_DIR = "BRUT"
KEY_FILE = "local.key"
KEY_SIZE = 32
CHUNK_SIZE = 1024 * 1024

CRITICAL_FILES = (
    "brand/licensing.py",
    "brand/pubkey.py",
    "cutter.py",
    "overlay.py",
)


class GuardError(RuntimeError):
    """Не удалось выполнить защитную операцию (ключ, подпись, запись)."""


@dataclass
class GuardReport:
    """Результат мягкой проверки целостности при запуске."""

    ok: bool = True
    warnings: List[str] = field(default_factory=list)
    files: Dict[str, Optional[str]] = field(default_factory=dict)


def _app_dir() -> Path:
    """Каталог локальных данных: %LOCALAPPDATA%\\BRUT на Windows, ~/.config/brut иначе."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / APP_DIR


def key_path() -> Path:
    """Путь к локальному секрету подписи состояния."""
    return _app_dir() / KEY_FILE


def _candidate_roots(root: Optional[Path] = None) -> List[Path]:
    """Где искать критичные файлы: распакованная сборка, исходники или заданный корень."""
    if root is not None:
        return [Path(root)]
    roots: List[Path] = []
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        roots.append(Path(bundled))
    try:
        roots.append(Path(__file__).resolve().parent.parent)
    except OSError:
        pass
    return roots


def _sha256_file(path: Path) -> Optional[str]:
    """Считает sha256 файла по частям; None, если файл недоступен для чтения."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(CHUNK_SIZE)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def integrity_manifest(
    files: Optional[Iterable[str]] = None,
    root: Optional[Path] = None,
) -> Dict[str, Optional[str]]:
    """Считает sha256 по критичным файлам и возвращает словарь «путь → хеш».

    Недоступный файл (в том числе внутри архива frozen-сборки) даёт None
    вместо исключения: отсутствие файла — это повод предупредить, а не упасть.
    Параметры files и root нужны для проверки на временных файлах.
    """
    names = tuple(files) if files is not None else CRITICAL_FILES
    roots = _candidate_roots(root)
    manifest: Dict[str, Optional[str]] = {}
    for name in names:
        relative = str(name).replace("\\", "/")
        manifest[relative] = None
        for candidate in roots:
            target = candidate.joinpath(*relative.split("/"))
            try:
                if not target.is_file():
                    continue
            except OSError:
                continue
            digest = _sha256_file(target)
            if digest is not None:
                manifest[relative] = digest
                break
    return manifest


def verify_runtime(
    files: Optional[Iterable[str]] = None,
    root: Optional[Path] = None,
) -> GuardReport:
    """Мягко проверяет целостность и возвращает отчёт с предупреждениями.

    Функция не бросает исключений и ничего не блокирует: жёсткий отказ сломал
    бы честных пользователей после обновления файлов или пересборки,
    поэтому решение всегда остаётся за вызывающей стороной.
    """
    report = GuardReport()
    try:
        report.files = integrity_manifest(files, root)
    except Exception as exc:  # защитная сетка: проверка не должна мешать запуску
        report.warnings.append(f"Проверка целостности не удалась: {exc}")
        report.ok = False
        return report
    for name, digest in report.files.items():
        if digest is None:
            report.warnings.append(
                f"Не удалось проверить целостность файла «{name}»: файл недоступен."
            )
    try:
        key_file = key_path()
        if key_file.is_file() and local_key(create=False) is None:
            report.warnings.append(
                "Локальный ключ подписи повреждён — подписи состояния "
                "проверяться не будут."
            )
    except Exception as exc:
        report.warnings.append(f"Проверка локального ключа не удалась: {exc}")
    report.ok = not report.warnings
    return report


def safe_state_write(path: Path, data: Any) -> bool:
    """Атомарно записывает JSON: временный файл рядом, затем замена целиком.

    Возвращает True при успехе и False при любой ошибке сериализации или
    доступа. Старое содержимое при сбое остаётся нетронутым, недописанный
    временный файл удаляется.
    """
    target = Path(path)
    try:
        payload = json.dumps(data, ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return False
    temp_name: Optional[str] = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handle_number, temp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
        )
        with os.fdopen(handle_number, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
        temp_name = None
        return True
    except OSError:
        return False
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def _restrict(path: Path) -> None:
    """Ограничивает доступ к файлу ключа владельцем (на Windows — по возможности)."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _create_key(path: Path) -> Optional[bytes]:
    """Создаёт новый секрет из secrets.token_bytes(32) и сохраняет его в path."""
    key = secrets.token_bytes(KEY_SIZE)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(
            str(path),
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_BINARY", 0),
            0o600,
        )
    except FileExistsError:
        return local_key(create=False)
    except OSError:
        return None
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(key.hex().encode("ascii"))
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        try:
            os.unlink(path)
        except OSError:
            pass
        return None
    _restrict(path)
    return key


def local_key(create: bool = True) -> Optional[bytes]:
    """Возвращает локальный секрет подписи, создавая его при первом запуске.

    create=False не создаёт ключ: проверка подписи на машине без ключа должна
    честно проваливаться, а не молча начинать новую историю подписей.
    Повреждённый файл ключа даёт None.
    """
    path = key_path()
    try:
        text = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        text = ""
    except (OSError, UnicodeDecodeError):
        return None
    if text:
        try:
            key = bytes.fromhex(text)
        except ValueError:
            return None
        return key if len(key) == KEY_SIZE else None
    if not create:
        return None
    return _create_key(path)


def _canonical(data: Any) -> bytes:
    """Каноническое представление состояния для подписи."""
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def sign_state(data: Any) -> str:
    """Подписывает состояние HMAC-SHA256 на локальном секрете.

    Бросает GuardError, если секрет недоступен; подменённый вручную JSON
    после этого не пройдёт verify_state.
    """
    key = local_key()
    if key is None:
        raise GuardError("Не удалось получить локальный ключ подписи.")
    return hmac.new(key, _canonical(data), hashlib.sha256).hexdigest()


def verify_state(data: Any, signature: Any) -> bool:
    """Проверяет подпись состояния; при любой проблеме возвращает False."""
    if not isinstance(signature, str) or not signature.strip():
        return False
    try:
        key = local_key(create=False)
    except Exception:
        return False
    if key is None:
        return False
    try:
        expected = hmac.new(key, _canonical(data), hashlib.sha256).hexdigest()
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(expected, signature.strip().lower())
