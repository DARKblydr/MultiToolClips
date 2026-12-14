"""Загрузка исходного видео с помощью yt-dlp."""

from pathlib import Path

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError


class DownloadFailure(RuntimeError):
    """Понятная ошибка загрузки видео."""


def download_video(url: str, destination: Path) -> Path:
    """Загружает URL в destination/source.mp4 и возвращает путь к файлу."""
    destination.mkdir(parents=True, exist_ok=True)
    output = destination / "source.%(ext)s"
    options = {
        "format": "bv*+ba/b",
        "outtmpl": str(output),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "continuedl": True,
    }

    try:
        with YoutubeDL(options) as ydl:
            result = ydl.extract_info(url, download=True)
            if not result:
                raise DownloadFailure("yt-dlp не получил информацию о видео.")
            downloaded = Path(ydl.prepare_filename(result))
            merged = downloaded.with_suffix(".mp4")
            if merged.is_file():
                return merged
            if downloaded.is_file():
                return downloaded

            # При выборе одного формата расширение в prepare_filename может
            # отличаться от фактического, поэтому проверяем созданные файлы.
            candidates = sorted(destination.glob("source.*"))
            if candidates:
                return candidates[0]
            raise DownloadFailure("Загрузка завершилась, но видеофайл не найден.")
    except DownloadFailure:
        raise
    except DownloadError as exc:
        message = str(exc).strip() or "yt-dlp не смог загрузить видео."
        raise DownloadFailure(
            f"Не удалось загрузить видео по ссылке. Проверьте URL, доступность "
            f"ролика и подключение к интернету.\nПричина yt-dlp: {message}"
        ) from exc
    except OSError as exc:
        raise DownloadFailure(
            f"Не удалось записать загруженное видео в «{destination}»: {exc}"
        ) from exc
