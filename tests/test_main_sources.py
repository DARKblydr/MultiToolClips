import io
import json
import sys
import tempfile
import types
import unittest
from contextlib import ExitStack, redirect_stderr
from pathlib import Path
from unittest import mock

import main


class VideoSourceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.clip = main.Clip(0, 40, [])
        self.background = self.root / "background.jpg"

    def _mock_pipeline(self):
        return (
            mock.patch.object(main, "video_duration", return_value=45),
            mock.patch.object(main, "transcribe", return_value=[]),
            mock.patch.object(main, "automatic_clips", return_value=[self.clip]),
            mock.patch.object(main, "render_clip"),
            mock.patch.object(main, "write_log"),
        )

    def test_cli_accepts_local_path_with_spaces_and_cyrillic(self):
        source = self.root / "моё видео с пробелами.mp4"
        args = main.parse_args(["--file", str(source)])
        self.assertEqual(args.file_path, source)
        self.assertIsNone(args.url)

    def test_cli_accepts_banner_path_and_duration(self):
        source = self.root / "основное видео.mp4"
        banner = self.root / "баннер с пробелами.mp4"
        args = main.parse_args(
            [
                "--file",
                str(source),
                "--banner-video",
                str(banner),
                "--banner-duration",
                "4.5",
            ]
        )
        self.assertEqual(args.file_path, source)
        self.assertEqual(args.banner_video, banner)
        self.assertEqual(args.banner_duration, 4.5)

    def test_cli_rejects_invalid_banner_durations(self):
        source = self.root / "video.mp4"
        for duration in ("0", "-1", "nan", "inf", "not-a-number"):
            with self.subTest(duration=duration):
                with redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        main.parse_args(
                            [
                                "--file",
                                str(source),
                                "--banner-duration",
                                duration,
                            ]
                        )

    def test_local_file_skips_downloader_and_uses_shared_pipeline(self):
        source = self.root / "моё видео с пробелами.mp4"
        source.write_bytes(b"mock video")
        output_dir = self.root / "output"
        background_dir = self.root / "backgrounds"
        background = types.ModuleType("background")
        background.choose_backgrounds = mock.Mock(return_value=[self.background])
        pipeline_mocks = self._mock_pipeline()

        with mock.patch.dict(
            sys.modules, {"background": background, "downloader": None}
        ):
            with ExitStack() as stack:
                duration = stack.enter_context(pipeline_mocks[0])
                transcribe = stack.enter_context(pipeline_mocks[1])
                stack.enter_context(pipeline_mocks[2])
                render = stack.enter_context(pipeline_mocks[3])
                write_log = stack.enter_context(pipeline_mocks[4])
                outputs = main.process_video(
                    file_path=source,
                    output_dir=output_dir,
                    background_dir=background_dir,
                )

        duration.assert_called_once_with(source.resolve())
        transcribe.assert_called_once()
        self.assertEqual(transcribe.call_args.args[0], source.resolve())
        render.assert_called_once()
        self.assertEqual(render.call_args.args[0], source.resolve())
        self.assertEqual(len(outputs), 1)
        self.assertEqual(outputs[0].parent, output_dir)
        self.assertEqual(source.read_bytes(), b"mock video")
        background.choose_backgrounds.assert_called_once()
        write_log.assert_called_once()
        self.assertEqual(write_log.call_args.args[1], str(source.resolve()))

    def test_existing_url_path_still_downloads_and_logs_url(self):
        url = "https://example.test/video"
        args = main.parse_args([url])
        self.assertEqual(args.url, url)
        self.assertIsNone(args.file_path)
        downloaded = self.root / "source.mp4"
        background = types.ModuleType("background")
        background.choose_backgrounds = mock.Mock(return_value=[self.background])
        downloader = types.ModuleType("downloader")
        downloader.DownloadFailure = type("DownloadFailure", (RuntimeError,), {})
        downloader.download_video = mock.Mock(return_value=downloaded)
        pipeline_mocks = self._mock_pipeline()

        with mock.patch.dict(
            sys.modules, {"background": background, "downloader": downloader}
        ):
            with ExitStack() as stack:
                stack.enter_context(pipeline_mocks[0])
                transcribe = stack.enter_context(pipeline_mocks[1])
                stack.enter_context(pipeline_mocks[2])
                render = stack.enter_context(pipeline_mocks[3])
                write_log = stack.enter_context(pipeline_mocks[4])
                outputs = main.process_video(
                    url,
                    output_dir=self.root / "output",
                    background_dir=self.root / "backgrounds",
                )

        downloader.download_video.assert_called_once()
        self.assertEqual(downloader.download_video.call_args.args[0], url)
        transcribe.assert_called_once_with(
            downloaded,
            model_name="small",
            device="auto",
            compute_type="auto",
        )
        self.assertEqual(render.call_args.args[0], downloaded)
        background.choose_backgrounds.assert_called_once()
        self.assertEqual(len(outputs), 1)
        self.assertEqual(write_log.call_args.args[1], url)

    def test_rejects_missing_file_and_directory(self):
        with self.assertRaisesRegex(main.ClipMakerError, "не найден"):
            main.process_video(file_path=self.root / "missing.mp4")
        with self.assertRaisesRegex(main.ClipMakerError, "не является файлом"):
            main.process_video(file_path=self.root)

    def test_rejects_missing_banner_before_processing(self):
        source = self.root / "video.mp4"
        source.touch()
        with self.assertRaisesRegex(main.ClipMakerError, "Видео-баннер не найден"):
            main.process_video(
                file_path=source,
                banner_video=self.root / "missing banner.mp4",
            )

    def test_local_source_passes_banner_to_renderer(self):
        source = self.root / "основное видео.mp4"
        banner = self.root / "баннер с пробелами.mp4"
        source.touch()
        banner.touch()
        background = types.ModuleType("background")
        background.choose_backgrounds = mock.Mock(return_value=[self.background])
        pipeline_mocks = self._mock_pipeline()

        with mock.patch.dict(
            sys.modules, {"background": background, "downloader": None}
        ):
            with ExitStack() as stack:
                stack.enter_context(
                    mock.patch.object(main, "video_duration", side_effect=[12, 45])
                )
                stack.enter_context(pipeline_mocks[1])
                stack.enter_context(pipeline_mocks[2])
                render = stack.enter_context(pipeline_mocks[3])
                stack.enter_context(pipeline_mocks[4])
                main.process_video(
                    file_path=source,
                    banner_video=banner,
                    banner_duration=6,
                    output_dir=self.root / "output",
                    background_dir=self.root / "backgrounds",
                )

        render.assert_called_once()
        self.assertEqual(
            render.call_args.kwargs["banner_video"],
            banner.resolve(),
        )
        self.assertEqual(render.call_args.kwargs["banner_duration"], 6)

    def test_video_duration_requires_a_video_stream(self):
        response = mock.Mock(
            returncode=0,
            stdout=json.dumps({"streams": [], "format": {"duration": "45"}}),
            stderr="",
        )
        with (
            mock.patch.object(main.shutil, "which", return_value="ffprobe"),
            mock.patch.object(main.subprocess, "run", return_value=response),
        ):
            with self.assertRaisesRegex(main.ClipMakerError, "не найдена видеодорожка"):
                main.video_duration(self.root / "not-a-video.txt")

    def test_video_duration_reads_ffprobe_json_for_video(self):
        response = mock.Mock(
            returncode=0,
            stdout=json.dumps(
                {
                    "streams": [{"codec_type": "video"}],
                    "format": {"duration": "45.5"},
                }
            ),
            stderr="",
        )
        with (
            mock.patch.object(main.shutil, "which", return_value="ffprobe"),
            mock.patch.object(main.subprocess, "run", return_value=response) as run,
        ):
            self.assertEqual(main.video_duration(self.root / "video.mp4"), 45.5)
        self.assertIn("v:0", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
