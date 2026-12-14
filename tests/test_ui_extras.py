import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from brand import glow, icons, preview, settings, theme

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


class SettingsIOTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.target = Path(self.temporary.name) / "BRUT" / "settings.json"

    def test_save_creates_file_and_roundtrip(self):
        with mock.patch.object(settings, "settings_path", return_value=self.target):
            settings.save_settings({"модель": "small", "count": 15, "flag": True})
            self.assertTrue(self.target.is_file())
            self.assertEqual(
                settings.load_settings(),
                {"модель": "small", "count": 15, "flag": True},
            )

    def test_save_is_utf8_readable(self):
        with mock.patch.object(settings, "settings_path", return_value=self.target):
            settings.save_settings({"модель": "большая"})
            payload = json.loads(self.target.read_text(encoding="utf-8"))
        self.assertEqual(payload, {"модель": "большая"})

    def test_save_leaves_no_temp_file(self):
        with mock.patch.object(settings, "settings_path", return_value=self.target):
            settings.save_settings({"a": 1})
        self.assertEqual([p.name for p in self.target.parent.iterdir()], ["settings.json"])

    def test_save_ignores_unwritable_path(self):
        blocked = Path(self.temporary.name) / "file" / "settings.json"
        blocked.parent.write_text("занято", encoding="utf-8")
        with mock.patch.object(settings, "settings_path", return_value=blocked):
            settings.save_settings({"a": 1})
        with mock.patch.object(settings, "settings_path", return_value=blocked):
            self.assertEqual(settings.load_settings(), {})

    def test_broken_json_returns_empty(self):
        self.target.parent.mkdir(parents=True, exist_ok=True)
        self.target.write_text("{это не json", encoding="utf-8")
        with mock.patch.object(settings, "settings_path", return_value=self.target):
            self.assertEqual(settings.load_settings(), {})

    def test_non_dict_json_returns_empty(self):
        self.target.parent.mkdir(parents=True, exist_ok=True)
        self.target.write_text("[1, 2, 3]", encoding="utf-8")
        with mock.patch.object(settings, "settings_path", return_value=self.target):
            self.assertEqual(settings.load_settings(), {})

    def test_missing_file_returns_empty(self):
        with mock.patch.object(settings, "settings_path", return_value=self.target):
            self.assertEqual(settings.load_settings(), {})

    def test_non_string_keys_are_dropped(self):
        self.target.parent.mkdir(parents=True, exist_ok=True)
        self.target.write_text('{"ok": 1, "2": 2}', encoding="utf-8")
        with mock.patch.object(settings, "settings_path", return_value=self.target):
            self.assertEqual(settings.load_settings(), {"ok": 1, "2": 2})


class PickTests(unittest.TestCase):
    def test_string_default(self):
        self.assertEqual(settings.pick({"model": "tiny"}, "model", "small"), "tiny")
        self.assertEqual(settings.pick({"model": 5}, "model", "small"), "small")
        self.assertEqual(settings.pick({}, "model", "small"), "small")

    def test_int_default(self):
        self.assertEqual(settings.pick({"count": 7}, "count", 3), 7)
        self.assertEqual(settings.pick({"count": "7"}, "count", 3), 3)
        self.assertEqual(settings.pick({}, "count", 3), 3)

    def test_float_default(self):
        self.assertEqual(settings.pick({"size": 2.5}, "size", 1.0), 2.5)
        self.assertEqual(settings.pick({"size": 2}, "size", 1.0), 2.0)
        self.assertIsInstance(settings.pick({"size": 2}, "size", 1.0), float)
        self.assertEqual(settings.pick({"size": "x"}, "size", 1.0), 1.0)

    def test_bool_default(self):
        self.assertIs(settings.pick({"flag": False}, "flag", True), False)
        self.assertIs(settings.pick({"flag": 0}, "flag", True), True)
        self.assertIs(settings.pick({}, "flag", True), True)

    def test_none_default_returns_value(self):
        self.assertIsNone(settings.pick({}, "nothing", None))
        self.assertEqual(settings.pick({"k": "v"}, "k", None), "v")

    def test_list_default(self):
        self.assertEqual(settings.pick({"items": [1]}, "items", []), [1])
        self.assertEqual(settings.pick({"items": "нет"}, "items", []), [])


class RecentClipsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def _video(self, name, mtime):
        path = self.root / name
        path.write_bytes(b"video")
        os.utime(path, (mtime, mtime))
        return path

    def test_sorts_by_mtime_desc(self):
        old = self._video("old.mp4", 1_600_000_000)
        new = self._video("new.mp4", 1_700_000_000)
        mid = self._video("mid.mp4", 1_650_000_000)
        found = preview.recent_clips(self.root)
        self.assertEqual([path for path, _ in found], [new, mid, old])
        self.assertAlmostEqual(found[0][1], new.stat().st_mtime, places=2)

    def test_respects_limit(self):
        for index in range(5):
            self._video(f"clip{index}.mp4", 1_600_000_000 + index)
        found = preview.recent_clips(self.root, limit=2)
        self.assertEqual([path.name for path, _ in found], ["clip4.mp4", "clip3.mp4"])

    def test_ignores_other_extensions_and_dirs(self):
        self._video("keep.mp4", 1_600_000_000)
        (self.root / "notes.txt").write_text("x", encoding="utf-8")
        (self.root / "folder.mp4").mkdir()
        found = preview.recent_clips(self.root)
        self.assertEqual([path.name for path, _ in found], ["keep.mp4"])

    def test_missing_folder_returns_empty(self):
        self.assertEqual(preview.recent_clips(self.root / "нет"), [])


class MakeThumbTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.video = self.root / "clip.mp4"
        self.video.write_bytes(b"video")
        self.dest = self.root / ".thumbs" / "clip.png"
        preview._FFMPEG_CACHE["checked"] = False
        preview._FFMPEG_CACHE["path"] = None

    def test_none_without_ffmpeg(self):
        with mock.patch.object(preview.shutil, "which", return_value=None), mock.patch.object(
            preview.Path, "home", return_value=self.root / "nohome"
        ), mock.patch.object(preview.subprocess, "run") as run:
            self.assertIsNone(preview.make_thumb(self.video, self.dest))
        run.assert_not_called()
        self.assertFalse(self.dest.exists())

    def test_none_for_missing_file(self):
        with mock.patch.object(preview, "_ffmpeg", return_value="ffmpeg"), mock.patch.object(
            preview.subprocess, "run"
        ) as run:
            self.assertIsNone(preview.make_thumb(self.root / "нет.mp4", self.dest))
        run.assert_not_called()

    def test_none_when_ffmpeg_fails(self):
        not_video = self.root / "файл.txt"
        not_video.write_text("это не видео", encoding="utf-8")
        failed = mock.Mock(returncode=1, stdout=b"", stderr=b"Invalid data found")
        with mock.patch.object(preview, "_ffmpeg", return_value="ffmpeg"), mock.patch.object(
            preview.subprocess, "run", return_value=failed
        ):
            self.assertIsNone(preview.make_thumb(not_video, self.dest))
        self.assertFalse(self.dest.exists())

    def test_returns_dest_when_ffmpeg_succeeds(self):
        def fake_run(command, **kwargs):
            Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
            Path(command[-1]).write_bytes(b"png")
            return mock.Mock(returncode=0, stdout=b"", stderr=b"")

        with mock.patch.object(preview, "_ffmpeg", return_value="ffmpeg"), mock.patch.object(
            preview.subprocess, "run", side_effect=fake_run
        ):
            self.assertEqual(preview.make_thumb(self.video, self.dest), self.dest)
        self.assertTrue(self.dest.is_file())


class ThumbsForTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def _video(self, name, mtime):
        path = self.root / name
        path.write_bytes(b"video")
        os.utime(path, (mtime, mtime))
        return path

    def test_pairs_and_cache_dir(self):
        bottom = self._video("bottom.mp4", 1_600_000_000)
        top = self._video("top.mp4", 1_700_000_000)

        def fake_thumb(video, dest, at=1.0):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"png")
            return dest

        with mock.patch.object(preview, "make_thumb", side_effect=fake_thumb):
            pairs = preview.thumbs_for(self.root, limit=2)

        self.assertEqual([video for video, _ in pairs], [top, bottom])
        self.assertEqual([thumb.name for _, thumb in pairs], ["top.png", "bottom.png"])
        for _, thumb in pairs:
            self.assertEqual(thumb.parent, self.root / ".thumbs")
        self.assertTrue((self.root / ".thumbs" / "top.png").is_file())

    def test_thumb_none_when_make_thumb_fails(self):
        self._video("clip.mp4", 1_600_000_000)
        with mock.patch.object(preview, "make_thumb", return_value=None):
            pairs = preview.thumbs_for(self.root)
        self.assertEqual(len(pairs), 1)
        self.assertIsNone(pairs[0][1])

    def test_fresh_thumb_is_not_rebuilt(self):
        video = self._video("clip.mp4", 1_600_000_000)
        cache = self.root / ".thumbs"
        cache.mkdir()
        thumb = cache / "clip.png"
        thumb.write_bytes(b"png")
        os.utime(thumb, (video.stat().st_mtime + 10, video.stat().st_mtime + 10))
        with mock.patch.object(preview, "make_thumb") as make:
            pairs = preview.thumbs_for(self.root)
        make.assert_not_called()
        self.assertEqual(pairs, [(video, thumb)])

    def test_empty_folder(self):
        self.assertEqual(preview.thumbs_for(self.root), [])


class IconsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.out = Path(self.temporary.name) / "icons"

    def test_build_creates_all_icons(self):
        made = icons.build(self.out)
        expected = len(icons.ICONS) * len(icons.PALETTE)
        self.assertGreaterEqual(len(icons.ICONS), 6)
        self.assertEqual(len(icons.PALETTE), 3)
        self.assertEqual(len(made), expected)
        self.assertEqual(len(list(self.out.glob("*.png"))), expected)

    def test_every_icon_is_32_rgba_and_transparent_corner(self):
        for key, path in icons.build(self.out).items():
            with self.subTest(icon=key):
                self.assertTrue(path.is_file())
                with Image.open(path) as image:
                    self.assertEqual(image.size, (32, 32))
                    self.assertEqual(image.mode, "RGBA")
                    self.assertEqual(image.getpixel((0, 0))[3], 0)
                    self.assertEqual(image.getpixel((31, 31))[3], 0)

    def test_expected_names(self):
        made = icons.build(self.out)
        expected = {f"{name}-{tone}" for name in icons.ICONS for tone in icons.PALETTE}
        self.assertEqual(set(made), expected)


class ThemeConstantsTests(unittest.TestCase):
    def test_palette_is_valid_hex(self):
        for name in ("BG", "SURFACE", "SURFACE_2", "TEXT", "MUTED"):
            with self.subTest(constant=name):
                value = getattr(theme, name)
                self.assertIsInstance(value, str)
                self.assertRegex(value, HEX_RE)

    def test_accents_shape(self):
        self.assertGreaterEqual(len(theme.ACCENTS), 4)
        for name, colours in theme.ACCENTS.items():
            with self.subTest(accent=name):
                self.assertEqual(len(colours), 4)
                for colour in colours:
                    self.assertRegex(colour, HEX_RE)

    def test_default_accent_present(self):
        self.assertIn(theme.DEFAULT_ACCENT, theme.ACCENTS)

    def test_icon_path(self):
        found = theme.icon_path("cut")
        self.assertIsNotNone(found)
        self.assertTrue(Path(found).is_file())
        self.assertEqual(Path(found).name, "cut-text.png")
        self.assertIsNone(theme.icon_path("такой-иконки-нет"))
        self.assertIsNone(theme.icon_path("cut", tone="нет-такого-тона"))


class GlowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.out = Path(self.temporary.name) / "glow"

    def test_build_creates_two_rgba_images(self):
        made = glow.build(self.out)
        self.assertEqual([Path(path).name for path in made], ["halo.png", "glow-corner.png"])
        for path in made:
            with self.subTest(image=Path(path).name):
                self.assertTrue(Path(path).is_file())
                with Image.open(path) as image:
                    self.assertEqual(image.mode, "RGBA")
                    self.assertGreater(image.size[0], 0)
                    self.assertGreater(image.size[1], 0)

    def test_halo_and_corner_fade_to_transparency(self):
        made = glow.build(self.out)
        for path in made:
            with self.subTest(image=Path(path).name):
                with Image.open(path) as image:
                    alpha = image.getchannel("A")
                    low, high = alpha.getextrema()
                    self.assertLess(low, 16)
                    self.assertGreater(high, 32)
                    self.assertLess(alpha.getpixel((0, 0)), 16)
                    self.assertGreater(
                        alpha.getpixel((image.size[0] // 2, image.size[1] // 2)), 32
                    )


if __name__ == "__main__":
    unittest.main()
