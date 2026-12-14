"""Онлайн-активация BRUT: обмен ключа с сервером и работа без связи.

Модуль дополняет офлайн-проверку подписи из :mod:`brand.licensing`:

* ``activate_online`` отправляет ключ и идентификатор машины на сервер
  (``POST /activate``) и получает короткоживущий токен;
* ``heartbeat`` продлевает токен (``POST /heartbeat``);
* токен и срок хранятся в ``%LOCALAPPDATA%\\BRUT\\token.json`` с атомарной
  записью (временный файл + ``os.replace``), поэтому на диске не бывает
  наполовину записанного JSON;
* ``decide`` по локальному кешу решает, работает программа или нет: ``online_ok``
  (сервер подтвердил ключ), ``grace`` (связи нет, но токен ещё молод),
  ``expired`` (связи нет дольше grace-периода) и ``no_token``.

Все сетевые и JSON-ошибки заворачиваются в :class:`ActivationError` с понятным
русским текстом: интерфейс показывает ``str(exc)`` как есть. Никаких секретов в
модуле нет, адрес сервера приходит из настроек (по умолчанию пустой).
"""

import http.client
import json
import math
import os
import socket
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from brand import licensing

APP_DIR = licensing.APP_DIR
TOKEN_FILE = "token.json"
TOKEN_VERSION = 1
GRACE_DAYS = 7
DEFAULT_SERVER_URL = ""

_TIMEOUT = 8.0
_MIN_TIMEOUT = 0.5
_MAX_TIMEOUT = 120.0
_USER_AGENT = "BRUT-activation/1"

#: Тексты для кодов ошибок, которые присылает сервер в поле ``error``.
_ERROR_TEXT = {
    "revoked": "Ключ отозван. Обратитесь в поддержку BRUT.",
    "expired": "Срок действия ключа истёк. Продлите подписку.",
    "not_found": "Сервер не знает такой ключ. Проверьте, что скопировали его целиком.",
    "invalid": "Ключ не подошёл. Проверьте, что скопировали его целиком.",
    "device_limit": "Ключ уже активирован на другом устройстве.",
    "machine_mismatch": "Ключ привязан к другому устройству.",
    "bad_token": "Токен недействителен или устарел. Активируйте ключ заново.",
}

_lock = threading.RLock()


class ActivationError(RuntimeError):
    """Сервер активации недоступен, отказал или ответил непонятно."""


# --- пути и файлы -----------------------------------------------------------


def _app_dir() -> Path:
    """Папка данных BRUT (подменяется в тестах)."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / APP_DIR


def _token_path(app_dir: Optional[Path] = None) -> Path:
    return (Path(app_dir) if app_dir else _app_dir()) / TOKEN_FILE


def _atomic_write(path: Path, text: str) -> None:
    """Пишет файл целиком: читатель видит либо старое содержимое, либо новое."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, str(path))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# --- время ------------------------------------------------------------------


def _moment(now=None) -> datetime:
    """Приводит ``now`` (None, datetime, date, epoch, ISO-строка) к datetime."""
    if now is None:
        return datetime.now()
    if isinstance(now, datetime):
        return now
    if isinstance(now, date):
        return datetime(now.year, now.month, now.day)
    if isinstance(now, bool):
        return datetime.now()
    if isinstance(now, (int, float)):
        try:
            return datetime.fromtimestamp(float(now))
        except (OverflowError, OSError, ValueError):
            return datetime.now()
    if isinstance(now, str):
        text = now.strip().replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return datetime.now()
    return datetime.now()


def _parse_expires(value) -> Optional[str]:
    """Срок токена -> ISO-дата ``YYYY-MM-DD``; непонятное значение -> None."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value)).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        pass
    try:
        return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None


def _as_float(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(number) or math.isinf(number):
        return 0.0
    return number


def _age_days(record: dict, now=None) -> float:
    """Сколько суток прошло с последнего подтверждения токена сервером."""
    saved_at = _as_float(record.get("saved_at"))
    if saved_at <= 0:
        return float("inf")
    delta = (_moment(now) - datetime.fromtimestamp(saved_at)).total_seconds()
    return max(0.0, delta / 86400.0)


def _expired(record: dict, now=None) -> bool:
    expires = _parse_expires(record.get("expires"))
    if not expires:
        return False
    try:
        deadline = datetime.strptime(expires, "%Y-%m-%d").date()
    except ValueError:
        return False
    return _moment(now).date() > deadline


# --- HTTP -------------------------------------------------------------------


def _check_timeout(timeout) -> float:
    try:
        value = float(timeout)
    except (TypeError, ValueError):
        return _TIMEOUT
    if math.isnan(value) or math.isinf(value) or value <= 0:
        return _TIMEOUT
    return min(max(value, _MIN_TIMEOUT), _MAX_TIMEOUT)


def _endpoint(server_url: str, path: str) -> str:
    """Собирает адрес метода и проверяет его до обращения к сети."""
    base = str(server_url or "").strip().rstrip("/")
    if not base:
        raise ActivationError(
            "Не задан адрес сервера активации. Укажите его в настройках приложения."
        )
    lowered = base.lower()
    if not (lowered.startswith("http://") or lowered.startswith("https://")):
        raise ActivationError(
            "Адрес сервера активации должен начинаться с http:// или https://."
        )
    return f"{base}/{path.lstrip('/')}"


def _machine_id() -> str:
    """Идентификатор устройства берём из licensing, своей логики не держим."""
    try:
        return licensing.machine_id()
    except Exception as exc:  # pragma: no cover - защита от экзотики ОС
        raise ActivationError(
            "Не удалось определить идентификатор устройства."
        ) from exc


def _server_error_text(code: str) -> str:
    known = _ERROR_TEXT.get(str(code).strip().lower())
    if known:
        return known
    text = " ".join(str(code).split())[:200]
    return f"Сервер отклонил запрос: {text}"


def _raise_for_error(data: dict) -> None:
    """Сервер может прислать отказ и с кодом 200 — тоже считаем отказом."""
    code = data.get("error")
    if isinstance(code, str) and code.strip():
        raise ActivationError(_server_error_text(code))


def _decode_body(raw) -> str:
    if isinstance(raw, str):
        text = raw
    else:
        try:
            text = raw.decode("utf-8-sig")
        except (AttributeError, UnicodeDecodeError) as exc:
            raise ActivationError(
                "Сервер вернул некорректный ответ: данные не читаются как UTF-8."
            ) from exc
    return text.strip().lstrip("\ufeff").strip()


def _parse_body(raw) -> dict:
    text = _decode_body(raw)
    if not text:
        raise ActivationError("Сервер вернул пустой ответ вместо данных активации.")
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ActivationError(
            "Сервер вернул некорректный ответ: это не JSON. "
            "Проверьте адрес сервера активации в настройках."
        ) from exc
    if not isinstance(data, dict):
        raise ActivationError(
            "Сервер вернул неожиданный ответ: ожидался JSON-объект."
        )
    _raise_for_error(data)
    return data


def _error_code_from_body(body) -> str:
    try:
        data = json.loads(_decode_body(body))
    except (ActivationError, TypeError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    code = data.get("error")
    return code.strip() if isinstance(code, str) else ""


def _http_error_message(exc: urllib.error.HTTPError, timeout: float) -> str:
    code = int(getattr(exc, "code", 0) or 0)
    try:
        body = exc.read()
    except Exception:
        body = b""
    detail = _error_code_from_body(body)
    if detail and detail.strip().lower() in _ERROR_TEXT:
        return f"{_server_error_text(detail)} (HTTP {code})"
    if code == 429:
        return (
            "Сервер активации просит подождать: слишком много попыток. "
            "Повторите через несколько минут."
        )
    if code >= 500:
        return (
            f"Сервер активации временно недоступен (HTTP {code}). "
            "Попробуйте позже."
        )
    if code in (401, 403):
        return (
            f"Сервер отклонил запрос (HTTP {code}). "
            "Проверьте ключ или обратитесь в поддержку BRUT."
        )
    if code >= 400:
        tail = f": {detail}" if detail else ""
        return f"Сервер отклонил запрос (HTTP {code}){tail}."
    return f"Сервер вернул неожиданный код ответа (HTTP {code})."


def _network_error_message(exc: BaseException, timeout: float) -> str:
    reason = getattr(exc, "reason", exc)
    text = str(reason) or ""
    lowered = text.lower()
    if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in lowered:
        return (
            f"Сервер активации не ответил за {timeout:g} с. "
            "Проверьте подключение к интернету и повторите."
        )
    if "certificate" in lowered or "ssl" in lowered:
        return "Не удалось установить защищённое соединение с сервером активации."
    tail = f": {text}" if text else ""
    return (
        f"Нет связи с сервером активации{tail}. "
        "Проверьте подключение к интернету."
    )


def _post_json(url: str, payload: dict, timeout: float) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
            "User-Agent": _USER_AGENT,
        },
    )
    kwargs = {"timeout": timeout}
    if url.lower().startswith("https://"):
        kwargs["context"] = ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, **kwargs) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise ActivationError(_http_error_message(exc, timeout)) from None
    except urllib.error.URLError as exc:
        raise ActivationError(_network_error_message(exc, timeout)) from None
    except (TimeoutError, socket.timeout) as exc:
        raise ActivationError(_network_error_message(exc, timeout)) from None
    except http.client.HTTPException as exc:
        raise ActivationError(
            "Сервер активации оборвал соединение. Повторите попытку позже."
        ) from exc
    except OSError as exc:
        raise ActivationError(_network_error_message(exc, timeout)) from exc
    return _parse_body(raw)


# --- публичный API: сеть ----------------------------------------------------


def activate_online(
    key: str,
    server_url: str = DEFAULT_SERVER_URL,
    timeout: float = _TIMEOUT,
    *,
    app_dir: Optional[Path] = None,
) -> dict:
    """Активирует ключ на сервере и кеширует полученный токен.

    ``POST {server_url}/activate`` с телом ``{"key": ..., "machine_id": ...}``.
    Возвращает разобранный ответ сервера. Если в ответе есть ``token``, он
    сразу сохраняется в ``token.json``. Любая сетевая проблема или отказ
    сервера -> :class:`ActivationError` с русским текстом.
    """
    text = "".join(str(key or "").split())
    if not text:
        raise ActivationError("Введите ключ активации: поле пустое.")
    url = _endpoint(server_url, "activate")
    payload = {"key": text, "machine_id": _machine_id()}
    data = _post_json(url, payload, _check_timeout(timeout))
    token = data.get("token")
    if isinstance(token, str) and token.strip():
        save_token(token, data.get("expires"), server_url, app_dir=app_dir)
    return data


def heartbeat(
    token: str,
    server_url: str = DEFAULT_SERVER_URL,
    timeout: float = _TIMEOUT,
    *,
    app_dir: Optional[Path] = None,
) -> dict:
    """Продлевает токен: ``POST {server_url}/heartbeat`` с телом ``{"token": ...}``.

    Ответ разбирается так же, как у активации; при наличии нового ``token``
    кеш обновляется (срок подтверждения сдвигается).
    """
    text = "".join(str(token or "").split())
    if not text:
        raise ActivationError("Нет токена активации: сначала активируйте ключ.")
    url = _endpoint(server_url, "heartbeat")
    data = _post_json(url, {"token": text}, _check_timeout(timeout))
    fresh = data.get("token")
    if isinstance(fresh, str) and fresh.strip():
        save_token(fresh, data.get("expires"), server_url, app_dir=app_dir)
    else:
        save_token(text, data.get("expires"), server_url, app_dir=app_dir)
    return data


# --- публичный API: локальный кеш -------------------------------------------


def save_token(
    token: str,
    expires=None,
    server_url: str = DEFAULT_SERVER_URL,
    *,
    app_dir: Optional[Path] = None,
) -> Optional[dict]:
    """Атомарно сохраняет токен и срок. Возвращает запись или None при сбое.

    ``expires`` принимает ISO-дату/дату/epoch; непонятное значение пишется
    как ``null`` (срок неизвестен). Ошибки диска не бросаются: активация уже
    состоялась, кеш просто не обновится.
    """
    text = "".join(str(token or "").split())
    if not text:
        return None
    record = {
        "v": TOKEN_VERSION,
        "token": text,
        "expires": _parse_expires(expires),
        "server_url": str(server_url or "").strip().rstrip("/"),
        "saved_at": time.time(),
    }
    try:
        with _lock:
            _atomic_write(
                _token_path(app_dir),
                json.dumps(record, ensure_ascii=False, indent=2),
            )
    except OSError:
        return None
    return record


def load_token(*, app_dir: Optional[Path] = None) -> dict:
    """Читает кеш токена. Нет файла, он битый или подменён -> пустой словарь."""
    try:
        raw = _token_path(app_dir).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        record = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(record, dict):
        return {}
    token = record.get("token")
    if not isinstance(token, str) or not token.strip():
        return {}
    record["token"] = "".join(token.split())
    record["saved_at"] = _as_float(record.get("saved_at"))
    record["expires"] = _parse_expires(record.get("expires"))
    if not isinstance(record.get("server_url"), str):
        record["server_url"] = ""
    return record


def clear_token(*, app_dir: Optional[Path] = None) -> bool:
    """Удаляет кеш (выход из подписки). Отсутствие файла ошибкой не считается."""
    try:
        with _lock:
            _token_path(app_dir).unlink()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def token_is_fresh(
    max_age_days: int = GRACE_DAYS, *, now=None, app_dir: Optional[Path] = None
) -> bool:
    """Токен есть, не просрочен и подтверждён не позже ``max_age_days`` суток."""
    record = load_token(app_dir=app_dir)
    if not record.get("token"):
        return False
    if _expired(record, now):
        return False
    try:
        limit = float(max_age_days)
    except (TypeError, ValueError):
        limit = float(GRACE_DAYS)
    return _age_days(record, now) <= limit


# --- решение о работе -------------------------------------------------------


def _result(state: str, days_left: int, message: str) -> dict:
    return {"state": state, "days_left": int(days_left), "message": message}


def decide(
    now=None,
    *,
    server_ok: Optional[bool] = None,
    grace_days: int = GRACE_DAYS,
    app_dir: Optional[Path] = None,
) -> dict:
    """Что делать интерфейсу: пускать, работать по grace или блокировать.

    Разбор кеша:

    * ``online_ok`` — сервер только что подтвердил ключ (``server_ok=True``);
    * ``grace`` — связи нет, но последнее подтверждение моложе ``grace_days``;
    * ``expired`` — связи нет дольше ``grace_days`` (или истёк срок ключа);
    * ``no_token`` — активированного токена нет вовсе.

    ``server_ok`` — результат свежей попытки связи: ``True`` после успешного
    ``heartbeat``/``activate_online``, ``False`` если сервер не ответил,
    ``None`` — ответа в этом запуске не было (поведение как при ``False``).
    """
    try:
        days = int(grace_days)
    except (TypeError, ValueError):
        days = GRACE_DAYS
    days = max(1, days)

    try:
        record = load_token(app_dir=app_dir)
        if not record.get("token"):
            return _result(
                "no_token",
                0,
                "Нет данных активации: введите ключ при подключённом интернете.",
            )

        expires = record.get("expires")
        age = _age_days(record, now)
        if expires:
            try:
                left_by_key = (
                    datetime.strptime(expires, "%Y-%m-%d").date()
                    - _moment(now).date()
                ).days
            except ValueError:
                left_by_key = None
        else:
            left_by_key = None

        if _expired(record, now):
            return _result(
                "expired",
                0,
                "Срок действия подписки истёк: подключитесь к интернету и "
                "обновите ключ или продлите подписку.",
            )

        if server_ok:
            days_left = left_by_key if left_by_key is not None else days
            return _result(
                "online_ok",
                max(0, days_left),
                "Сервер активации подтвердил ключ. Подписка активна.",
            )

        if not math.isfinite(age):
            return _result(
                "expired",
                0,
                "Нет связи с сервером, продлите проверку: подключитесь к "
                "интернету. Данных о последнем подтверждении нет.",
            )

        remaining = days - age
        if remaining >= 0:
            grace_left = max(1, int(math.ceil(remaining)))
            return _result(
                "grace",
                grace_left,
                "Сервер пока недоступен, но токен подтверждён "
                f"{int(age)} дн. назад. Программа работает ещё {grace_left} дн. "
                "без связи.",
            )

        return _result(
            "expired",
            0,
            "Нет связи с сервером, продлите проверку: подключитесь к интернету "
            f"в течение ближайшего времени. Без подтверждения дольше {days} дн. "
            "программа не работает.",
        )
    except Exception:
        return _result(
            "no_token",
            0,
            "Не удалось прочитать данные активации. Введите ключ заново.",
        )
