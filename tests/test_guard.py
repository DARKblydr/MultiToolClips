import hashlib
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from brand import guard


def _write_file(path: Path, payload: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_hashes_match_file_contents(self):
        expected = {
            "brand/licensing.py": _write_file(self.root / "brand" / "licensing.py", b"lic"),
            "brand/pubkey.py": _write_file(self.root / "brand" / "pubkey.py", b"key"),
            "cutter.py": _write_file(self.root / "cutter.py", b"cut"),
            "overlay.py": _write_file(self.root / "overlay.py", b"over"),
        }
        self.assertEqual(guard.integrity_manifest(root=self.root), expected)

    def test_missing_file_gives_none_instead_of_error(self):
        _write_file(self.root / "cutter.py", b"cut")
        manifest = guard.integrity_manifest(root=self.root)
        self.assertEqual(manifest["cutter.py"], hashlib.sha256(b"cut").hexdigest())
        self.assertIsNone(manifest["overlay.py"])
        self.assertIsNone(manifest["brand/licensing.py"])

    def test_missing_root_gives_none_for_every_file(self):
        manifest = guard.integrity_manifest(root=self.root / "нет-такой-папки")
        self.assertEqual(set(manifest), set(guard.CRITICAL_FILES))
        self.assertTrue(all(value is None for value in manifest.values()))

    def test_custom_file_list_is_honoured(self):
        digest = _write_file(self.root / "brand" / "extra.py", b"extra")
        manifest = guard.integrity_manifest(files=["brand/extra.py"], root=self.root)
        self.assertEqual(manifest, {"brand/extra.py": digest})

    def test_unreadable_file_gives_none(self):
        _write_file(self.root / "cutter.py", b"cut")
        with mock.patch.object(guard, "_sha256_file", return_value=None):
            manifest = guard.integrity_manifest(files=["cutter.py"], root=self.root)
        self.assertIsNone(manifest["cutter.py"])

    def test_real_project_files_are_found_without_root(self):
        manifest = guard.integrity_manifest()
        self.assertEqual(set(manifest), set(guard.CRITICAL_FILES))
        for name, digest in manifest.items():
            with self.subTest(name=name):
                self.assertIsNotNone(digest)
                self.assertEqual(len(digest), 64)


class RuntimeCheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "app"
        self.home = Path(self.temporary.name) / "home"
        for name in guard.CRITICAL_FILES:
            _write_file(self.root / name.replace("/", os.sep), name.encode())
        env = {"LOCALAPPDATA": str(self.home), "XDG_CONFIG_HOME": str(self.home)}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_complete_files_report_ok_without_warnings(self):
        report = guard.verify_runtime(root=self.root)
        self.assertTrue(report.ok)
        self.assertEqual(report.warnings, [])
        self.assertFalse(guard.key_path().exists())

    def test_missing_file_only_warns(self):
        (self.root / "overlay.py").unlink()
        report = guard.verify_runtime(root=self.root)
        self.assertFalse(report.ok)
        self.assertEqual(len(report.warnings), 1)
        self.assertIn("overlay.py", report.warnings[0])

    def test_broken_key_only_warns(self):
        key_file = guard.key_path()
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_text("это не ключ", encoding="utf-8")
        report = guard.verify_runtime(root=self.root)
        self.assertFalse(report.ok)
        self.assertTrue(any("local.key" in item or "ключ" in item for item in report.warnings))

    def test_internal_error_is_contained(self):
        with mock.patch.object(
            guard, "integrity_manifest", side_effect=RuntimeError("сбой проверки")
        ):
            report = guard.verify_runtime(root=self.root)
        self.assertFalse(report.ok)
        self.assertIn("сбой проверки", report.warnings[0])

    def test_key_check_never_raises(self):
        with mock.patch.object(guard, "key_path", side_effect=RuntimeError("нет пути")):
            report = guard.verify_runtime(root=self.root)
        self.assertFalse(report.ok)
        self.assertTrue(report.warnings)

    def test_frozen_bundle_root_is_used(self):
        bundle = Path(self.temporary.name) / "meipass"
        for name in guard.CRITICAL_FILES:
            _write_file(bundle / name.replace("/", os.sep), b"frozen")
        with mock.patch.object(guard.sys, "_MEIPASS", str(bundle), create=True):
            report = guard.verify_runtime()
        self.assertTrue(report.ok, report.warnings)


class SafeWriteTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.target = self.root / "state.json"

    def test_writes_readable_json(self):
        self.assertTrue(guard.safe_state_write(self.target, {"trial": 3}))
        self.assertEqual(
            json.loads(self.target.read_text(encoding="utf-8")), {"trial": 3}
        )

    def test_overwrite_leaves_no_temp_files(self):
        guard.safe_state_write(self.target, {"trial": 1})
        guard.safe_state_write(self.target, {"trial": 2})
        self.assertEqual(
            json.loads(self.target.read_text(encoding="utf-8")), {"trial": 2}
        )
        self.assertEqual([item.name for item in self.root.iterdir()], ["state.json"])

    def test_broken_file_is_replaced_cleanly(self):
        self.target.write_bytes(b"\xff\xfe not json")
        self.assertTrue(guard.safe_state_write(self.target, {"ok": True}))
        self.assertEqual(
            json.loads(self.target.read_text(encoding="utf-8")), {"ok": True}
        )

    def test_failed_replace_keeps_previous_data(self):
        guard.safe_state_write(self.target, {"trial": 7})
        with mock.patch.object(guard.os, "replace", side_effect=OSError("диск занят")):
            self.assertFalse(guard.safe_state_write(self.target, {"trial": 99}))
        self.assertEqual(
            json.loads(self.target.read_text(encoding="utf-8")), {"trial": 7}
        )
        self.assertEqual([item.name for item in self.root.iterdir()], ["state.json"])

    def test_unserializable_data_is_rejected(self):
        self.assertFalse(guard.safe_state_write(self.target, {"bad": object()}))
        self.assertFalse(self.target.exists())

    def test_creates_missing_parent_directory(self):
        nested = self.root / "a" / "b" / "state.json"
        self.assertTrue(guard.safe_state_write(nested, {"a": 1}))
        self.assertTrue(nested.is_file())


class StateSignatureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name) / "appdata"
        self.env = {"LOCALAPPDATA": str(self.home), "XDG_CONFIG_HOME": str(self.home)}
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_signature_roundtrip(self):
        state = {"trial_start": "2026-01-01", "last_seen": "2026-01-05"}
        self.assertTrue(guard.verify_state(state, guard.sign_state(state)))

    def test_changed_json_is_detected(self):
        state = {"plan": "free", "limits": {"clips": 3}}
        signature = guard.sign_state(state)
        forged = {"plan": "pro", "limits": {"clips": 3}}
        self.assertFalse(guard.verify_state(forged, signature))
        forged2 = {"plan": "free", "limits": {"clips": 999}}
        self.assertFalse(guard.verify_state(forged2, signature))

    def test_signature_ignores_key_order(self):
        first = guard.sign_state({"a": 1, "b": 2})
        second = guard.sign_state({"b": 2, "a": 1})
        self.assertEqual(first, second)

    def test_foreign_and_empty_signatures_are_rejected(self):
        state = {"a": 1}
        for bad in ("", "   ", None, 12345, "0" * 64):
            with self.subTest(signature=bad):
                self.assertFalse(guard.verify_state(state, bad))

    def test_key_file_is_created_once_and_reused(self):
        guard.sign_state({"a": 1})
        key_file = guard.key_path()
        self.assertTrue(key_file.is_file())
        stored = key_file.read_text(encoding="utf-8").strip()
        self.assertEqual(len(bytes.fromhex(stored)), guard.KEY_SIZE)
        guard.sign_state({"a": 2})
        self.assertEqual(key_file.read_text(encoding="utf-8").strip(), stored)

    def test_key_comes_from_secrets_token_bytes(self):
        generated = bytes(range(guard.KEY_SIZE))
        with mock.patch.object(guard.secrets, "token_bytes", return_value=generated) as token:
            guard.sign_state({"a": 1})
        token.assert_called_once_with(guard.KEY_SIZE)
        self.assertEqual(
            guard.key_path().read_text(encoding="utf-8").strip(), generated.hex()
        )

    def test_key_stays_in_local_appdata(self):
        guard.sign_state({"a": 1})
        self.assertEqual(guard.key_path().parent, self.home / guard.APP_DIR)

    def test_verification_without_key_fails_and_creates_nothing(self):
        self.assertFalse(guard.verify_state({"a": 1}, "0" * 64))
        self.assertFalse(guard.key_path().exists())

    def test_moved_state_to_other_profile_is_rejected(self):
        signature = guard.sign_state({"a": 1})
        other_home = Path(self.temporary.name) / "other"
        with mock.patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(other_home), "XDG_CONFIG_HOME": str(other_home)},
        ):
            self.assertFalse(guard.verify_state({"a": 1}, signature))

    def test_broken_key_file_rejects_signature(self):
        key_file = guard.key_path()
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_text("zzzz", encoding="utf-8")
        self.assertFalse(guard.verify_state({"a": 1}, "0" * 64))

    def test_sign_without_key_raises_guard_error(self):
        with mock.patch.object(guard, "_create_key", return_value=None):
            with self.assertRaises(guard.GuardError):
                guard.sign_state({"a": 1})


if __name__ == "__main__":
    unittest.main()
