import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import main
from brand import settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.target = Path(self.temporary.name) / "settings.json"

    def test_roundtrip(self):
        with mock.patch.object(settings, "settings_path", return_value=self.target):
            settings.save_settings({"model": "tiny", "count": "15"})
            self.assertEqual(
                settings.load_settings(), {"model": "tiny", "count": "15"}
            )

    def test_broken_file_does_not_crash(self):
        self.target.write_text("{это не json", encoding="utf-8")
        with mock.patch.object(settings, "settings_path", return_value=self.target):
            self.assertEqual(settings.load_settings(), {})

    def test_missing_file_returns_empty(self):
        with mock.patch.object(settings, "settings_path", return_value=self.target):
            self.assertEqual(settings.load_settings(), {})

    def test_pick_keeps_types(self):
        data = {"count": "15", "flag": 1, "size": 2.5}
        self.assertEqual(settings.pick(data, "count", "5"), "15")
        self.assertIs(settings.pick(data, "flag", True), True)
        self.assertEqual(settings.pick(data, "size", 1.0), 2.5)
        self.assertEqual(settings.pick({}, "model", "small"), "small")


class ProgressCallbackTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "video.mp4"
        self.source.write_bytes(b"video")
        self.clip = main.Clip(0, 40, [])
        self.background = self.root / "bg.jpg"

    def test_reports_each_clip(self):
        background = types.ModuleType("background")
        background.choose_backgrounds = mock.Mock(
            return_value=[self.background, self.background]
        )
        seen = []
        clips = [main.Clip(0, 40, []), main.Clip(40, 80, [])]

        with mock.patch.dict(
            sys_modules := __import__("sys").modules,
            {"background": background, "downloader": None},
        ):
            with (
                mock.patch.object(main, "video_duration", return_value=80),
                mock.patch.object(main, "has_audio_stream", return_value=False),
                mock.patch.object(main, "manual_clips", return_value=clips),
                mock.patch.object(main, "write_log"),
                mock.patch.object(main, "render_clip"),
            ):
                main.process_video(
                    file_path=self.source,
                    manual="00:00-00:40",
                    output_dir=self.root / "out",
                    background_dir=self.root / "bg",
                    on_progress=lambda done, total: seen.append((done, total)),
                )

        self.assertEqual(seen, [(1, 2), (2, 2)])


if __name__ == "__main__":
    unittest.main()
