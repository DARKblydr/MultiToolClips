"""Миниатюры готовых клипов через ffmpeg — для предпоказа в интерфейсе."""

import shutil
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

THUMB_W, THUMB_H = 162, 288   # 9:16


def _ffmpeg() -> Optional[str]:
    found = shutil.which("ffmpeg")
    if found:
        return found
    appdata = Path.home() / "AppData" / "Local" / "YouTubeTikTokClips" / "ffmpeg" / "bin" / "ffmpeg.exe"
    if appdata.is_file():
        return str(appdata)
    return None


_FFMPEG_CACHE = {"checked": False, "path": None}


def _ffmpeg_cached() -> Optional[str]:
    """Ищет ffmpeg один раз за процесс; отсутствие не кэширует."""
    if _FFMPEG_CACHE["checked"] and _FFMPEG_CACHE["path"]:
        return _FFMPEG_CACHE["path"]
    path = _ffmpeg()
    if path:
        _FFMPEG_CACHE["path"] = path
        _FFMPEG_CACHE["checked"] = True
    return path


def make_thumb(video: Path, dest: Path, at: float = 1.0) -> Optional[Path]:
    """Вырезает кадр на отметке `at` секунд и сохраняет уменьшенную копию."""
    ffmpeg = _ffmpeg_cached()
    if ffmpeg is None or not Path(video).is_file():
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{at:.2f}",
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-vf",
        f"scale={THUMB_W}:{THUMB_H}:force_original_aspect_ratio=decrease,"
        f"pad={THUMB_W}:{THUMB_H}:(ow-iw)/2:(oh-ih)/2:color=#0E0A17",
        str(dest),
    ]
    try:
        result = subprocess.run(command, capture_output=True, check=False,
                                timeout=60)
    except subprocess.TimeoutExpired:
        return None
    if result.returncode != 0 or not dest.is_file():
        return None
    return dest


def recent_clips(folder: Path, limit: int = 8) -> List[Tuple[Path, float]]:
    """Последние готовые клипы: (путь, время изменения)."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    entries = []
    for path in folder.glob("*.mp4"):
        try:
            if path.is_file():
                entries.append((path, path.stat().st_mtime))
        except OSError:
            continue
    entries.sort(key=lambda item: item[1], reverse=True)
    return entries[:limit]


def thumbs_for(folder: Path, limit: int = 8, at: float = 1.0):
    """Готовит миниатюры для последних клипов: [(видео, миниатюра|None)]."""
    cache = Path(folder) / ".thumbs"
    result = []
    for video, mtime in recent_clips(folder, limit):
        dest = cache / f"{video.stem}.png"
        try:
            fresh = dest.is_file() and dest.stat().st_mtime >= mtime
        except OSError:
            fresh = False
        if not fresh:
            make_thumb(video, dest, at)
        result.append((video, dest if dest.is_file() else None))
    return result
