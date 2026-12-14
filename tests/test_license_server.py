"""Тесты сервера активации BRUT: локальный сервер, временная база, без сети.

Сервер поднимается в отдельном потоке на 127.0.0.1:0, адрес базы и секреты задаются
через ``mock.patch.dict(os.environ, ...)``. Ключи в базе создаются тестом напрямую:
сервер доверяет записи в ``licenses``, её наполняет продавец при выдаче ключа.
"""

import json
import os
import sqlite3
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from tools import license_server

SECRET = "test-server-secret-0123456789"
ADMIN_SECRET = "test-admin-secret-0123456789"


def _iso(days: int) -> str:
    return (datetime.now().date() + timedelta(days=days)).isoformat()


class LicenseServerTestCase(unittest.TestCase):
    max_devices = 2

    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.db_path = self.root / "licenses.sqlite3"
        self.env = {
            "BRUT_DB": str(self.db_path),
            "BRUT_SECRET": SECRET,
            "BRUT_ADMIN_SECRET": ADMIN_SECRET,
            "BRUT_MAX_DEVICES": str(self.max_devices),
        }
        self.env_patch = mock.patch.dict(os.environ, self.env)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

        self.server = license_server.create_server("127.0.0.1", 0, self.db_path)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)
        host, port = self.server.server_address[:2]
        self.base = f"http://{host}:{port}"

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    # -- помощники --

    def add_license(self, key, days=30, revoked=False, email="buyer@mail.ru",
                    plan="pro"):
        expires = _iso(days) if days is not None else ""
        key_id = license_server.key_id_for(key)
        with closing(sqlite3.connect(str(self.db_path))) as conn, conn:
            conn.execute(
                "INSERT INTO licenses (key_id, key, email, expires, plan, revoked)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (key_id, key, email, expires, plan, 1 if revoked else 0),
            )
        return key_id

    def count_activations(self, key) -> int:
        key_id = license_server.key_id_for(key)
        with closing(sqlite3.connect(str(self.db_path))) as conn, conn:
            return conn.execute(
                "SELECT COUNT(*) FROM activations WHERE key_id = ?", (key_id,)
            ).fetchone()[0]

    def post(self, path, payload=None, raw=None):
        body = raw if raw is not None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base + path,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8")), \
                    dict(response.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8")), dict(exc.headers)

    def activate(self, key, machine_id):
        return self.post("/activate", {"key": key, "machine_id": machine_id})


class ActivationTests(LicenseServerTestCase):
    def test_valid_key_activates_and_returns_token(self):
        key = "KEY-VALID-0001"
        self.add_license(key, days=30)

        status, body, headers = self.activate(key, "machine-a")

        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["devices"], 1)
        self.assertEqual(body["expires"], _iso(30))
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        payload = license_server.parse_token(body["token"], SECRET)
        self.assertEqual(payload["mid"], "machine-a")
        self.assertEqual(payload["kid"], license_server.key_id_for(key))
        self.assertEqual(self.count_activations(key), 1)

    def test_unknown_key_refused(self):
        status, body, _ = self.activate("KEY-NOBODY-0002", "machine-a")
        self.assertEqual(status, 403)
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"], "invalid_key")

    def test_expired_key_refused(self):
        key = "KEY-EXPIRED-0003"
        self.add_license(key, days=-1)

        status, body, _ = self.activate(key, "machine-a")

        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "expired")
        self.assertEqual(self.count_activations(key), 0)

    def test_perpetual_key_has_null_expires(self):
        key = "KEY-LIFETIME-0004"
        self.add_license(key, days=None)

        status, body, _ = self.activate(key, "machine-a")

        self.assertEqual(status, 200)
        self.assertIsNone(body["expires"])
        self.assertEqual(license_server.parse_token(body["token"], SECRET)["exp"], "")

    def test_repeat_activation_same_machine_is_idempotent(self):
        key = "KEY-REPEAT-0005"
        self.add_license(key)

        first = self.activate(key, "machine-a")
        second = self.activate(key, "machine-a")

        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 200)
        self.assertEqual(second[1]["devices"], 1)
        self.assertEqual(first[1]["token"], second[1]["token"])
        self.assertEqual(self.count_activations(key), 1)

    def test_third_device_hits_device_limit(self):
        key = "KEY-LIMIT-0006"
        self.add_license(key)

        self.assertEqual(self.activate(key, "machine-a")[1]["devices"], 1)
        self.assertEqual(self.activate(key, "machine-b")[1]["devices"], 2)
        status, body, _ = self.activate(key, "machine-c")

        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "device_limit")
        self.assertIn("2", body["message"])
        self.assertEqual(self.count_activations(key), 2)

    def test_device_limit_follows_environment(self):
        key = "KEY-LIMIT-ENV-0007"
        self.add_license(key)
        with mock.patch.dict(os.environ, {"BRUT_MAX_DEVICES": "1"}):
            self.assertEqual(self.activate(key, "machine-a")[1]["devices"], 1)
            status, body, _ = self.activate(key, "machine-b")
        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "device_limit")

    def test_bad_request_without_fields(self):
        status, body, _ = self.post("/activate", {"key": "x"})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "bad_request")

    def test_bad_request_on_non_json_body(self):
        status, body, _ = self.post("/activate", raw=b"not a json")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "bad_request")

    def test_unknown_endpoint_returns_404(self):
        status, body, _ = self.post("/nope", {})
        self.assertEqual(status, 404)
        self.assertEqual(body["error"], "not_found")

    def test_get_is_rejected(self):
        request = urllib.request.Request(self.base + "/activate", method="GET")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                status, body = response.status, json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            status, body = exc.code, json.loads(exc.read().decode())
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "bad_request")


class BodyLimitTests(LicenseServerTestCase):
    def test_oversized_body_refused(self):
        payload = {"key": "K" * 5000, "machine_id": "machine-a"}
        status, body, _ = self.post("/activate", payload)
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "bad_request")
        self.assertIn(str(license_server.MAX_BODY), body["message"])

    def test_large_body_does_not_touch_database(self):
        key = "KEY-BIG-0008"
        self.add_license(key)
        self.post("/activate", {"key": key, "machine_id": "machine-a",
                                "padding": "p" * 6000})
        self.assertEqual(self.count_activations(key), 0)


class HeartbeatTests(LicenseServerTestCase):
    def test_heartbeat_with_valid_token(self):
        key = "KEY-BEAT-0009"
        self.add_license(key, days=10)
        token = self.activate(key, "machine-a")[1]["token"]

        status, body, _ = self.post("/heartbeat", {"token": token})

        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["expires"], _iso(10))

    def test_heartbeat_with_corrupt_token(self):
        key = "KEY-BEAT-0010"
        self.add_license(key)
        token = self.activate(key, "machine-a")[1]["token"]
        payload_b64, sig_b64 = token.split(".")
        forged = payload_b64 + "." + ("A" if sig_b64[0] != "A" else "B") + sig_b64[1:]

        status, body, _ = self.post("/heartbeat", {"token": forged})

        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "bad_request")

    def test_heartbeat_with_garbage_token(self):
        for token in ("", "abc", "abc.def.ghi", "!!!.???"):
            with self.subTest(token=token):
                status, body, _ = self.post("/heartbeat", {"token": token})
                self.assertEqual(status, 400)
                self.assertEqual(body["error"], "bad_request")

    def test_heartbeat_signed_with_other_secret(self):
        key = "KEY-BEAT-0011"
        self.add_license(key)
        kid = license_server.key_id_for(key)
        foreign = license_server.make_token(kid, "machine-a", "", "another-secret-value")

        status, body, _ = self.post("/heartbeat", {"token": foreign})

        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "bad_request")

    def test_heartbeat_after_expiry(self):
        key = "KEY-BEAT-0012"
        self.add_license(key, days=5)
        token = self.activate(key, "machine-a")[1]["token"]
        with closing(sqlite3.connect(str(self.db_path))) as conn, conn:
            conn.execute("UPDATE licenses SET expires = ? WHERE key_id = ?",
                         (_iso(-1), license_server.key_id_for(key)))

        status, body, _ = self.post("/heartbeat", {"token": token})

        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "expired")


class RevokeTests(LicenseServerTestCase):
    def test_revoke_then_activation_refused(self):
        key = "KEY-REVOKE-0013"
        self.add_license(key)
        self.assertEqual(self.activate(key, "machine-a")[0], 200)

        status, body, _ = self.post(
            "/admin/revoke", {"key": key, "secret": ADMIN_SECRET}
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])

        status, body, _ = self.activate(key, "machine-b")
        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "revoked")

    def test_revoke_cuts_off_heartbeat(self):
        key = "KEY-REVOKE-0014"
        self.add_license(key)
        token = self.activate(key, "machine-a")[1]["token"]
        self.post("/admin/revoke", {"key": key, "secret": ADMIN_SECRET})

        status, body, _ = self.post("/heartbeat", {"token": token})

        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "revoked")

    def test_revoke_with_wrong_secret_refused(self):
        key = "KEY-REVOKE-0015"
        self.add_license(key)

        status, body, _ = self.post(
            "/admin/revoke", {"key": key, "secret": "wrong-secret-value"}
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "forbidden")
        self.assertEqual(self.activate(key, "machine-a")[0], 200)

    def test_revoke_without_admin_secret_configured(self):
        key = "KEY-REVOKE-0016"
        self.add_license(key)
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("BRUT_ADMIN_SECRET", None)
            status, body, _ = self.post(
                "/admin/revoke", {"key": key, "secret": ""}
            )

        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "forbidden")
        self.assertEqual(self.activate(key, "machine-a")[0], 200)

    def test_revoke_unknown_key_returns_404(self):
        status, body, _ = self.post(
            "/admin/revoke", {"key": "KEY-GHOST-0017", "secret": ADMIN_SECRET}
        )
        self.assertEqual(status, 404)
        self.assertEqual(body["error"], "invalid_key")


class SecretHygieneTests(LicenseServerTestCase):
    def test_responses_never_leak_secrets(self):
        key = "KEY-CLEAN-0018"
        self.add_license(key)
        token = self.activate(key, "machine-a")[1]["token"]
        bodies = [
            json.dumps(self.activate(key, "machine-a")[1]),
            json.dumps(self.post("/heartbeat", {"token": token})[1]),
            json.dumps(self.post("/admin/revoke",
                                 {"key": key, "secret": ADMIN_SECRET})[1]),
            json.dumps(self.activate("KEY-NOBODY-0019", "machine-a")[1]),
        ]
        for text in bodies:
            self.assertNotIn(SECRET, text)
            self.assertNotIn(ADMIN_SECRET, text)
            self.assertNotIn(key, text)
            self.assertNotIn("secret", text.lower())

    def test_key_id_is_not_the_key(self):
        key = "KEY-HASH-0020"
        key_id = license_server.key_id_for(key)
        self.assertEqual(len(key_id), 32)
        self.assertNotIn(key, key_id)
        self.assertEqual(key_id, license_server.key_id_for("  " + key + "\n"))

    def test_token_roundtrip_detects_tampering(self):
        key_id = license_server.key_id_for("KEY-TOKEN-0021")
        token = license_server.make_token(key_id, "machine-a", _iso(3), SECRET)
        self.assertEqual(
            license_server.parse_token(token, SECRET),
            {"kid": key_id, "mid": "machine-a", "exp": _iso(3)},
        )
        payload_b64, sig_b64 = token.split(".")
        rotated = payload_b64[:-2] + ("AA" if not payload_b64.endswith("AA") else "BB")
        with self.assertRaises(license_server.TokenError):
            license_server.parse_token(rotated + "." + sig_b64, SECRET)


class DatabaseTests(LicenseServerTestCase):
    def test_tables_and_unique_constraint(self):
        key = "KEY-DB-0022"
        kid = self.add_license(key)
        self.activate(key, "machine-a")
        with closing(sqlite3.connect(str(self.db_path))) as conn, conn:
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )}
            self.assertIn("licenses", tables)
            self.assertIn("activations", tables)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO activations (key_id, machine_id, first_seen,"
                    " last_seen) VALUES (?, ?, ?, ?)",
                    (kid, "machine-a", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
                )

    def test_register_license_helper_creates_usable_key(self):
        path = self.root / "extra.sqlite3"
        license_server.init_db(path)
        key = "KEY-HELPER-0023"
        kid = license_server.register_license(path, key, email="A@B.ru", days=7)
        with closing(sqlite3.connect(str(path))) as conn:
            row = conn.execute(
                "SELECT key, email, expires, revoked FROM licenses WHERE key_id = ?",
                (kid,),
            ).fetchone()
        self.assertEqual(row[0], key)
        self.assertEqual(row[1], "a@b.ru")
        self.assertEqual(row[2], _iso(7))
        self.assertEqual(row[3], 0)

    def test_default_db_path_uses_environment(self):
        self.assertEqual(license_server.default_db_path(), self.db_path)


if __name__ == "__main__":
    unittest.main()
