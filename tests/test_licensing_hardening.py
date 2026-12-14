"""Тесты усиленной защиты лицензий BRUT: устройство, порча файлов, часы, кеш."""

import base64
import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from brand import licensing


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _make_key(private: Ed25519PrivateKey, **payload) -> str:
    raw = json.dumps(payload, ensure_ascii=False).encode()
    return f"{_b64(raw)}.{_b64(private.sign(raw))}"


class HardeningTestCase(unittest.TestCase):
    """Общая обвязка: временная папка вместо %LOCALAPPDATA% и свой ключ."""

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(mock.patch.stopall)
        self.dir = Path(self.temp.name)
        mock.patch.object(licensing, "_app_dir", lambda: self.dir).start()
        self.private = Ed25519PrivateKey.generate()
        self.public = self.private.public_key()
        self.pub_mock = mock.patch.object(
            licensing, "_public_key", return_value=self.public
        ).start()
        licensing.reset_cache()
        self.addCleanup(licensing.reset_cache)

    # помощники
    def _license_path(self) -> Path:
        return self.dir / licensing.LICENSE_FILE

    def _state_path(self) -> Path:
        return self.dir / licensing.STATE_FILE

    def _write_license(self, record: dict) -> None:
        self._license_path().write_text(
            json.dumps(record, ensure_ascii=False), encoding="utf-8"
        )

    def _write_state(self, state: dict) -> None:
        self._state_path().write_text(
            json.dumps(state, ensure_ascii=False), encoding="utf-8"
        )

    def _sealed_license(self, key: str) -> dict:
        return licensing._seal({"v": licensing.RECORD_VERSION, "key": key})

    def _pro_key(self, days: int = 20, **extra) -> str:
        payload = {
            "v": 1,
            "plan": "pro",
            "email": "buyer@example.ru",
            "exp": (date.today() + timedelta(days=days)).isoformat(),
        }
        payload.update(extra)
        return _make_key(self.private, **payload)


class MachineBindingTests(HardeningTestCase):
    def test_machine_id_is_short_stable_and_anonymised(self):
        first = licensing.machine_id()
        second = licensing.machine_id()
        self.assertEqual(first, second)
        self.assertEqual(len(first), 16)
        self.assertTrue(all(ch in "0123456789abcdef" for ch in first))
        import socket

        self.assertNotIn(socket.gethostname().lower(), first.lower())

    def test_machine_id_follows_hardware_number(self):
        with mock.patch.object(licensing.uuid, "getnode", return_value=111111):
            first = licensing.machine_id()
        with mock.patch.object(licensing.uuid, "getnode", return_value=222222):
            second = licensing.machine_id()
        self.assertNotEqual(first, second)

    def test_key_for_this_device_is_accepted(self):
        key = self._pro_key(mid=licensing.machine_id())
        data = licensing.verify_key(key)
        self.assertEqual(data["mid"], licensing.machine_id())

    def test_key_for_another_device_is_rejected(self):
        key = self._pro_key(mid="0123456789abcdef")
        if licensing.machine_id() == "0123456789abcdef":  # крайне маловероятно
            self.skipTest("идентификатор совпал с тестовым")
        with self.assertRaises(licensing.LicenseError) as ctx:
            licensing.verify_key(key)
        message = str(ctx.exception)
        self.assertIn("другого устройства", message)
        self.assertIn("mid=", message)

    def test_key_for_another_device_cannot_be_activated(self):
        key = self._pro_key(mid="fedcba9876543210")
        if licensing.machine_id() == "fedcba9876543210":
            self.skipTest("идентификатор совпал с тестовым")
        with self.assertRaises(licensing.LicenseError):
            licensing.activate(key)
        self.assertFalse(self._license_path().exists())

    def test_key_without_mid_works_on_any_device(self):
        key = self._pro_key()
        with mock.patch.object(licensing.uuid, "getnode", return_value=777777):
            licensing.reset_cache()
            data = licensing.verify_key(key)
        self.assertNotIn("mid", data)
        info = licensing.activate(key)
        self.assertTrue(info.is_pro)

    def test_saved_key_of_another_device_is_not_valid_but_no_crash(self):
        foreign = self._pro_key(mid="aaaabbbbccccdddd")
        if licensing.machine_id() == "aaaabbbbccccdddd":
            self.skipTest("идентификатор совпал с тестовым")
        self._write_license(self._sealed_license(foreign))
        info = licensing.current()
        self.assertFalse(info.valid)
        self.assertFalse(info.is_pro)
        self.assertIn("Сохранённый ключ недействителен", info.reason)
        self.assertIn("другого устройства", info.reason)


class LicenseFileTamperTests(HardeningTestCase):
    def test_replaced_key_field_is_detected(self):
        licensing.activate(self._pro_key(30))
        record = json.loads(self._license_path().read_text(encoding="utf-8"))
        record["key"] = self._pro_key(300)  # годный ключ, но не тот, что записан
        self._write_license(record)
        info = licensing.current()
        self.assertFalse(info.valid)
        self.assertIn("повреждён или подменён", info.reason)

    def test_missing_digest_in_current_format_is_detected(self):
        key = self._pro_key(30)
        self._write_license({"v": licensing.RECORD_VERSION, "key": key})
        info = licensing.current()
        self.assertFalse(info.valid)
        self.assertIn("повреждён или подменён", info.reason)

    def test_legacy_record_without_digest_still_works(self):
        key = self._pro_key(30)
        self._write_license({"key": key})
        self.assertTrue(licensing.current().is_pro)

    def test_garbage_license_file_does_not_raise(self):
        for payload in (b"\xff\xfe not utf8", b"{not json", b"[1, 2, 3]", b"null"):
            with self.subTest(payload=payload):
                licensing.reset_cache()
                self._license_path().write_bytes(payload)
                info = licensing.current()
                # битый файл = «ключа нет»: приложение не падает, работает триал
                self.assertFalse(info.is_pro)
                self.assertTrue(info.trial)

    def test_broken_state_file_does_not_raise(self):
        self._state_path().write_bytes(b"\xff\xfe broken")
        info = licensing.current()
        self.assertTrue(info.trial)
        self.assertEqual(info.days_left, licensing.TRIAL_DAYS)

    def test_tampered_state_digest_is_ignored(self):
        self._state_path().write_text(
            json.dumps(
                {
                    "trial_start": date.today().isoformat(),
                    "last_seen": (date.today() + timedelta(days=90)).isoformat(),
                    "guard": "0" * 64,
                }
            ),
            encoding="utf-8",
        )
        info = licensing.current()
        self.assertTrue(info.trial)
        self.assertEqual(info.days_left, licensing.TRIAL_DAYS)


class ClockRollbackTests(HardeningTestCase):
    def test_clock_rollback_does_not_extend_key_lifetime(self):
        licensing.activate(self._pro_key(5))
        self._write_state(
            {
                "trial_start": date.today().isoformat(),
                "last_seen": (date.today() + timedelta(days=10)).isoformat(),
            }
        )
        info = licensing.current()
        self.assertFalse(info.valid)
        self.assertFalse(info.is_pro)
        self.assertEqual(info.days_left, 0)
        self.assertIn("истёк", info.reason)

    def test_last_seen_is_used_as_today_for_key(self):
        key = self._pro_key(10)
        self._write_license(self._sealed_license(key))
        self._write_state(
            {
                "trial_start": date.today().isoformat(),
                "last_seen": date.today().isoformat(),
            }
        )
        with mock.patch.object(
            licensing, "_now", return_value=date.today() - timedelta(days=30)
        ):
            licensing.reset_cache()
            info = licensing.current()
        self.assertTrue(info.valid)
        self.assertEqual(info.days_left, 10)

    def test_max_seen_date_is_persisted(self):
        licensing.activate(self._pro_key(20))
        future = date.today() + timedelta(days=4)
        self._write_state({"last_seen": future.isoformat()})
        licensing.current()
        state = json.loads(self._state_path().read_text(encoding="utf-8"))
        self.assertEqual(state["last_seen"], future.isoformat())
        self.assertIn("guard", state)


class AtomicWriteTests(HardeningTestCase):
    def test_license_file_is_readable_after_save(self):
        licensing.activate(self._pro_key(30))
        record = json.loads(self._license_path().read_text(encoding="utf-8"))
        self.assertEqual(record["v"], licensing.RECORD_VERSION)
        self.assertIn("guard", record)
        key, intact = licensing._load_license()
        self.assertTrue(key)
        self.assertTrue(intact)

    def test_no_temporary_files_left_behind(self):
        licensing.activate(self._pro_key(30))
        licensing.current()
        leftovers = [p.name for p in self.dir.iterdir() if p.suffix == ".tmp"]
        self.assertEqual(leftovers, [])

    def test_failed_replace_keeps_old_file_and_cleans_temp(self):
        licensing.activate(self._pro_key(30))
        before = self._license_path().read_bytes()
        with mock.patch.object(licensing.os, "replace", side_effect=OSError("нет места")):
            with self.assertRaises(OSError):
                licensing._atomic_write(self._license_path(), "{}")
        self.assertEqual(self._license_path().read_bytes(), before)
        self.assertEqual([p.name for p in self.dir.iterdir() if p.suffix == ".tmp"], [])

    def test_save_key_reports_clear_error_when_folder_unwritable(self):
        with mock.patch.object(licensing, "_atomic_write", side_effect=OSError("нет прав")):
            with self.assertRaises(licensing.LicenseError) as ctx:
                licensing.save_key(self._pro_key(30))
        self.assertIn("Не удалось сохранить ключ", str(ctx.exception))

    def test_state_is_written_atomically_every_time(self):
        licensing.current()
        first = json.loads(self._state_path().read_text(encoding="utf-8"))
        licensing.current()
        second = json.loads(self._state_path().read_text(encoding="utf-8"))
        self.assertEqual(first["trial_start"], second["trial_start"])
        self.assertIn("guard", second)


class VerificationCacheTests(HardeningTestCase):
    def test_signature_is_checked_once_per_key(self):
        key = self._pro_key(30)
        licensing.verify_key(key)
        licensing.verify_key(key)
        licensing.verify_key(key)
        self.assertEqual(self.pub_mock.call_count, 1)

    def test_reset_cache_forces_new_check(self):
        key = self._pro_key(30)
        licensing.verify_key(key)
        licensing.reset_cache()
        licensing.verify_key(key)
        self.assertEqual(self.pub_mock.call_count, 2)

    def test_error_is_memoised_and_cleared_by_reset(self):
        stranger = Ed25519PrivateKey.generate()
        key = _make_key(stranger, plan="pro", exp="2099-01-01")
        for _ in range(3):
            with self.assertRaises(licensing.LicenseError):
                licensing.verify_key(key)
        self.assertEqual(self.pub_mock.call_count, 1)

        self.pub_mock.return_value = stranger.public_key()
        with self.assertRaises(licensing.LicenseError):
            licensing.verify_key(key)  # результат ещё в кеше
        licensing.reset_cache()
        self.assertEqual(licensing.verify_key(key)["plan"], "pro")

    def test_cached_data_is_not_shared_with_caller(self):
        key = self._pro_key(30)
        data = licensing.verify_key(key)
        data["plan"] = "free"
        self.assertEqual(licensing.verify_key(key)["plan"], "pro")

    def test_current_and_activate_share_one_check(self):
        key = self._pro_key(30)
        licensing.activate(key)
        licensing.current()
        licensing.current()
        self.assertEqual(self.pub_mock.call_count, 1)


if __name__ == "__main__":
    unittest.main()
