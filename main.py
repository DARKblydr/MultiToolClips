"""Командная программа для создания вертикальных клипов из видео."""

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from version import __version__ as APP_VERSION

from cutter import (
    Clip,
    automatic_clips,
    even_clips,
    manual_clips,
    parse_manual_ranges,
    resolve_clip_length,
)
from overlay import (
    RenderFailure,
    apply_banner_to_video,
    banner_start_time,
    render_clip,
)
from transcriber import TranscriptionFailure, transcribe


class ClipMakerError(RuntimeError):
    """Ошибка, которую можно показать пользователю без traceback."""


def video_duration(path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise ClipMakerError(
            "Не найден ffprobe. Установите ffmpeg (он включает ffprobe) "
            "и добавьте его в PATH."
        )
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "format=duration:stream=codec_type",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise ClipMakerError(
            f"Не удалось прочитать видео «{path}» через ffprobe: "
            f"{result.stderr.strip()}"
        )
    try:
        metadata = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ClipMakerError("ffprobe вернул некорректные данные о видео.") from exc
    if not isinstance(metadata, dict):
        raise ClipMakerError("ffprobe вернул некорректные данные о видео.")
    streams = metadata.get("streams")
    if not isinstance(streams, list) or not any(
        isinstance(stream, dict) and stream.get("codec_type") == "video"
        for stream in streams
    ):
        raise ClipMakerError(f"В файле «{path}» не найдена видеодорожка.")
    video_format = metadata.get("format")
    if not isinstance(video_format, dict):
        raise ClipMakerError("ffprobe не вернул длительность видео.")
    try:
        duration = float(video_format["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ClipMakerError("ffprobe вернул некорректную длительность видео.") from exc
    if duration <= 0:
        raise ClipMakerError("Исходное видео пустое или имеет нулевую длительность.")
    return duration


def has_audio_stream(path: Path) -> bool:
    """Проверяет наличие звуковой дорожки через ffprobe."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return True
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        return True
    return "audio" in (result.stdout or "")


def clip_title(clip: Clip) -> str:
    """Формирует короткий тематический заголовок из начала фрагмента."""
    text = " ".join(str(word["text"]) for word in clip.words[:8]).strip()
    text = re.sub(r"\s+", " ", text).strip(" ,.!?—-")
    if len(text) > 48:
        text = text[:47].rsplit(" ", 1)[0].rstrip(" ,.!?—-") + "…"
    return text[:1].upper() + text[1:] if text else "Фрагмент видео"


def safe_filename(value: str) -> str:
    value = re.sub(r"[^\w-]+", "_", value, flags=re.UNICODE).strip("_")
    return (value[:48] or "фрагмент").lower()


def write_log(
    log_path: Path,
    source: str,
    clips: List[Clip],
    backgrounds: List[Path],
) -> None:
    try:
        with log_path.open("a", encoding="utf-8") as log:
            for index, (clip, background) in enumerate(
                zip(clips, backgrounds), start=1
            ):
                title = clip_title(clip)
                log.write(
                    f"клип_{index:02d}_{safe_filename(title)} | "
                    f"{clip.start:.2f}-{clip.end:.2f} сек. | "
                    f"фон: {background} | источник: {source}\n"
                )
    except OSError as exc:
        raise ClipMakerError(
            f"Видео созданы, но не удалось записать журнал «{log_path}»: {exc}"
        ) from exc


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Выбрать фрагменты из видео и собрать вертикальные клипы."
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"MultiToolClips {APP_VERSION}",
    )
    parser.add_argument("url", nargs="?", help="ссылка на доступное для загрузки видео")
    parser.add_argument(
        "--file",
        dest="file_path",
        type=Path,
        help="путь к локальному видеофайлу",
    )
    parser.add_argument(
        "--banner-video",
        type=Path,
        help="необязательный путь к видео, которое будет показано поверх клипа",
    )
    parser.add_argument(
        "--banner-duration",
        type=_positive_duration,
        default=6.0,
        metavar="SECONDS",
        help="длительность показа видео-баннера в секундах (по умолчанию: 6)",
    )
    parser.add_argument(
        "--stamp-video",
        type=Path,
        metavar="VIDEO",
        help="готовый ролик, в середину которого добавить баннер поверх кадра",
    )
    parser.add_argument(
        "--banner-image",
        type=Path,
        help="баннер (PNG/картинка или видео) для наложения по центру кадра",
    )
    parser.add_argument(
        "--stamp-duration",
        type=_positive_duration,
        default=4.0,
        metavar="SECONDS",
        help="длительность показа баннера при --stamp-video (по умолчанию: 4)",
    )
    parser.add_argument(
        "--stamp-width",
        type=float,
        default=0.75,
        metavar="RATIO",
        help="ширина баннера как доля ширины кадра при --stamp-video (по умолчанию: 0.75)",
    )
    parser.add_argument(
        "--stamp-output",
        type=Path,
        help="путь к результату для --stamp-video (по умолчанию: рядом с видео)",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="запустить графический интерфейс",
    )
    parser.add_argument(
        "--manual",
        help="ручные отрезки через запятую, например "
        "'00:10-00:50,01:05-01:45' (каждый 30–60 секунд)",
    )
    parser.add_argument("--count", type=int, default=5, help="число авто-клипов")
    parser.add_argument(
        "--length",
        type=float,
        default=None,
        help="длительность авто-клипа в секундах; если не задана — "
        "считается как длительность видео / --count",
    )
    parser.add_argument(
        "--parts",
        type=int,
        default=None,
        help="на сколько частей разрезать видео; длина клипа считается "
        "автоматически (расширяет --count)",
    )
    parser.add_argument(
        "--model",
        default="small",
        help="модель faster-whisper: tiny, base, small, medium, large-v3",
    )
    parser.add_argument("--device", default="auto", help="устройство модели")
    parser.add_argument(
        "--compute-type", default="auto", help="тип вычислений faster-whisper"
    )
    args = parser.parse_args(argv)
    if args.stamp_video is not None:
        if args.banner_image is None:
            parser.error("для --stamp-video укажите --banner-image")
        if args.url or args.file_path is not None:
            parser.error("--stamp-video не сочетается с ссылкой или --file")
        if not 0 < args.stamp_width <= 1:
            parser.error("--stamp-width должен быть долей от 0 до 1")
        return args
    if args.banner_image is not None or args.stamp_output is not None:
        parser.error("--banner-image/--stamp-output используются только с --stamp-video")
    if args.url and args.file_path is not None:
        parser.error("укажите либо ссылку, либо --file, но не оба источника")
    if not args.gui and not args.url and args.file_path is None:
        parser.error(
            "укажите ссылку, --file с локальным видео, --stamp-video "
            "с --banner-image или запустите GUI"
        )
    return args


def _positive_duration(value: str) -> float:
    try:
        duration = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("длительность должна быть числом") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise argparse.ArgumentTypeError("длительность должна быть больше нуля")
    return duration


def validate_video_file(file_path: Path, label: str) -> Path:
    """Проверяет существование файла и возвращает его абсолютный путь."""
    source = Path(file_path).expanduser()
    if not source.exists():
        raise ClipMakerError(f"{label} не найден: {source}")
    if not source.is_file():
        raise ClipMakerError(f"{label} по указанному пути не является файлом: {source}")
    try:
        return source.resolve()
    except OSError as exc:
        raise ClipMakerError(f"Не удалось открыть «{source}»: {exc}") from exc


def validate_local_video(file_path: Path) -> Path:
    """Проверяет локальный источник и возвращает абсолютный путь к файлу."""
    return validate_video_file(file_path, "Локальный видеофайл")


def process_video(
    url: Optional[str] = None,
    *,
    file_path: Optional[Path] = None,
    banner_video: Optional[Path] = None,
    banner_duration: float = 6.0,
    manual: Optional[str] = None,
    count: int = 5,
    clip_length: Optional[float] = None,
    model: str = "small",
    device: str = "auto",
    compute_type: str = "auto",
    output_dir: Path = Path("output"),
    background_dir: Path = Path("backgrounds"),
    progress: Optional[Callable[[str], None]] = None,
    on_progress: Optional[Callable[[int, int], None]] = None,
    max_clips: Optional[int] = None,
) -> List[Path]:
    """Общий CLI/GUI пайплайн; progress получает сообщения о текущем шаге.

    max_clips — ограничение лицензии: сколько клипов разрешено за запуск.
    """
    has_url = bool(url)
    has_local_file = file_path is not None
    if has_url == has_local_file:
        raise ClipMakerError("Укажите либо ссылку на видео, либо путь к локальному файлу.")
    if count < 1:
        raise ClipMakerError("Количество клипов должно быть положительным числом.")
    if max_clips is not None and 0 < max_clips < count:
        count = max_clips
    if clip_length is not None and not math.isfinite(clip_length):
        raise ClipMakerError("Длительность клипа должна быть числом.")
    local_source = validate_local_video(file_path) if file_path is not None else None
    if not math.isfinite(banner_duration) or banner_duration <= 0:
        raise ClipMakerError("Длительность видео-баннера должна быть больше нуля.")
    banner_source = (
        validate_video_file(banner_video, "Видео-баннер")
        if banner_video is not None
        else None
    )
    if banner_source is not None:
        video_duration(banner_source)

    def report(message: str) -> None:
        if progress is None:
            print(message)
        else:
            progress(message)

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        background_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ClipMakerError(
            f"Нет доступа для создания папки output/ или backgrounds/: {exc}"
        ) from exc

    try:
        from background import choose_backgrounds
    except ImportError as exc:
        raise ClipMakerError(
            "Не установлены Python-зависимости проекта. Выполните "
            "python -m pip install -r requirements.txt."
        ) from exc

    try:
        with tempfile.TemporaryDirectory(prefix="youtube_clips_") as temp_name:
            temp_dir = Path(temp_name)
            if local_source is not None:
                source = local_source
                source_label = str(local_source)
                report(f"Использую локальное видео: {source}")
            else:
                if not url:
                    raise ClipMakerError("Не указана ссылка на исходное видео.")
                try:
                    from downloader import DownloadFailure, download_video
                except ImportError as exc:
                    raise ClipMakerError(
                        "Не установлены Python-зависимости проекта. Выполните "
                        "python -m pip install -r requirements.txt."
                    ) from exc
                report("Загружаю видео…")
                try:
                    source = download_video(url, temp_dir)
                except DownloadFailure as exc:
                    raise ClipMakerError(str(exc)) from exc
                source_label = url
            duration = video_duration(source)

            if has_audio_stream(source):
                report(f"Распознаю речь моделью {model}…")
                words = transcribe(
                    source,
                    model_name=model,
                    device=device,
                    compute_type=compute_type,
                )
            else:
                report("В видео нет звуковой дорожки — режу равномерно по времени.")
                words = []
            if manual:
                ranges = parse_manual_ranges(manual)
                clips = manual_clips(ranges, duration, words)
            else:
                try:
                    effective_length = resolve_clip_length(
                        duration, count, clip_length
                    )
                except ValueError as exc:
                    raise ClipMakerError(str(exc)) from exc
                if clip_length is None:
                    report(
                        f"Длина клипа рассчитана автоматически: "
                        f"{effective_length:.1f} сек. "
                        f"({duration:.0f} сек. / {count})"
                    )
                    clips = even_clips(duration, words, count)
                else:
                    clips = automatic_clips(
                        duration, words, count=count, clip_length=effective_length
                    )

            if banner_source is not None:
                try:
                    for clip in clips:
                        banner_start_time(clip.end - clip.start, banner_duration)
                except RenderFailure as exc:
                    raise ClipMakerError(str(exc)) from exc

            backgrounds = choose_backgrounds(
                background_dir, len(clips), temp_dir
            )
            report(f"Собираю клипы ({len(clips)})…")
            outputs = []
            for index, (clip, background) in enumerate(
                zip(clips, backgrounds), start=1
            ):
                title = clip_title(clip)
                filename = (
                    f"клип_{index:02d}_{safe_filename(title)}.mp4"
                )
                target = output_dir / filename
                render_clip(
                    source,
                    background,
                    clip,
                    title,
                    target,
                    temp_dir,
                    banner_video=banner_source,
                    banner_duration=banner_duration,
                )
                outputs.append(target)
                if on_progress is not None:
                    on_progress(index, len(clips))
                report(f"Готово: {target}")
            write_log(output_dir / "clips.log", source_label, clips, backgrounds)
            report(f"Журнал: {output_dir / 'clips.log'}")
            return outputs
    except (TranscriptionFailure, RenderFailure, ValueError) as exc:
        raise ClipMakerError(str(exc)) from exc
    except OSError as exc:
        raise ClipMakerError(
            f"Ошибка доступа к файлу или папке. Проверьте права записи: {exc}"
        ) from exc


def _stamp_banner(args: argparse.Namespace) -> Path:
    """Накладывает баннер по центру кадра на середине готового ролика."""
    video = validate_video_file(args.stamp_video, "Готовое видео")
    banner = validate_video_file(args.banner_image, "Баннер")
    output = (
        args.stamp_output.expanduser()
        if args.stamp_output is not None
        else video.with_name(f"{video.stem}_с_баннером{video.suffix or '.mp4'}")
    )
    if output.resolve() == video.resolve():
        raise ClipMakerError(
            "Результат совпадает с исходным видео. Укажите другой --stamp-output."
        )
    print(f"Добавляю баннер в «{video}» ({args.stamp_duration:g} сек. по центру)…")
    try:
        return apply_banner_to_video(
            video,
            banner,
            output,
            duration=args.stamp_duration,
            width_ratio=args.stamp_width,
        )
    except RenderFailure as exc:
        raise ClipMakerError(str(exc)) from exc


def report_integrity_warnings() -> None:
    """Мягко сообщает о проблемах целостности сборки, не прерывая работу."""
    try:
        from brand.guard import verify_runtime
    except Exception:
        return
    try:
        report = verify_runtime()
    except Exception:
        return
    if report.ok:
        return
    for warning in report.warnings:
        print(f"Предупреждение: {warning}", file=sys.stderr)


def run(argv: Optional[Sequence[str]] = None) -> int:
    report_integrity_warnings()
    args = parse_args(argv)
    if args.stamp_video is not None:
        _stamp_banner(args)
        return 0
    if args.gui:
        from launcher import launch_gui

        launch_gui()
        return 0

    count = args.parts if args.parts is not None else args.count
    process_video(
        args.url,
        file_path=args.file_path,
        banner_video=args.banner_video,
        banner_duration=args.banner_duration,
        manual=args.manual,
        count=count,
        clip_length=args.length,
        model=args.model,
        device=args.device,
        compute_type=args.compute_type,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except ClipMakerError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        raise SystemExit(1)
