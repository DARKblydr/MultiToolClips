"""Хранение пользовательских настроек между запусками (JSON)."""

import json
import os
from pathlib import Path
from typing import Any, Dict

APP_DIR_NAME = "BRUT"
FILE_NAME = "settings.json"


def settings_path() -> Path:
    """Путь к файлу настроек: %LOCALAPPDATA%\\BRUT на Windows, ~/.config/brut иначе."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / APP_DIR_NAME / FILE_NAME


def load_settings() -> Dict[str, Any]:
    """Читает настройки. Битый или отсутствующий файл не ломает запуск."""
    path = settings_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: value for key, value in data.items() if isinstance(key, str)}


def save_settings(values: Dict[str, Any]) -> None:
    """Сохраняет настройки, молча игнорируя ошибки записи."""
    path = settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(values, ensure_ascii=False, indent=2)
        temp = path.with_suffix(".tmp")
        temp.write_text(payload, encoding="utf-8")
        temp.replace(path)
    except OSError:
        return


def pick(settings: Dict[str, Any], key: str, default: Any) -> Any:
    """Возвращает значение нужного типа или значение по умолчанию."""
    value = settings.get(key, default)
    if default is None:
        return value if value is not None else None
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, int) and not isinstance(default, bool):
        return value if isinstance(value, int) else default
    if isinstance(default, float):
        return float(value) if isinstance(value, (int, float)) else default
    return value if isinstance(value, type(default)) else default
