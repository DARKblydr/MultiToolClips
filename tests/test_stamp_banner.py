import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest import mock

import main
from overlay import RenderFailure, apply_banner_to_video, stamp_start_time


class StampStartTimeTests(unittest.TestCase):
    def test_centers_banner_on_video_midpoint(self):
        start = stamp_start_time(30, 4)
        self.assertEqual(start, 13)
        self.assertEqual(start + 4 / 2, 15)

    def test_rejects_invalid_or_too_long_duration(self):
        for duration in (0, -1, float("nan"), float("inf"), 31):
            with self.subTest(duration=duration):
                with self.assertRaises(RenderFailure):
                    stamp_start_time(30, duration)


class ApplyBannerToVideoTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.video = self.root / "готовое видео.mp4"
        self.banner = self.root / "баннер.png"
        self.output = self.root / "результат.mp4"
        self.video.write_bytes(b"video")
        self.banner.write_bytes(b"png")

    def _run(self, probe_returncode=0, probe_stdout="30\n"):
        probe = mock.Mock(
            returncode=probe_returncode,
            stdout=probe_stdout,
            stderr="" if probe_returncode == 0 else "probe failed",
        )

        def fake_ffmpeg(command, **_kwargs):
            Path(command[-1]).write_bytes(b"rendered")
            return mock.Mock(returncode=0, stderr="", stdout="")

        with (
            mock.patch("overlay.shutil.which", return_value="ffmpeg"),
            mock.patch("overlay.subprocess.run", side_effect=[probe, fake_ffmpeg]),
        ):
            apply_banner_to_video(self.video, self.banner, self.output, duration=4)
        return probe, mock.patch(
            "overlay.subprocess.run", side_effect=[probe, fake_ffmpeg]
        )

    def test_builds_centered_timed_overlay_and_reencodes_audio(self):
        def fake_ffmpeg(command, **_kwargs):
            if "-show_entries" in command:
                return mock.Mock(returncode=0, stdout="30\n", stderr="")
            Path(command[-1]).write_bytes(b"rendered")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with (
            mock.patch("overlay.shutil.which", return_value="ffmpeg"),
            mock.patch(
                "overlay.subprocess.run",
                side_effect=fake_ffmpeg,
            ) as run,
        ):
            apply_banner_to_video(self.video, self.banner, self.output, duration=4)
        command = run.call_args_list[1].args[0]
        graph = command[command.index("-filter_complex") + 1]
        self.assertIn("overlay=(W-w)/2:(H-h)/2", graph)
        self.assertIn("between(t,13.000000,17.000000)", graph)
        self.assertIn("format=yuv420p", graph)
        self.assertEqual(command[command.index("-map") + 1], "[vout]")
        self.assertIn("-c:a", command)
        # Звук перекодируем в aac: исходник может быть mkv/webm с opus/pcm,
        # а mp4 такие дорожки не принимает.
        self.assertEqual(command[command.index("-c:a") + 1], "aac")
        self.assertEqual(command[command.index("-b:a") + 1], "192k")
        self.assertTrue(self.output.is_file())

    def test_loops_still_image_banner(self):
        def fake_ffmpeg(command, **_kwargs):
            if "-show_entries" in command:
                return mock.Mock(returncode=0, stdout="30\n", stderr="")
            Path(command[-1]).write_bytes(b"rendered")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with (
            mock.patch("overlay.shutil.which", return_value="ffmpeg"),
            mock.patch(
                "overlay.subprocess.run",
                side_effect=fake_ffmpeg,
            ) as run,
        ):
            apply_banner_to_video(self.video, self.banner, self.output, duration=4)
        command = run.call_args_list[1].args[0]
        self.assertIn("-loop", command)
        self.assertIn("-framerate", command)

    def test_rejects_missing_inputs(self):
        with self.assertRaisesRegex(RenderFailure, "Видео не найдено"):
            apply_banner_to_video(self.root / "нет.mp4", self.banner, self.output)
        with self.assertRaisesRegex(RenderFailure, "Баннер не найден"):
            apply_banner_to_video(self.video, self.root / "нет.png", self.output)

    def test_rejects_bad_width_ratio(self):
        with self.assertRaisesRegex(RenderFailure, "Ширина баннера"):
            apply_banner_to_video(
                self.video, self.banner, self.output, width_ratio=1.5
            )

    def test_reports_unreadable_duration(self):
        with (
            mock.patch("overlay.shutil.which", return_value="ffmpeg"),
            mock.patch(
                "overlay.subprocess.run",
                return_value=mock.Mock(returncode=1, stdout="", stderr="broken"),
            ),
        ):
            with self.assertRaisesRegex(RenderFailure, "длительность"):
                apply_banner_to_video(self.video, self.banner, self.output)


class StampCliTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.video = self.root / "ролик.mp4"
        self.banner = self.root / "баннер.png"
        self.video.write_bytes(b"video")
        self.banner.write_bytes(b"png")

    def test_cli_accepts_stamp_arguments(self):
        args = main.parse_args(
            [
                "--stamp-video",
                str(self.video),
                "--banner-image",
                str(self.banner),
                "--stamp-duration",
                "3",
                "--stamp-width",
                "0.5",
            ]
        )
        self.assertEqual(args.stamp_video, self.video)
        self.assertEqual(args.banner_image, self.banner)
        self.assertEqual(args.stamp_duration, 3)
        self.assertEqual(args.stamp_width, 0.5)

    def test_cli_requires_banner_image(self):
        with redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):
                main.parse_args(["--stamp-video", str(self.video)])

    def test_cli_rejects_source_together_with_stamp(self):
        with redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):
                main.parse_args(
                    [
                        "https://example.test/v",
                        "--stamp-video",
                        str(self.video),
                        "--banner-image",
                        str(self.banner),
                    ]
                )

    def test_cli_rejects_banner_image_without_stamp(self):
        with redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):
                main.parse_args(
                    ["--file", str(self.video), "--banner-image", str(self.banner)]
                )

    def test_run_defaults_output_next_to_video(self):
        with mock.patch.object(main, "apply_banner_to_video") as apply_mock:
            apply_mock.return_value = self.root / "ролик_с_баннером.mp4"
            main.run(
                [
                    "--stamp-video",
                    str(self.video),
                    "--banner-image",
                    str(self.banner),
                ]
            )
        expected = self.video.with_name("ролик_с_баннером.mp4")
        self.assertEqual(apply_mock.call_args.args[2], expected)
        self.assertEqual(apply_mock.call_args.kwargs["duration"], 4.0)

    def test_run_rejects_output_over_source(self):
        with self.assertRaisesRegex(main.ClipMakerError, "совпадает"):
            main.run(
                [
                    "--stamp-video",
                    str(self.video),
                    "--banner-image",
                    str(self.banner),
                    "--stamp-output",
                    str(self.video),
                ]
            )


if __name__ == "__main__":
    unittest.main()
