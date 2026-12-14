import io
import os
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

import launcher


class FakeResponse:
    def __init__(self, content, url):
        self.content = io.BytesIO(content)
        self.url = url
        self.headers = {"Content-Length": str(len(content))}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.content.close()

    def geturl(self):
        return self.url

    def read(self, size=-1):
        return self.content.read(size)


def make_ffmpeg_archive():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("ffmpeg-release-essentials/bin/ffmpeg.exe", b"ffmpeg")
        archive.writestr("ffmpeg-release-essentials/bin/ffprobe.exe", b"ffprobe")
    return buffer.getvalue()


class FfmpegBootstrapTests(unittest.TestCase):
    def test_allows_https_github_release_redirect(self):
        launcher._validate_ffmpeg_url(
            "https://release-assets.githubusercontent.com/download/ffmpeg.zip"
        )

    def test_rejects_untrusted_redirect_host(self):
        with self.assertRaisesRegex(RuntimeError, "URL/перенаправление"):
            launcher._validate_ffmpeg_url("https://example.com/ffmpeg.zip")

    def test_downloads_and_installs_mocked_local_zip(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(
            launcher.sys, "platform", "win32"
        ), mock.patch.object(
            launcher, "_app_data_dir", return_value=Path(temporary) / "app"
        ), mock.patch.object(
            launcher,
            "_ffmpeg_directory",
            return_value=Path(temporary) / "app" / "ffmpeg" / "bin",
        ), mock.patch.object(
            launcher.urllib.request,
            "urlopen",
            return_value=FakeResponse(
                make_ffmpeg_archive(),
                "https://github.com/GyanD/codexffmpeg/releases/download/test/ffmpeg.zip",
            ),
        ), mock.patch.object(
            launcher, "_check_ffmpeg_pair", return_value=""
        ), mock.patch.object(
            launcher, "_ffmpeg_problem", return_value=None
        ), mock.patch.dict(os.environ, {"PATH": ""}):
            launcher._download_ffmpeg()
            installed = Path(temporary) / "app" / "ffmpeg" / "bin"
            self.assertEqual(
                (installed / "ffmpeg.exe").read_bytes(),
                b"ffmpeg",
            )
            self.assertEqual(
                (installed / "ffprobe.exe").read_bytes(),
                b"ffprobe",
            )
            self.assertTrue(os.environ["PATH"].startswith(str(installed)))

    def test_reports_http_status_without_swallowing_it(self):
        error = urllib.error.HTTPError(
            launcher.FFMPEG_DOWNLOAD_URL, 503, "Service Unavailable", {}, None
        )
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(
            launcher.sys, "platform", "win32"
        ), mock.patch.object(
            launcher, "_app_data_dir", return_value=Path(temporary) / "app"
        ), mock.patch.object(
            launcher.urllib.request, "urlopen", side_effect=error
        ):
            with self.assertRaisesRegex(RuntimeError, "HTTP: сервер FFmpeg вернул 503"):
                launcher._download_ffmpeg()

    def test_reports_network_failure_without_swallowing_it(self):
        error = urllib.error.URLError(TimeoutError("timed out"))
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(
            launcher.sys, "platform", "win32"
        ), mock.patch.object(
            launcher, "_app_data_dir", return_value=Path(temporary) / "app"
        ), mock.patch.object(
            launcher.urllib.request, "urlopen", side_effect=error
        ):
            with self.assertRaisesRegex(RuntimeError, "Сеть: превышено время ожидания"):
                launcher._download_ffmpeg()

    def test_reports_non_zip_download(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(
            launcher.sys, "platform", "win32"
        ), mock.patch.object(
            launcher, "_app_data_dir", return_value=Path(temporary) / "app"
        ), mock.patch.object(
            launcher.urllib.request,
            "urlopen",
            return_value=FakeResponse(
                b"<html>temporary server error</html>",
                "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "ZIP: полученный файл"):
                launcher._download_ffmpeg()

    def test_rejects_zip_path_traversal(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("../outside.txt", "unsafe")
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(
            launcher.sys, "platform", "win32"
        ), mock.patch.object(
            launcher, "_app_data_dir", return_value=Path(temporary) / "app"
        ), mock.patch.object(
            launcher.urllib.request,
            "urlopen",
            return_value=FakeResponse(
                buffer.getvalue(),
                "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "ZIP: найден недопустимый путь"):
                launcher._download_ffmpeg()
            self.assertFalse((Path(temporary) / "outside.txt").exists())

    def test_ffmpeg_missing_from_path_has_actionable_diagnostic(self):
        with mock.patch.object(launcher, "_ffmpeg_directory", return_value=Path(".")), (
            mock.patch.object(launcher.shutil, "which", return_value=None)
        ):
            problem = launcher._ffmpeg_problem()
        self.assertIn("PATH:", problem)
        self.assertIn("ffmpeg", problem)
        self.assertIn("ffprobe", problem)

    def test_ffmpeg_nonzero_exit_has_actionable_diagnostic(self):
        failed = mock.Mock(returncode=1, stderr="missing DLL", stdout="")
        with mock.patch.object(launcher.subprocess, "run", return_value=failed):
            problem = launcher._check_ffmpeg_pair(
                Path("ffmpeg.exe"), Path("ffprobe.exe")
            )
        self.assertIn("PATH/запуск:", problem)
        self.assertIn("missing DLL", problem)


if __name__ == "__main__":
    unittest.main()
