"""Лицензирование BRUT: ключи с подписью Ed25519, пробный период, лимиты.

Дополнительно к проверке подписи модуль даёт:

* необязательную привязку ключа к устройству (поле ``mid`` в данных ключа);
* запись ``license.json`` и ``state.json`` с хэшем содержимого, атомарной
  заменой файла и без падений при порче;
* защиту от отката часов: максимальная замеченная дата используется как
  «сегодня» не только для пробного периода, но и для срока ключа;
* кеш проверки подписи на процесс (``reset_cache()`` его сбрасывает).

Важное ограничение, о котором нужно помнить: хэш записи защищает от случайной
порчи и от наивной правки файла, но это не криптографическая защита от того,
кто читал исходный код. Настоящая защита ключа — подпись Ed25519: без
приватного ключа продавца подделать её нельзя. Привязка к устройству и хэш
записи лишь усложняют перенос одной купленной копии на чужие машины.
"""

import base64
import binascii
import hashlib
import json
import os
import socket
import tempfile
import threading
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

APP_DIR = "BRUT"
LICENSE_FILE = "license.json"
STATE_FILE = "state.json"
TRIAL_DAYS = 7
FREE_CLIP_LIMIT = 3
RECORD_VERSION = 2

# Функции, которые доступны только по подписке PRO: внутреннее имя -> подпись.
PRO_FEATURES = {
    "banner": "Баннер на клипы",
    "stamp": "Баннер на готовое видео",
    "ui_kit": "Генератор UI-кита",
}

# Соль нужна, чтобы хэш записи нельзя было перенести в другое приложение.
_RECORD_SALT = "BRUT-license-record-v2"

try:
    from brand.pubkey import PUBLIC_KEY_B64
except Exception:  # ключ ещё не сгенерирован
    PUBLIC_KEY_B64 = ""


class LicenseError(RuntimeError):
    """Ключ не подходит: подпись, срок, формат или чужое устройство."""


@dataclass
class LicenseInfo:
    """Состояние подписки, которое показывает интерфейс."""

    plan: str = "free"
    email: str = ""
    expires: Optional[date] = None
    days_left: int = 0
    valid: bool = False
    trial: bool = False
    reason: str = ""

    @property
    def is_pro(self) -> bool:
        return self.valid and self.plan not in ("free", "trial")

    @property
    def title(self) -> str:
        if self.is_pro:
            return "PRO"
        if self.trial:
            return "ПРОБНЫЙ ПЕРИОД"
        return "БЕСПЛАТНО"

    def clip_limit(self) -> Optional[int]:
        """Сколько клипов за один запуск разрешено (None — без лимита)."""
        return None if self.is_pro else FREE_CLIP_LIMIT


def feature_available(info: Optional[LicenseInfo], name: str) -> bool:
    """Доступна ли функция: PRO открывает всё, бесплатно — только базовое."""
    if info is None:
        info = current()
    return info.is_pro or name not in PRO_FEATURES


def feature_title(name: str) -> str:
    """Понятное название функции для сообщений."""
    return PRO_FEATURES.get(name, name)


def feature_blocked_message(name: str) -> str:
    """Текст для журнала и плашек, когда функция закрыта подпиской."""
    return (
        f"{feature_title(name)} — в подписке PRO. "
        f"Бесплатная версия: до {FREE_CLIP_LIMIT} клипов за запуск, "
        "без баннера и без UI-кита."
    )


# --- кеш проверок -----------------------------------------------------------

_cache_lock = threading.Lock()
_verify_cache = {}


def reset_cache() -> None:
    """Забыть результаты прошлых проверок (нужно тестам)."""
    with _cache_lock:
        _verify_cache.clear()


# --- устройство -------------------------------------------------------------


def machine_id() -> str:
    """Стабильный обезличенный идентификатор компьютера.

    sha256 от номера железа и имени компьютера, первые 16 hex. Персональных
    данных не содержит и обратно к имени/адресу не раскручивается.
    """
    try:
        node = uuid.getnode()
    except Exception:
        node = 0
    try:
        name = socket.gethostname() or os.environ.get("COMPUTERNAME", "")
    except Exception:
        name = os.environ.get("COMPUTERNAME", "")
    raw = f"{_RECORD_SALT}|{node}|{name}".encode("utf-8", "replace")
    return hashlib.sha256(raw).hexdigest()[:16]


def _check_device(data: dict) -> None:
    """Ключ с полем mid должен подходить именно к этому компьютеру."""
    bound = data.get("mid")
    if not isinstance(bound, str) or not bound.strip():
        return  # ключ без привязки — работает где угодно
    bound = bound.strip().lower()
    local = machine_id()
    if bound != local:
        raise LicenseError(
            "Ключ выпущен для другого устройства: "
            f"ожидается mid={bound}, а этот компьютер mid={local}. "
            "Попросите у продавца ключ для вашей машины."
        )


# --- запись файлов ----------------------------------------------------------


def _app_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / APP_DIR


def _now() -> date:
    return datetime.now().date()


def _atomic_write(path: Path, text: str) -> None:
    """Пишет файл целиком через временный файл и os.replace.

    Так на диске никогда не остаётся наполовину записанный JSON: читатель
    видит либо старое содержимое, либо новое.
    """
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


def _record_digest(payload: dict) -> str:
    body = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256((_RECORD_SALT + "\x1f" + body).encode("utf-8")).hexdigest()


def _seal(payload: dict) -> dict:
    """Добавляет к записи хэш её содержимого."""
    record = {k: v for k, v in payload.items() if k != "guard"}
    record["guard"] = _record_digest(record)
    return record


def _version_of(data: dict) -> int:
    try:
        return int(data.get("v") or 1)
    except (TypeError, ValueError):
        return 1


def _unseal(record: dict) -> tuple:
    """Возвращает (данные без хэша, признак целостности).

    Записи первой версии (без ``guard``) принимаются ради ключей, уже
    активированных старыми сборками. Современная запись без хэша или с
    несовпавшим хэшем считается испорченной или подменённой.
    """
    data = {k: v for k, v in record.items() if k != "guard"}
    guard = record.get("guard")
    if not guard:
        return data, _version_of(data) < RECORD_VERSION
    return data, _record_digest(data) == str(guard)


def _read_json_record(path: Path) -> Optional[dict]:
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    try:
        record = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return record if isinstance(record, dict) else None


# --- файл лицензии ----------------------------------------------------------


def _license_path() -> Path:
    return _app_dir() / LICENSE_FILE


def save_key(key: str) -> None:
    """Сохраняет активированный ключ вместе с хэшем записи."""
    record = {
        "v": RECORD_VERSION,
        "key": "".join(str(key).split()),
        "mid": machine_id(),
    }
    try:
        _atomic_write(
            _license_path(),
            json.dumps(_seal(record), ensure_ascii=False, indent=2),
        )
    except OSError as exc:
        raise LicenseError(
            "Не удалось сохранить ключ: папка данных BRUT недоступна для записи."
        ) from exc


def _load_license() -> tuple:
    """Ключ из файла и признак целостности записи."""
    record = _read_json_record(_license_path())
    if record is None:
        return "", True
    data, intact = _unseal(record)
    key = data.get("key")
    if not isinstance(key, str):
        return "", intact
    return "".join(key.split()), intact


def _stored_key() -> str:
    return _load_license()[0]


# --- файл состояния ---------------------------------------------------------


def _parse_day(value) -> Optional[date]:
    if not value:
        return None
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _read_state() -> dict:
    record = _read_json_record(_app_dir() / STATE_FILE)
    if record is None:
        return {}
    data, intact = _unseal(record)
    if not intact:
        # Файл состояния правили извне: считаем, что его нет. Это так же
        # безопасно, как удаление файла, но не роняет приложение.
        return {}
    return data


def _write_state(state: dict) -> None:
    try:
        _atomic_write(
            _app_dir() / STATE_FILE,
            json.dumps(_seal(state), ensure_ascii=False, indent=2),
        )
    except OSError:
        return


def _trusted_day() -> tuple:
    """«Сегодня» с защитой от отката часов, и прочитанное состояние."""
    state = _read_state()
    today = _now()
    seen = _parse_day(state.get("last_seen"))
    if seen and seen > today:
        today = seen  # часы откатили назад — верим максимальной замеченной дате
    state["last_seen"] = today.isoformat()
    _write_state(state)
    return today, state


def _trial_start(today: Optional[date] = None, state: Optional[dict] = None) -> tuple:
    """Дата первого запуска и «сегодня» с защитой от отката часов."""
    if state is None:
        state = _read_state()
    if today is None:
        today, state = _trusted_day()

    started_date = _parse_day(state.get("trial_start"))
    seen_date = _parse_day(state.get("last_seen"))
    if started_date is None:
        started_date = today
    if seen_date and seen_date > today:
        today = seen_date
    if today < started_date:
        today = started_date

    state["trial_start"] = started_date.isoformat()
    state["last_seen"] = max(today, seen_date or today).isoformat()
    _write_state(state)
    return started_date, today


# --- проверка ключа ---------------------------------------------------------


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _public_key():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if not PUBLIC_KEY_B64:
        raise LicenseError("В сборку не встроен публичный ключ лицензий.")
    raw = _b64decode(PUBLIC_KEY_B64)
    return Ed25519PublicKey.from_public_bytes(raw)


def _verify_uncached(text: str) -> dict:
    if text.count(".") != 1:
        raise LicenseError("Ключ повреждён: ожидается формат XXXXX.XXXXX.")
    payload_b64, signature_b64 = text.split(".")
    try:
        payload_raw = _b64decode(payload_b64)
        signature = _b64decode(signature_b64)
    except (binascii.Error, ValueError) as exc:
        raise LicenseError("Ключ повреждён: неверная кодировка.") from exc
    try:
        _public_key().verify(signature, payload_raw)
    except Exception as exc:  # InvalidSignature
        raise LicenseError("Ключ недействителен: подпись не совпадает.") from exc
    try:
        data = json.loads(payload_raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LicenseError("Ключ повреждён: нечитаемые данные.") from exc
    if not isinstance(data, dict):
        raise LicenseError("Ключ повреждён: неверный формат данных.")
    return data


def verify_key(key: str, check_device: bool = True) -> dict:
    """Проверяет подпись, формат и привязку к устройству.

    Результат (и текст ошибки) запоминается на процесс: подпись Ed25519
    проверяется не больше одного раза для одного и того же ключа.
    ``check_device=False`` нужен инструменту продавца, который проверяет ключи
    на своей машине.
    """
    text = "".join(str(key).split())
    token = (text, machine_id() if check_device else "")
    with _cache_lock:
        cached = _verify_cache.get(token)
    if cached is not None:
        kind, payload = cached
        if kind == "err":
            raise LicenseError(payload)
        return dict(payload)

    try:
        data = _verify_uncached(text)
        if check_device:
            _check_device(data)
    except LicenseError as exc:
        message = str(exc)
        with _cache_lock:
            _verify_cache[token] = ("err", message)
        raise LicenseError(message) from None
    except Exception:
        message = "Не удалось проверить ключ: внутренняя ошибка проверки."
        with _cache_lock:
            _verify_cache[token] = ("err", message)
        raise LicenseError(message) from None

    with _cache_lock:
        _verify_cache[token] = ("ok", dict(data))
    return dict(data)


def _parse_expires(data: dict) -> Optional[date]:
    raw = data.get("exp")
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw), "%Y-%m-%d").date()
    except ValueError as exc:
        raise LicenseError("Ключ повреждён: неверная дата окончания.") from exc


def _info_from_data(data: dict, today: Optional[date] = None) -> LicenseInfo:
    """Данные ключа -> состояние для интерфейса.

    ``today`` передаётся из ``current()`` как максимальная замеченная дата,
    чтобы откат часов не продлевал подписку. Без него берётся системная дата.
    """
    expires = _parse_expires(data)
    today = today or _now()
    days_left = (expires - today).days if expires else 0
    valid = expires is None or days_left >= 0
    return LicenseInfo(
        plan=str(data.get("plan", "pro")),
        email=str(data.get("email", "")),
        expires=expires,
        days_left=max(0, days_left),
        valid=valid,
        trial=False,
        reason="" if valid else "Срок действия ключа истёк.",
    )


# --- публичный интерфейс ----------------------------------------------------


def activate(key: str) -> LicenseInfo:
    """Проверяет ключ и запоминает его. Бросает LicenseError при ошибке."""
    data = verify_key(key)
    today, _ = _trusted_day()
    info = _info_from_data(data, today)
    if not info.valid:
        raise LicenseError(info.reason)
    save_key(key)
    return info


def current() -> LicenseInfo:
    """Текущее состояние: ключ, иначе пробный период, иначе бесплатный режим."""
    try:
        today, state = _trusted_day()
    except Exception:
        today, state = _now(), {}

    key, intact = _load_license()
    if key:
        if not intact:
            return LicenseInfo(
                plan="free", valid=False, trial=False,
                reason="Файл лицензии повреждён или подменён. Активируйте ключ заново.",
            )
        try:
            data = verify_key(key)
        except LicenseError as exc:
            return LicenseInfo(
                plan="free", valid=False, trial=False,
                reason=f"Сохранённый ключ недействителен: {exc}",
            )
        except Exception:
            return LicenseInfo(
                plan="free", valid=False, trial=False,
                reason="Сохранённый ключ недействителен: ошибка проверки.",
            )
        try:
            return _info_from_data(data, today)
        except LicenseError as exc:
            return LicenseInfo(
                plan="free", valid=False, trial=False,
                reason=f"Сохранённый ключ недействителен: {exc}",
            )

    try:
        started, today = _trial_start(today, state)
    except Exception:
        started, today = today, today
    used = (today - started).days
    left = TRIAL_DAYS - used
    if left > 0:
        return LicenseInfo(
            plan="trial",
            days_left=left,
            valid=True,
            trial=True,
            expires=started + timedelta(days=TRIAL_DAYS),
        )
    return LicenseInfo(
        plan="free",
        valid=False,
        trial=False,
        reason="Пробный период закончился. Активируйте ключ.",
    )


def status_line(info: Optional[LicenseInfo] = None) -> str:
    """Короткая строка для шапки и журнала."""
    info = info or current()
    if info.is_pro:
        tail = f", осталось {info.days_left} дн." if info.expires else ""
        return f"Подписка PRO{tail}"
    if info.trial:
        return f"Пробный период: осталось {info.days_left} дн."
    return (
        f"Бесплатная версия: до {FREE_CLIP_LIMIT} клипов за запуск, "
        "без баннера и UI-кита"
    )
