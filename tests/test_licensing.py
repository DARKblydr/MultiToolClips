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


class LicenceKeyTests(unittest.TestCase):
    def setUp(self):
        self.private = Ed25519PrivateKey.generate()
        self.public = self.private.public_key()
        patcher = mock.patch.object(licensing, "_public_key", return_value=self.public)
        self.addCleanup(patcher.stop)
        patcher.start()

    def test_valid_key_is_accepted(self):
        expires = (date.today() + timedelta(days=10)).isoformat()
        key = _make_key(self.private, plan="pro", email="a@b.c", exp=expires)
        data = licensing.verify_key(key)
        self.assertEqual(data["plan"], "pro")
        self.assertEqual(data["email"], "a@b.c")

    def test_foreign_signature_is_rejected(self):
        stranger = Ed25519PrivateKey.generate()
        key = _make_key(stranger, plan="pro", exp="2099-01-01")
        with self.assertRaises(licensing.LicenseError):
            licensing.verify_key(key)

    def test_tampered_payload_is_rejected(self):
        key = _make_key(self.private, plan="free", exp="2099-01-01")
        payload, signature = key.split(".")
        forged = _b64(json.dumps({"plan": "pro", "exp": "2099-01-01"}).encode())
        with self.assertRaises(licensing.LicenseError):
            licensing.verify_key(f"{forged}.{signature}")

    def test_broken_format_is_rejected(self):
        for bad in ("", "неточки", "a.b.c", "не-base64.подпись"):
            with self.subTest(key=bad):
                with self.assertRaises(licensing.LicenseError):
                    licensing.verify_key(bad)

    def test_expired_key_is_not_valid(self):
        past = (date.today() - timedelta(days=1)).isoformat()
        key = _make_key(self.private, plan="pro", exp=past)
        info = licensing._info_from_data(licensing.verify_key(key))
        self.assertFalse(info.valid)
        self.assertFalse(info.is_pro)

    def test_future_key_is_pro(self):
        future = (date.today() + timedelta(days=30)).isoformat()
        key = _make_key(self.private, plan="pro", exp=future)
        info = licensing._info_from_data(licensing.verify_key(key))
        self.assertTrue(info.valid)
        self.assertTrue(info.is_pro)
        self.assertEqual(info.days_left, 30)
        self.assertIsNone(info.clip_limit())


class StorageTests(unittest.TestCase):
    def setUp(self):
        licensing.reset_cache()
        self.addCleanup(licensing.reset_cache)
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.object(
            licensing, "_app_dir", lambda: Path(self.temp.name)
        )
        self.addCleanup(patcher.stop)
        patcher.start()
        self.private = Ed25519PrivateKey.generate()
        patcher_pub = mock.patch.object(
            licensing, "_public_key", return_value=self.private.public_key()
        )
        self.addCleanup(patcher_pub.stop)
        patcher_pub.start()

    def test_trial_starts_and_counts_down(self):
        info = licensing.current()
        self.assertTrue(info.trial)
        self.assertEqual(info.days_left, licensing.TRIAL_DAYS)
        self.assertEqual(info.clip_limit(), licensing.FREE_CLIP_LIMIT)

    def test_trial_expires(self):
        state = {
            "trial_start": (date.today() - timedelta(days=licensing.TRIAL_DAYS)).isoformat(),
            "last_seen": date.today().isoformat(),
        }
        (Path(self.temp.name) / licensing.STATE_FILE).write_text(
            json.dumps(state), encoding="utf-8"
        )
        info = licensing.current()
        self.assertFalse(info.trial)
        self.assertFalse(info.valid)
        self.assertIn("Пробный период закончился", info.reason)

    def test_clock_rollback_does_not_extend_trial(self):
        future = (date.today() + timedelta(days=licensing.TRIAL_DAYS + 5)).isoformat()
        state = {"trial_start": date.today().isoformat(), "last_seen": future}
        (Path(self.temp.name) / licensing.STATE_FILE).write_text(
            json.dumps(state), encoding="utf-8"
        )
        info = licensing.current()
        self.assertFalse(info.valid)

    def test_activation_persists_key(self):
        future = (date.today() + timedelta(days=15)).isoformat()
        key = _make_key(self.private, plan="pro", email="x@y.z", exp=future)
        info = licensing.activate(key)
        self.assertTrue(info.is_pro)
        again = licensing.current()
        self.assertTrue(again.is_pro)
        self.assertEqual(again.email, "x@y.z")

    def test_broken_license_file_does_not_crash(self):
        path = Path(self.temp.name) / licensing.LICENSE_FILE
        path.write_bytes(b"\xff\xfe not utf8")
        info = licensing.current()
        self.assertFalse(info.is_pro)

    def test_expired_key_cannot_be_activated(self):
        past = (date.today() - timedelta(days=3)).isoformat()
        key = _make_key(self.private, plan="pro", exp=past)
        with self.assertRaises(licensing.LicenseError):
            licensing.activate(key)




class FeatureGateTests(unittest.TestCase):
    """Бесплатная версия должна быть заметно уже PRO."""

    def test_free_version_closes_pro_features(self):
        free = licensing.LicenseInfo(plan="free", valid=False)
        for name in licensing.PRO_FEATURES:
            self.assertFalse(licensing.feature_available(free, name))
        self.assertEqual(free.clip_limit(), licensing.FREE_CLIP_LIMIT)

    def test_pro_version_opens_everything(self):
        pro = licensing.LicenseInfo(plan="pro", valid=True)
        for name in licensing.PRO_FEATURES:
            self.assertTrue(licensing.feature_available(pro, name))
        self.assertIsNone(pro.clip_limit())

    def test_blocked_message_names_subscription_and_limit(self):
        text = licensing.feature_blocked_message("ui_kit")
        self.assertIn("PRO", text)
        self.assertIn(str(licensing.FREE_CLIP_LIMIT), text)

if __name__ == "__main__":
    unittest.main()
