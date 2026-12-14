"""Сервер активации подписки BRUT (отдельный сервис для VPS).

Зачем нужен. Офлайн-проверка в :mod:`brand.licensing` умеет только «ключ подписан —
значит действителен, срок истёк — значит нет». Отозвать уже выданный ключ офлайн нельзя,
а один ключ технически можно поставить на десяток машин. Этот сервис закрывает оба
пробела: он знает, какие ключи выданы и не отозваны, и сколько устройств активировал
каждый ключ.

Состав:

* SQLite рядом с сервером (путь можно задать переменной ``BRUT_DB``). Таблицы
  ``licenses`` (выданные ключи) и ``activations`` (устройства на ключ, с уникальностью
  «ключ + устройство»), поэтому повторная активация того же компьютера идемпотентна;
* три POST-эндпоинта — ``/activate``, ``/heartbeat``, ``/admin/revoke``;
* токен доступа — HMAC-SHA256 по секрету сервера ``BRUT_SECRET``, формат
  ``base64url(payload).base64url(sig)``. Приложение носит токен с собой и время от
  времени дёргает ``/heartbeat``: так отзыв ключа доезжает до покупателя, когда он
  онлайн.

Запуск на сервере (ключи наполняются продавцом, отдельной админки нет)::

    set BRUT_SECRET=<длинная случайная строка>
    set BRUT_ADMIN_SECRET=<другая строка, только для отзыва>
    python tools/license_server.py --host 0.0.0.0 --port 8080

Добавить ключ в базу можно из питона::

    from tools.license_server import init_db, register_license
    init_db("licenses.sqlite3")
    register_license("licenses.sqlite3", "<ключ>", email="buyer@mail.ru", days=30)

Честно об ограничениях. Это не DRM: клиент на Python можно распаковать и обойти
проверку. Сервер защищает от перепродажи одного ключа на много машин и даёт отзыв —
ровно то, чего не может офлайн-проверка. Секреты сервера в ответы не попадают,
ключи целиком в журнал не пишутся (только ``key_id`` — хэш ключа).
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import sqlite3
import sys
import threading
from contextlib import closing
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

APP_NAME = "BRUT license server"
DEFAULT_DB_NAME = "licenses.sqlite3"
DEFAULT_MAX_DEVICES = 2
MAX_BODY = 4096
MAX_KEY_LEN = 3072
MAX_MACHINE_LEN = 200
MAX_TOKEN_LEN = 2048
READ_TIMEOUT = 5.0
DB_TIMEOUT = 5.0

_TOKEN_SALT = "BRUT-token-v1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS licenses (
    key_id TEXT NOT NULL PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL DEFAULT '',
    expires TEXT,
    plan TEXT NOT NULL DEFAULT 'pro',
    revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS activations (
    key_id TEXT NOT NULL,
    machine_id TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    UNIQUE (key_id, machine_id)
);
CREATE INDEX IF NOT EXISTS activations_key ON activations (key_id);
"""


class RequestError(Exception):
    """Отказ, который нужно вернуть клиенту как JSON с ASCII-кодом."""

    def __init__(self, status, error, message=""):
        super().__init__(message or error)
        self.status = status
        self.error = error
        self.message = message


class TokenError(ValueError):
    """Токен испорчен, подделан или подписан другим секретом."""


# --- настройки ----------------------------------------------------------------


def _secret() -> str:
    return os.environ.get("BRUT_SECRET", "").strip()


def _admin_secret() -> str:
    return os.environ.get("BRUT_ADMIN_SECRET", "").strip()


def _max_devices() -> int:
    raw = os.environ.get("BRUT_MAX_DEVICES", "").strip()
    if not raw:
        return DEFAULT_MAX_DEVICES
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_MAX_DEVICES
    return value if value >= 1 else DEFAULT_MAX_DEVICES


def default_db_path() -> Path:
    """Путь по умолчанию: ``BRUT_DB``, иначе файл рядом с сервером."""
    raw = os.environ.get("BRUT_DB", "").strip()
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parent / DEFAULT_DB_NAME


# --- база ---------------------------------------------------------------------


def init_db(path) -> None:
    """Создаёт файл базы и таблицы (идемпотентно)."""
    db = Path(path)
    if db.parent and not db.parent.exists():
        db.parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect(db)) as conn, conn:
        conn.executescript(SCHEMA)


def _connect(path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=DB_TIMEOUT)
    conn.row_factory = sqlite3.Row
    return conn


def key_id_for(key: str) -> str:
    """Идентификатор ключа для журнала и базы — хэш, а не сам ключ."""
    normalized = _normalize_key(key)
    raw = ("brut-license-key\x1f" + normalized).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


def register_license(path, key: str, email: str = "", days: Optional[int] = None,
                     plan: str = "pro") -> str:
    """Выдаёт ключ в базе сервера. Возвращает ``key_id``.

    ``days=None`` — бессрочный ключ, ``days`` меньше нуля — ключ уже истёк.
    """
    normalized = _normalize_key(key)
    if not normalized:
        raise ValueError("пустой ключ")
    expires = ""
    if days is not None:
        expires = (datetime.now().date() + timedelta(days=int(days))).isoformat()
    kid = key_id_for(normalized)
    with closing(_connect(path)) as conn, conn:
        conn.execute(
            "INSERT INTO licenses (key_id, key, email, expires, plan, revoked)"
            " VALUES (?, ?, ?, ?, ?, 0)"
            " ON CONFLICT(key_id) DO UPDATE SET"
            " key = excluded.key, email = excluded.email,"
            " expires = excluded.expires, plan = excluded.plan",
            (kid, normalized, email.strip().lower(), expires, plan),
        )
    return kid


def _parse_date(value) -> Optional[date]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _is_expired(raw_expires, today: date) -> bool:
    """Пустая дата — бессрочный ключ, нечитаемая — считаем истекшим."""
    text = str(raw_expires or "").strip()
    if not text:
        return False
    parsed = _parse_date(text)
    return parsed is None or parsed < today


# --- токен --------------------------------------------------------------------


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _signing_text(key_id: str, machine_id: str, expires: str) -> bytes:
    return f"{_TOKEN_SALT}\x1f{key_id}\x1f{machine_id}\x1f{expires}".encode("utf-8")


def _signature(key_id: str, machine_id: str, expires: str, secret: str) -> bytes:
    return hmac.new(
        secret.encode("utf-8"),
        _signing_text(key_id, machine_id, expires),
        hashlib.sha256,
    ).digest()


def make_token(key_id: str, machine_id: str, expires: str, secret: str) -> str:
    """Токен ``base64url(payload).base64url(sig)`` для активированного устройства."""
    if not secret:
        raise ValueError("не задан BRUT_SECRET")
    payload = {"kid": key_id, "mid": machine_id, "exp": str(expires or "")}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    sig = _signature(key_id, machine_id, payload["exp"], secret)
    return f"{_b64e(raw)}.{_b64e(sig)}"


def parse_token(token: str, secret: str) -> dict:
    """Разбирает и проверяет токен. Возвращает ``{"kid", "mid", "exp"}``."""
    if not secret:
        raise TokenError("не задан BRUT_SECRET")
    if not isinstance(token, str) or token.count(".") != 1:
        raise TokenError("ожидается формат payload.signature")
    payload_b64, sig_b64 = token.split(".")
    try:
        raw = _b64d(payload_b64)
        signature = _b64d(sig_b64)
    except (ValueError, TypeError) as exc:
        raise TokenError("неверная кодировка токена") from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise TokenError("нечитаемые данные токена") from exc
    if not isinstance(payload, dict):
        raise TokenError("неверный формат токена")
    key_id = payload.get("kid")
    machine_id = payload.get("mid")
    expires = payload.get("exp", "")
    if not isinstance(key_id, str) or not key_id.strip():
        raise TokenError("в токене нет идентификатора ключа")
    if not isinstance(machine_id, str) or not machine_id.strip():
        raise TokenError("в токене нет идентификатора устройства")
    if not isinstance(expires, str):
        raise TokenError("в токене неверный срок")
    expected = _signature(key_id, machine_id, expires, secret)
    if not hmac.compare_digest(expected, signature):
        raise TokenError("подпись токена не совпадает")
    return {"kid": key_id, "mid": machine_id, "exp": expires}


# --- обработчик ---------------------------------------------------------------


def _normalize_key(key) -> str:
    return "".join(str(key or "").split())


def _text_field(value, limit: int) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > limit:
        return None
    return text


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


class LicenseHandler(BaseHTTPRequestHandler):
    """POST-эндпоинты активации. Тесты поднимают его на 127.0.0.1:0."""

    server_version = "BRUTLicense/1.0"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    routes = {
        "/activate": "_handle_activate",
        "/heartbeat": "_handle_heartbeat",
        "/admin/revoke": "_handle_admin_revoke",
    }

    def setup(self):
        super().setup()
        try:
            self.connection.settimeout(READ_TIMEOUT)
        except OSError:
            pass

    def do_GET(self):
        self._dispatch()

    def do_POST(self):
        self._dispatch()

    def log_message(self, fmt, *args):
        sys.stderr.write("[license] %s %s\n" % (self.address_string(), fmt % args))

    def log_request(self, code="-", size="-"):
        sys.stderr.write("[license] %s %s -> %s\n" % (self.command, self.path, code))

    def _log_event(self, action: str, key_id: str, result: str) -> None:
        sys.stderr.write(
            "[license] %s key_id=%s result=%s\n" % (action, key_id or "-", result)
        )

    def _db(self):
        return getattr(self.server, "db_path", None) or default_db_path()

    # -- инфраструктура --

    def _dispatch(self) -> None:
        path = urlsplit(self.path).path
        if len(path) > 1:
            path = path.rstrip("/")
        name = self.routes.get(path)
        if name is None:
            self._send_json(404, {"ok": False, "error": "not_found",
                                  "message": "неизвестный эндпоинт"})
            return
        if self.command != "POST":
            self._send_json(400, {"ok": False, "error": "bad_request",
                                  "message": "используйте POST"})
            return
        try:
            getattr(self, name)()
        except RequestError as exc:
            self._send_json(exc.status, {"ok": False, "error": exc.error,
                                         "message": exc.message})
            self.close_connection = True
        except Exception as exc:  # внутренняя ошибка — не раскрываем деталей
            sys.stderr.write("[license] internal error: %s\n" % type(exc).__name__)
            self._send_json(500, {"ok": False, "error": "server_error",
                                  "message": "внутренняя ошибка сервера"})

    def _read_body(self) -> bytes:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise RequestError(400, "bad_request", "нет заголовка Content-Length")
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            raise RequestError(400, "bad_request", "неверный Content-Length") from None
        if length < 0:
            raise RequestError(400, "bad_request", "неверный Content-Length")
        if length > MAX_BODY:
            raise RequestError(400, "bad_request",
                               f"тело запроса больше {MAX_BODY} байт")
        chunks = []
        remaining = length
        while remaining > 0:
            chunk = self.rfile.read(min(4096, remaining))
            if not chunk:
                self.close_connection = True
                raise RequestError(400, "bad_request", "тело запроса оборвано")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _json_body(self) -> dict:
        raw = self._read_body()
        if not raw:
            raise RequestError(400, "bad_request", "пустое тело запроса")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise RequestError(400, "bad_request", "тело не является JSON") from None
        if not isinstance(data, dict):
            raise RequestError(400, "bad_request", "ожидается JSON-объект")
        return data

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _fail(self, status: int, error: str, message: str) -> None:
        self._send_json(status, {"ok": False, "error": error, "message": message})

    # -- /activate --

    def _handle_activate(self) -> None:
        secret = _secret()
        if not secret:
            self._log_event("activate", "", "not_configured")
            self._fail(403, "bad_request", "сервер не настроен: нет BRUT_SECRET")
            return
        data = self._json_body()
        key = _text_field(data.get("key"), MAX_KEY_LEN)
        machine_id = _text_field(data.get("machine_id"), MAX_MACHINE_LEN)
        if key is None or machine_id is None:
            raise RequestError(400, "bad_request",
                               "нужны непустые поля key и machine_id")

        key_text = _normalize_key(key)
        key_id = key_id_for(key_text)
        today = datetime.now().date()
        limit = _max_devices()

        with closing(_connect(self._db())) as conn, conn:
            row = conn.execute(
                "SELECT key, expires, revoked FROM licenses WHERE key_id = ?",
                (key_id,),
            ).fetchone()
            if row is None or not hmac.compare_digest(str(row["key"]), key_text):
                self._log_event("activate", key_id, "invalid_key")
                self._fail(403, "invalid_key",
                           "Ключ не найден. Проверьте ввод или обратитесь к продавцу.")
                return
            if int(row["revoked"] or 0):
                self._log_event("activate", key_id, "revoked")
                self._fail(403, "revoked", "Ключ отозван продавцом.")
                return
            expires = str(row["expires"] or "")
            if _is_expired(expires, today):
                self._log_event("activate", key_id, "expired")
                self._fail(403, "expired", "Срок действия ключа истёк.")
                return

            known = [r["machine_id"] for r in conn.execute(
                "SELECT machine_id FROM activations WHERE key_id = ?", (key_id,)
            ).fetchall()]
            now = _now_iso()
            if machine_id in known:
                conn.execute(
                    "UPDATE activations SET last_seen = ?"
                    " WHERE key_id = ? AND machine_id = ?",
                    (now, key_id, machine_id),
                )
                devices = len(known)
            else:
                if len(known) >= limit:
                    self._log_event("activate", key_id, "device_limit")
                    self._fail(
                        403,
                        "device_limit",
                        f"Ключ уже используется на {len(known)} устройствах из {limit}. "
                        "Освободите устройство или приобретите отдельный ключ.",
                    )
                    return
                conn.execute(
                    "INSERT OR IGNORE INTO activations"
                    " (key_id, machine_id, first_seen, last_seen) VALUES (?, ?, ?, ?)",
                    (key_id, machine_id, now, now),
                )
                devices = len(known) + 1

        token = make_token(key_id, machine_id, expires, secret)
        self._log_event("activate", key_id, "ok")
        self._send_json(200, {
            "ok": True,
            "token": token,
            "expires": expires or None,
            "devices": devices,
        })

    # -- /heartbeat --

    def _handle_heartbeat(self) -> None:
        secret = _secret()
        if not secret:
            self._fail(403, "bad_request", "сервер не настроен: нет BRUT_SECRET")
            return
        data = self._json_body()
        token = data.get("token")
        if not isinstance(token, str) or not token.strip() or len(token) > MAX_TOKEN_LEN:
            raise RequestError(400, "bad_request", "нужно поле token")
        try:
            payload = parse_token(token.strip(), secret)
        except TokenError:
            self._log_event("heartbeat", "", "bad_request")
            self._fail(400, "bad_request", "Токен повреждён или подделан.")
            return

        key_id = payload["kid"]
        today = datetime.now().date()
        with closing(_connect(self._db())) as conn, conn:
            row = conn.execute(
                "SELECT expires, revoked FROM licenses WHERE key_id = ?", (key_id,)
            ).fetchone()
            if row is None:
                self._log_event("heartbeat", key_id, "invalid_key")
                self._fail(403, "invalid_key", "Ключ не найден на сервере.")
                return
            if int(row["revoked"] or 0):
                self._log_event("heartbeat", key_id, "revoked")
                self._fail(403, "revoked", "Ключ отозван продавцом.")
                return
            expires = str(row["expires"] or "")
            if _is_expired(expires, today):
                self._log_event("heartbeat", key_id, "expired")
                self._fail(403, "expired", "Срок действия ключа истёк.")
                return
            conn.execute(
                "UPDATE activations SET last_seen = ?"
                " WHERE key_id = ? AND machine_id = ?",
                (_now_iso(), key_id, payload["mid"]),
            )

        self._log_event("heartbeat", key_id, "ok")
        self._send_json(200, {"ok": True, "expires": expires or None})

    # -- /admin/revoke --

    def _handle_admin_revoke(self) -> None:
        expected = _admin_secret()
        data = self._json_body()
        given = data.get("secret")
        if not expected:
            self._log_event("revoke", "", "not_configured")
            self._fail(403, "forbidden", "админ-доступ не настроен: нет BRUT_ADMIN_SECRET")
            return
        if not isinstance(given, str) or not hmac.compare_digest(expected, given.strip()):
            self._log_event("revoke", "", "forbidden")
            self._fail(403, "forbidden", "неверный админ-секрет")
            return
        key = _text_field(data.get("key"), MAX_KEY_LEN)
        if key is None:
            raise RequestError(400, "bad_request", "нужно поле key")

        key_id = key_id_for(_normalize_key(key))
        with closing(_connect(self._db())) as conn, conn:
            row = conn.execute(
                "SELECT revoked FROM licenses WHERE key_id = ?", (key_id,)
            ).fetchone()
            if row is None:
                self._log_event("revoke", key_id, "invalid_key")
                self._fail(404, "invalid_key", "Ключ не найден в базе.")
                return
            conn.execute("UPDATE licenses SET revoked = 1 WHERE key_id = ?", (key_id,))

        self._log_event("revoke", key_id, "ok")
        self._send_json(200, {"ok": True, "key_id": key_id, "revoked": True})


# --- запуск -------------------------------------------------------------------


class LicenseServer(ThreadingHTTPServer):
    """HTTP-сервер с путём к базе: ``port=0`` — свободный порт (нужно тестам)."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, db_path=None):
        self.db_path = Path(db_path) if db_path else None
        super().__init__(address, LicenseHandler)


def create_server(host: str = "127.0.0.1", port: int = 0, db_path=None) -> LicenseServer:
    """Готовит сервер и таблицы. Порт 0 — операционная система выберет свободный."""
    target = Path(db_path) if db_path else default_db_path()
    init_db(target)
    return LicenseServer((host, int(port)), db_path=target)


create_app = create_server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--host", default="127.0.0.1", help="адрес прослушивания")
    parser.add_argument("--port", type=int, default=8080, help="порт (0 — свободный)")
    parser.add_argument("--db", default="", help="путь к базе, иначе BRUT_DB")
    args = parser.parse_args(argv)

    if not _secret():
        raise SystemExit("Не задан BRUT_SECRET: токены без него не проверить.")
    if len(_secret()) < 16:
        raise SystemExit("BRUT_SECRET слишком короткий: нужно не меньше 16 символов.")

    server = create_server(args.host, args.port, args.db or None)
    host, port = server.server_address[:2]
    print(f"{APP_NAME}: http://{host}:{port} (база: {server.db_path})")
    print(f"Лимит устройств на ключ: {_max_devices()}")
    if not _admin_secret():
        print("BRUT_ADMIN_SECRET не задан: /admin/revoke отвечает отказом.")
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\nОстановлено.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
