"""Тесты клиента онлайн-активации BRUT: сеть, кеш токена, grace-период.

Реальной сети нет: urllib.request.urlopen подменяется заглушкой, а папка
данных — временным каталогом, поэтому настоящий %LOCALAPPDATA%\\BRUT не
изменяется (это проверяет отдельный тест).
"""

import io
import json
import os
import re
import socket
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from brand import activation, licensing

SERVER = "https://license.example.ru/api"


class FakeResponse:
    """Минимальный ответ urlopen: контекстный менеджер с read()."""

    def __init__(self, payload, status=200):
        if isinstance(payload, bytes):
            self._body = payload
        else:
            self._body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.status = status

    def read(self):
        return self._body

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class FakeUrlOpen:
    """Заглушка вместо сети: запоминает запросы и отдаёт заданный ответ."""

    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def __call__(self, request, **kwargs):
        self.calls.append({"url": request.full_url, "request": request, "kwargs": kwargs})
        if self.error is not None:
            raise self.error
        return self.response

    @property
    def only(self):
        return self.calls[0]

    def body(self, index=0):
        return json.loads(self.calls[index]["request"].data.decode("utf-8"))


def http_error(code, payload=None, reason="Forbidden"):
    fp = io.BytesIO(payload if isinstance(payload, bytes) else
                    json.dumps(payload or {}, ensure_ascii=False).encode("utf-8"))
    return urllib.error.HTTPError(SERVER, code, reason, None, fp)


class ActivationTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(mock.patch.stopall)
        self.dir = Path(self.temp.name)
        mock.patch.object(activation, "_app_dir", lambda: self.dir).start()

    def urlopen(self, response=None, error=None):
        fake = FakeUrlOpen(response=response, error=error)
        mock.patch.object(urllib.request, "urlopen", fake).start()
        return fake

    def token_path(self) -> Path:
        return self.dir / activation.TOKEN_FILE

    def write_token(self, **record):
        record.setdefault("v", activation.TOKEN_VERSION)
        self.token_path().write_text(
            json.dumps(record, ensure_ascii=False), encoding="utf-8"
        )

    def temp_files(self):
        return [p.name for p in self.dir.iterdir() if p.suffix == ".tmp"]


class ActivateOnlineTests(ActivationTestCase):
    def test_successful_activation_returns_parsed_answer(self):
        fake = self.urlopen(
            FakeResponse({"ok": True, "token": "tok-1", "expires": "2099-01-31",
                          "plan": "pro"})
        )
        data = activation.activate_online("KEY.ONE", SERVER, timeout=3.0)
        self.assertEqual(data["plan"], "pro")
        self.assertEqual(data["token"], "tok-1")
        self.assertEqual(fake.only["url"], SERVER + "/activate")
        self.assertEqual(fake.only["request"].get_method(), "POST")
        self.assertEqual(fake.only["kwargs"]["timeout"], 3.0)
        self.assertIn("application/json", fake.only["request"].get_header("Content-type"))

    def test_request_contains_key_and_machine_id_from_licensing(self):
        fake = self.urlopen(FakeResponse({"ok": True}))
        with mock.patch.object(licensing, "machine_id", return_value="mid-from-licensing"):
            activation.activate_online("KEY.ONE", SERVER)
        body = fake.body()
        self.assertEqual(body, {"key": "KEY.ONE", "machine_id": "mid-from-licensing"})

    def test_key_is_normalised(self):
        fake = self.urlopen(FakeResponse({"ok": True}))
        activation.activate_online("  KEY.ONE\n ", SERVER)
        self.assertEqual(fake.body()["key"], "KEY.ONE")

    def test_server_url_trailing_slash_is_handled(self):
        fake = self.urlopen(FakeResponse({"ok": True}))
        activation.activate_online("KEY.ONE", SERVER + "/")
        self.assertEqual(fake.only["url"], SERVER + "/activate")

    def test_successful_activation_caches_token(self):
        self.urlopen(FakeResponse({"token": "tok-2", "expires": "2099-02-03"}))
        activation.activate_online("KEY.ONE", SERVER)
        record = activation.load_token()
        self.assertEqual(record["token"], "tok-2")
        self.assertEqual(record["expires"], "2099-02-03")
        self.assertEqual(record["server_url"], SERVER)

    def test_http_403_revoked_gives_readable_error(self):
        self.urlopen(error=http_error(403, {"error": "revoked"}))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", SERVER)
        message = str(ctx.exception)
        self.assertIn("отозван", message)
        self.assertIn("403", message)

    def test_http_403_without_body_is_reported(self):
        self.urlopen(error=http_error(403, b"<html>forbidden</html>"))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", SERVER)
        self.assertIn("HTTP 403", str(ctx.exception))

    def test_http_500_is_reported_as_temporary_problem(self):
        self.urlopen(error=http_error(500, {"error": "internal"}))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", SERVER)
        self.assertIn("временно недоступен", str(ctx.exception))

    def test_timeout_inside_url_error_is_reported(self):
        self.urlopen(error=urllib.error.URLError(socket.timeout("timed out")))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", SERVER, timeout=2.0)
        message = str(ctx.exception)
        self.assertIn("не ответил", message)
        self.assertIn("2", message)

    def test_direct_timeout_exception_is_wrapped(self):
        self.urlopen(error=TimeoutError("timed out"))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", SERVER)
        self.assertIn("не ответил", str(ctx.exception))

    def test_no_network_is_reported(self):
        self.urlopen(error=urllib.error.URLError(OSError("getaddrinfo failed")))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", SERVER)
        message = str(ctx.exception)
        self.assertIn("Нет связи с сервером активации", message)
        self.assertIn("интернет", message)

    def test_broken_json_is_reported(self):
        self.urlopen(FakeResponse(b"<html>\xd0\xbe\xd1\x88\xd0\xb8\xd0\xb1\xd0\xba\xd0\xb0"))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", SERVER)
        self.assertIn("некорректный ответ", str(ctx.exception))

    def test_non_utf8_body_is_reported(self):
        self.urlopen(FakeResponse(b"\xff\xfe\x00broken"))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", SERVER)
        self.assertIn("некорректный ответ", str(ctx.exception))

    def test_empty_body_is_reported(self):
        self.urlopen(FakeResponse(b"   "))
        with self.assertRaises(activation.ActivationError):
            activation.activate_online("KEY.ONE", SERVER)

    def test_json_array_instead_of_object_is_reported(self):
        self.urlopen(FakeResponse(b"[1, 2, 3]"))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", SERVER)
        self.assertIn("неожиданный ответ", str(ctx.exception))

    def test_error_field_in_http_200_is_treated_as_refusal(self):
        self.urlopen(FakeResponse({"error": "device_limit"}))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", SERVER)
        self.assertIn("другом устройстве", str(ctx.exception))

    def test_empty_key_does_not_touch_network(self):
        fake = self.urlopen(FakeResponse({"ok": True}))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("   ", SERVER)
        self.assertIn("ключ", str(ctx.exception).lower())
        self.assertEqual(fake.calls, [])

    def test_empty_server_url_does_not_touch_network(self):
        fake = self.urlopen(FakeResponse({"ok": True}))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", "")
        self.assertIn("адрес сервера", str(ctx.exception).lower())
        self.assertEqual(fake.calls, [])

    def test_bad_server_scheme_is_reported(self):
        fake = self.urlopen(FakeResponse({"ok": True}))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.activate_online("KEY.ONE", "license.example.ru")
        self.assertIn("http://", str(ctx.exception))
        self.assertEqual(fake.calls, [])

    def test_activation_error_is_runtime_error(self):
        self.assertTrue(issubclass(activation.ActivationError, RuntimeError))

    def test_response_without_token_is_returned_as_is(self):
        self.urlopen(FakeResponse({"ok": True, "plan": "pro"}))
        data = activation.activate_online("KEY.ONE", SERVER)
        self.assertEqual(data["plan"], "pro")
        self.assertFalse(self.token_path().exists())


class HeartbeatTests(ActivationTestCase):
    def test_heartbeat_posts_token(self):
        fake = self.urlopen(FakeResponse({"ok": True, "expires": "2099-03-01"}))
        data = activation.heartbeat("tok-9", SERVER, timeout=1.5)
        self.assertTrue(data["ok"])
        self.assertEqual(fake.only["url"], SERVER + "/heartbeat")
        self.assertEqual(fake.only["request"].get_method(), "POST")
        self.assertEqual(fake.body(), {"token": "tok-9"})

    def test_heartbeat_refreshes_cached_token(self):
        self.urlopen(FakeResponse({"ok": True, "token": "tok-new", "expires": "2099-04-01"}))
        activation.heartbeat("tok-old", SERVER)
        record = activation.load_token()
        self.assertEqual(record["token"], "tok-new")
        self.assertEqual(record["expires"], "2099-04-01")

    def test_heartbeat_without_new_token_keeps_it_and_moves_saved_at(self):
        activation.save_token("tok-old", "2099-04-01", SERVER)
        before = activation.load_token()["saved_at"]
        self.urlopen(FakeResponse({"ok": True}))
        with mock.patch.object(activation.time, "time", return_value=before + 3600):
            activation.heartbeat("tok-old", SERVER)
        record = activation.load_token()
        self.assertEqual(record["token"], "tok-old")
        self.assertAlmostEqual(record["saved_at"], before + 3600, places=3)

    def test_heartbeat_network_error_is_wrapped(self):
        self.urlopen(error=urllib.error.URLError(OSError("unreachable")))
        with self.assertRaises(activation.ActivationError) as ctx:
            activation.heartbeat("tok-9", SERVER)
        self.assertIn("Нет связи", str(ctx.exception))

    def test_heartbeat_without_token_does_not_touch_network(self):
        fake = self.urlopen(FakeResponse({"ok": True}))
        with self.assertRaises(activation.ActivationError):
            activation.heartbeat("", SERVER)
        self.assertEqual(fake.calls, [])


class TokenCacheTests(ActivationTestCase):
    def test_save_and_load_roundtrip(self):
        record = activation.save_token("tok-3", "2099-05-06", SERVER)
        self.assertIsNotNone(record)
        loaded = activation.load_token()
        self.assertEqual(loaded["token"], "tok-3")
        self.assertEqual(loaded["expires"], "2099-05-06")
        self.assertEqual(loaded["server_url"], SERVER)
        self.assertIsInstance(loaded["saved_at"], float)

    def test_expires_accepts_date_and_datetime_and_epoch(self):
        tail = datetime(2099, 7, 8, 12, 30)
        activation.save_token("a", tail, SERVER)
        self.assertEqual(activation.load_token()["expires"], "2099-07-08")
        activation.save_token("b", date(2099, 7, 9), SERVER)
        self.assertEqual(activation.load_token()["expires"], "2099-07-09")
        epoch = datetime(2099, 7, 10, 12, 0).timestamp()
        activation.save_token("c", epoch, SERVER)
        self.assertEqual(activation.load_token()["expires"], "2099-07-10")

    def test_unparsable_expires_becomes_null(self):
        activation.save_token("tok", "когда-нибудь", SERVER)
        self.assertIsNone(activation.load_token()["expires"])

    def test_empty_token_writes_nothing(self):
        self.assertIsNone(activation.save_token("", "2099-01-01", SERVER))
        self.assertFalse(self.token_path().exists())

    def test_load_without_file_returns_empty_dict(self):
        self.assertEqual(activation.load_token(), {})

    def test_corrupt_token_file_is_ignored(self):
        for payload in (b"\xff\xfe not utf8", b"{not json", b"[1, 2]", b"null", b"{}"):
            with self.subTest(payload=payload):
                self.token_path().write_bytes(payload)
                self.assertEqual(activation.load_token(), {})

    def test_token_without_token_field_is_ignored(self):
        self.write_token(saved_at=activation.time.time(), expires="2099-01-01")
        self.assertEqual(activation.load_token(), {})

    def test_token_file_is_written_atomically_and_leaves_no_temp(self):
        activation.save_token("tok-4", "2099-01-01", SERVER)
        record = json.loads(self.token_path().read_text(encoding="utf-8"))
        self.assertEqual(record["token"], "tok-4")
        self.assertEqual(record["v"], activation.TOKEN_VERSION)
        self.assertEqual(self.temp_files(), [])

    def test_failed_replace_keeps_old_token_and_cleans_temp(self):
        activation.save_token("old", "2099-01-01", SERVER)
        before = self.token_path().read_bytes()
        with mock.patch.object(activation.os, "replace", side_effect=OSError("нет места")):
            self.assertIsNone(activation.save_token("new", "2099-02-02", SERVER))
        self.assertEqual(self.token_path().read_bytes(), before)
        self.assertEqual(self.temp_files(), [])

    def test_save_returns_none_when_folder_unwritable(self):
        with mock.patch.object(activation, "_atomic_write", side_effect=OSError("нет прав")):
            self.assertIsNone(activation.save_token("tok", None, SERVER))
        self.assertFalse(self.token_path().exists())

    def test_clear_token_removes_file(self):
        activation.save_token("tok", "2099-01-01", SERVER)
        self.assertTrue(activation.clear_token())
        self.assertEqual(activation.load_token(), {})
        self.assertTrue(activation.clear_token())  # повторно — не ошибка

    def test_real_localappdata_is_not_touched(self):
        real_root = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
        if not real_root:
            self.skipTest("нет %LOCALAPPDATA% в окружении")
        real_path = Path(real_root) / activation.APP_DIR / activation.TOKEN_FILE
        before = real_path.read_bytes() if real_path.exists() else None
        activation.save_token("tok-test", "2099-01-01", SERVER)
        activation.decide()
        after = real_path.read_bytes() if real_path.exists() else None
        self.assertEqual(before, after)
        self.assertEqual(activation.load_token()["token"], "tok-test")


class FreshnessTests(ActivationTestCase):
    def test_fresh_recent_token(self):
        activation.save_token("tok", "2099-01-01", SERVER)
        self.assertTrue(activation.token_is_fresh())
        self.assertTrue(activation.token_is_fresh(7))

    def test_old_token_is_not_fresh(self):
        now = datetime(2026, 5, 20, 12, 0)
        saved = (now - timedelta(days=10)).timestamp()
        self.write_token(token="tok", expires="2099-01-01", saved_at=saved,
                         server_url=SERVER)
        self.assertFalse(activation.token_is_fresh(now=now))
        self.assertFalse(activation.token_is_fresh(7, now=now))

    def test_max_age_days_is_respected(self):
        now = datetime(2026, 5, 20, 12, 0)
        saved = (now - timedelta(days=3)).timestamp()
        self.write_token(token="tok", expires="2099-01-01", saved_at=saved)
        self.assertTrue(activation.token_is_fresh(7, now=now))
        self.assertFalse(activation.token_is_fresh(2, now=now))

    def test_expired_token_is_not_fresh(self):
        now = datetime(2026, 5, 20, 12, 0)
        self.write_token(token="tok", expires="2026-05-19",
                         saved_at=(now - timedelta(hours=1)).timestamp())
        self.assertFalse(activation.token_is_fresh(now=now))

    def test_no_token_is_not_fresh(self):
        self.assertFalse(activation.token_is_fresh())
        self.assertFalse(activation.token_is_fresh(30))

    def test_future_saved_at_does_not_break_freshness(self):
        now = datetime(2026, 5, 20, 12, 0)
        self.write_token(token="tok", expires="2099-01-01",
                         saved_at=(now + timedelta(days=5)).timestamp())
        self.assertTrue(activation.token_is_fresh(now=now))


class DecideTests(ActivationTestCase):
    def test_no_token_state(self):
        result = activation.decide()
        self.assertEqual(result["state"], "no_token")
        self.assertEqual(result["days_left"], 0)
        self.assertIn("ключ", result["message"])

    def test_online_ok_state(self):
        now = datetime(2026, 5, 20, 12, 0)
        activation.save_token("tok", "2026-06-19", SERVER)
        with mock.patch.object(activation.time, "time", return_value=now.timestamp()):
            result = activation.decide(now=now, server_ok=True)
        self.assertEqual(result["state"], "online_ok")
        self.assertEqual(result["days_left"], 30)
        self.assertIn("подтвердил", result["message"])

    def test_online_ok_without_known_expiry(self):
        activation.save_token("tok", None, SERVER)
        result = activation.decide(server_ok=True)
        self.assertEqual(result["state"], "online_ok")
        self.assertEqual(result["days_left"], activation.GRACE_DAYS)

    def test_grace_state_inside_grace_period(self):
        now = datetime(2026, 5, 20, 12, 0)
        self.write_token(token="tok", expires="2099-01-01",
                         saved_at=(now - timedelta(days=2)).timestamp(),
                         server_url=SERVER)
        result = activation.decide(now=now, server_ok=False)
        self.assertEqual(result["state"], "grace")
        self.assertEqual(result["days_left"], 5)
        self.assertIn("недоступен", result["message"])

    def test_grace_state_is_default_without_network_probe(self):
        now = datetime(2026, 5, 20, 12, 0)
        activation.save_token("tok", "2099-01-01", SERVER)
        with mock.patch.object(activation.time, "time", return_value=now.timestamp()):
            result = activation.decide(now=now)
        self.assertEqual(result["state"], "grace")
        self.assertEqual(result["days_left"], activation.GRACE_DAYS)

    def test_expired_state_after_grace_period(self):
        now = datetime(2026, 5, 20, 12, 0)
        self.write_token(token="tok", expires="2099-01-01",
                         saved_at=(now - timedelta(days=20)).timestamp())
        result = activation.decide(now=now, server_ok=False)
        self.assertEqual(result["state"], "expired")
        self.assertEqual(result["days_left"], 0)
        message = result["message"].lower()
        self.assertIn("нет связи с сервером, продлите проверку", message)

    def test_expired_state_when_key_expiry_passed(self):
        now = datetime(2026, 5, 20, 12, 0)
        activation.save_token("tok", "2026-05-01", SERVER)
        with mock.patch.object(activation.time, "time", return_value=now.timestamp()):
            result = activation.decide(now=now, server_ok=True)
        self.assertEqual(result["state"], "expired")
        self.assertIn("истёк", result["message"])

    def test_custom_grace_days(self):
        now = datetime(2026, 5, 20, 12, 0)
        self.write_token(token="tok", expires="2099-01-01",
                         saved_at=(now - timedelta(days=4)).timestamp())
        self.assertEqual(activation.decide(now=now, grace_days=10)["state"], "grace")
        self.assertEqual(activation.decide(now=now, grace_days=3)["state"], "expired")

    def test_decide_does_not_raise_on_corrupt_cache(self):
        self.token_path().write_bytes(b"\xff\xfe broken")
        for kwargs in ({}, {"server_ok": True}, {"server_ok": False}):
            with self.subTest(**kwargs):
                result = activation.decide(**kwargs)
                self.assertEqual(result["state"], "no_token")
                self.assertIn("message", result)

    def test_decide_result_has_exactly_promised_fields(self):
        activation.save_token("tok", "2099-01-01", SERVER)
        result = activation.decide(server_ok=True)
        self.assertEqual(set(result), {"state", "days_left", "message"})
        self.assertIsInstance(result["message"], str)

    def test_decide_accepts_date_objects(self):
        activation.save_token("tok", "2099-01-01", SERVER)
        result = activation.decide(now=date.today())
        self.assertIn(result["state"], {"grace", "online_ok"})


class NoSecretsTests(ActivationTestCase):
    def test_module_has_no_hardcoded_server(self):
        self.assertEqual(activation.DEFAULT_SERVER_URL, "")
        source = Path(activation.__file__).read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}", source),
            "в модуле не должно быть зашитого адреса сервера",
        )
        self.assertNotIn("token=", source)


if __name__ == "__main__":
    unittest.main()
