import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cutter import Clip
from overlay import RenderFailure, banner_start_time, render_clip


class BannerOverlayTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "main video.mp4"
        self.background = self.root / "background.jpg"
        self.banner = self.root / "баннер с пробелами.mp4"
        self.output = self.root / "output.mp4"
        self.work_dir = self.root / "work"
        self.work_dir.mkdir()
        self.banner.touch()
        self.clip = Clip(20, 50, [])

    def _render(self, **kwargs):
        def fake_ffmpeg(command, **_kwargs):
            Path(command[-1]).write_bytes(b"mock render")
            return mock.Mock(returncode=0, stderr="", stdout="")

        with (
            mock.patch("overlay.shutil.which", return_value="ffmpeg"),
            mock.patch("overlay.create_ass"),
            mock.patch("overlay.subprocess.run", side_effect=fake_ffmpeg) as run,
        ):
            render_clip(
                self.source,
                self.background,
                self.clip,
                "title",
                self.output,
                self.work_dir,
                **kwargs,
            )
        return run.call_args.args[0]

    def test_start_time_centers_banner_on_clip_midpoint(self):
        start = banner_start_time(30, 6)
        self.assertEqual(start, 12)
        self.assertEqual(start + 6 / 2, 15)

    def test_rejects_invalid_or_too_long_banner_duration(self):
        for duration in (0, -1, float("nan"), float("inf"), 31):
            with self.subTest(duration=duration):
                with self.assertRaises(RenderFailure):
                    banner_start_time(30, duration)

    def test_legacy_render_has_no_banner_and_keeps_source_audio(self):
        command = self._render()
        graph = command[command.index("-filter_complex") + 1]
        maps = [
            command[index + 1]
            for index, value in enumerate(command[:-1])
            if value == "-map"
        ]
        self.assertNotIn("overlay=", graph)
        self.assertEqual(maps, ["[v]", "0:a?"])

    def test_banner_is_looped_centered_timed_and_silent(self):
        command = self._render(banner_video=self.banner, banner_duration=6)
        graph = command[command.index("-filter_complex") + 1]
        maps = [
            command[index + 1]
            for index, value in enumerate(command[:-1])
            if value == "-map"
        ]
        self.assertIn(str(self.banner.resolve()), command)
        self.assertIn("trim=duration=6.000000", graph)
        self.assertIn("setpts=PTS-STARTPTS+12.000000/TB", graph)
        self.assertIn("overlay=(W-w)/2:(H-h)/2", graph)
        self.assertIn("enable='between(t,12.000000,18.000000)'", graph)
        self.assertEqual(maps, ["[vout]", "0:a?"])
        self.assertNotIn("2:a", command)

    def test_rejects_missing_banner_file(self):
        with self.assertRaisesRegex(RenderFailure, "не найден"):
            render_clip(
                self.source,
                self.background,
                self.clip,
                "title",
                self.output,
                self.work_dir,
                banner_video=self.root / "missing.mp4",
            )


if __name__ == "__main__":
    unittest.main()
