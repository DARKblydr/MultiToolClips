"""Создание вертикального видео, градиентной композиции и ASS-субтитров."""

import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from cutter import Clip

OUTPUT_WIDTH = 1080
OUTPUT_HEIGHT = 1920
TOP_HEIGHT = 1300  # Измените эту высоту, чтобы изменить долю исходного видео.
BOTTOM_HEIGHT = OUTPUT_HEIGHT - TOP_HEIGHT
FPS = 30


class RenderFailure(RuntimeError):
    """Ошибка сборки итогового видео."""


def banner_start_time(clip_duration: float, banner_duration: float) -> float:
    """Возвращает начало показа баннера, центрированного на середине клипа."""
    if not math.isfinite(banner_duration) or banner_duration <= 0:
        raise RenderFailure("Длительность видео-баннера должна быть больше нуля.")
    if not math.isfinite(clip_duration) or clip_duration <= 0:
        raise RenderFailure("Длительность клипа должна быть больше нуля.")
    if banner_duration > clip_duration:
        raise RenderFailure("Длительность видео-баннера не может превышать длину клипа.")
    return (clip_duration - banner_duration) / 2


def stamp_start_time(video_duration: float, banner_duration: float) -> float:
    """Возвращает начало показа баннера, центрированного на середине ролика."""
    if not math.isfinite(banner_duration) or banner_duration <= 0:
        raise RenderFailure("Длительность баннера должна быть больше нуля.")
    if not math.isfinite(video_duration) or video_duration <= 0:
        raise RenderFailure("Длительность видео должна быть больше нуля.")
    if banner_duration > video_duration:
        raise RenderFailure("Длительность баннера не может превышать длину видео.")
    return (video_duration - banner_duration) / 2


def apply_banner_to_video(
    video: Path,
    banner: Path,
    output: Path,
    *,
    duration: float = 4.0,
    width_ratio: float = 0.75,
) -> Path:
    """Показывает баннер по центру кадра на середине готового видео."""
    video = Path(video).expanduser()
    banner = Path(banner).expanduser()
    output = Path(output).expanduser()
    if not video.is_file():
        raise RenderFailure(f"Видео не найдено или не является файлом: {video}")
    if not banner.is_file():
        raise RenderFailure(f"Баннер не найден или не является файлом: {banner}")
    if not 0 < width_ratio <= 1:
        raise RenderFailure("Ширина баннера должна быть долей от 0 до 1.")

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RenderFailure(
            "Не найден ffmpeg/ffprobe. Установите их и добавьте в PATH "
            "(инструкция в README.md)."
        )
    probe = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(video)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    try:
        video_duration = float((probe.stdout or "").strip())
    except ValueError:
        video_duration = 0.0
    if probe.returncode != 0 or video_duration <= 0:
        details = (probe.stderr or "").strip()
        raise RenderFailure(
            f"Не удалось определить длительность «{video.name}»"
            + (f": {details}" if details else ".")
        )
    start = stamp_start_time(video_duration, duration)
    end = start + duration

    if banner.suffix.lower() in (".png", ".webp", ".gif"):
        banner_input = ["-loop", "1", "-framerate", str(FPS)]
    else:
        banner_input = ["-stream_loop", "-1"]
    graph = (
        f"[1:v]trim=duration={duration:.6f},setpts=PTS-STARTPTS+{start:.6f}/TB,"
        f"scale=iw*{width_ratio:.6f}:-1:flags=lanczos,"
        "setsar=1,format=rgba[banner];"
        f"[0:v][banner]overlay=(W-w)/2:(H-h)/2:"
        f"repeatlast=0:enable='between(t,{start:.6f},{end:.6f})',format=yuv420p[vout]"
    )
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(video.resolve()),
        *banner_input,
        "-i",
        str(banner.resolve()),
        "-filter_complex",
        graph,
        "-map",
        "[vout]",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output.resolve()),
    ]
    work_dir = output.resolve().parent
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            command,
            cwd=str(work_dir),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise RenderFailure(f"Не удалось запустить ffmpeg: {exc}") from exc
    if result.returncode != 0:
        details = (result.stderr or result.stdout).strip()
        raise RenderFailure(
            f"ffmpeg не смог добавить баннер в «{output.name}»"
            + (f":\n{details}" if details else ".")
        )
    if not output.is_file() or output.stat().st_size == 0:
        raise RenderFailure(f"ffmpeg не создал итоговый файл «{output}».")
    return output


def _ass_time(seconds: float) -> str:
    centiseconds = max(0, int(round(seconds * 100)))
    hours, centiseconds = divmod(centiseconds, 360000)
    minutes, centiseconds = divmod(centiseconds, 6000)
    whole_seconds, centiseconds = divmod(centiseconds, 100)
    return f"{hours}:{minutes:02d}:{whole_seconds:02d}.{centiseconds:02d}"


def _ass_text(value: str) -> str:
    return value.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")


def _caption_groups(words: Sequence[Dict[str, object]]) -> List[List[Dict[str, object]]]:
    groups: List[List[Dict[str, object]]] = []
    current: List[Dict[str, object]] = []
    chars = 0
    for word in words:
        text = str(word["text"])
        gap = (
            float(word["start"]) - float(current[-1]["end"])
            if current
            else 0.0
        )
        if current and (
            gap > 0.65
            or len(current) >= 7
            or chars + len(text) > 34
            or re.search(r"[.!?…][\"»']?$", str(current[-1]["text"]))
        ):
            groups.append(current)
            current, chars = [], 0
        current.append(word)
        chars += len(text) + 1
    if current:
        groups.append(current)
    return groups


def create_ass(
    clip: Clip,
    title: str,
    destination: Path,
) -> Path:
    """Пишет ASS с двухцветной word-by-word karaoke-подсветкой."""
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {OUTPUT_WIDTH}",
        f"PlayResY: {OUTPUT_HEIGHT}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        # Шрифт, размер, цвета, обводка и тень меняются здесь.
        "Style: Default,Arial,62,&H00FFFFFF,&H0000D7FF,&H00101010,"
        "&H80000000,1,0,0,0,100,100,0,0,1,3,2,5,70,70,0,1",
        "Style: Title,Arial,78,&H00FFFFFF,&H0000D7FF,&H00101010,"
        "&H80000000,1,0,0,0,100,100,1,0,1,4,3,8,90,90,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
        "MarginV, Effect, Text",
    ]
    title_end = min(5.0, max(2.5, (clip.end - clip.start) * 0.18))
    lines.append(
        "Dialogue: 1,0:00:00.00,"
        f"{_ass_time(title_end)},Title,,0,0,0,,"
        f"{{\\an8\\pos(540,120)\\fad(900,200)}}{_ass_text(title)}"
    )

    for group in _caption_groups(clip.words):
        start = float(group[0]["start"])
        end = min(clip.end - clip.start, float(group[-1]["end"]) + 0.15)
        if end <= start:
            continue
        tokens = []
        for word in group:
            duration = max(
                1,
                int(round((float(word["end"]) - float(word["start"])) * 100)),
            )
            tokens.append(r"{\kf" + str(duration) + "}" + _ass_text(str(word["text"])))
        # Лимит размера группы сохраняет субтитры читаемыми в нижней трети.
        text = " ".join(tokens)
        lines.append(
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Default,,0,0,0,,"
            f"{{\\an5\\pos(540,1600)}}{text}"
        )

    destination.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    return destination


def _drawbox_gradient() -> str:
    """Приближённый градиент из полупрозрачных горизонтальных полос."""
    filters = []
    strip_height = 24
    for index in range(8):
        alpha = 0.40 * (1 - index / 8)
        filters.append(
            f"drawbox=x=0:y={index * strip_height}:w=iw:h={strip_height}:"
            f"color=black@{alpha:.3f}:t=fill"
        )
        bottom_y = OUTPUT_HEIGHT - (index + 1) * strip_height
        filters.append(
            f"drawbox=x=0:y={bottom_y}:w=iw:h={strip_height}:"
            f"color=black@{alpha:.3f}:t=fill"
        )
    return ",".join(filters)


def render_clip(
    source: Path,
    background: Path,
    clip: Clip,
    title: str,
    output: Path,
    work_dir: Path,
    *,
    banner_video: Optional[Path] = None,
    banner_duration: float = 6.0,
) -> None:
    """Собирает один клип. ffmpeg должен быть доступен через PATH."""
    banner_start = None
    if banner_video is not None:
        banner_video = Path(banner_video).expanduser()
        if not banner_video.is_file():
            raise RenderFailure(
                f"Видео-баннер не найден или не является файлом: {banner_video}"
            )
        banner_start = banner_start_time(
            clip.end - clip.start,
            banner_duration,
        )

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RenderFailure(
            "Не найден ffmpeg. Установите его и добавьте в PATH "
            "(инструкция в README.md)."
        )

    ass_path = work_dir / "captions.ass"
    create_ass(clip, title, ass_path)
    image_exts = {".jpg", ".jpeg", ".png", ".webp"}
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{clip.start:.3f}",
        "-i",
        str(source.resolve()),
    ]
    if background.suffix.lower() in image_exts:
        command.extend(["-loop", "1", "-framerate", str(FPS)])
    else:
        command.extend(["-stream_loop", "-1"])
    command.extend(["-i", str(background.resolve())])
    if banner_video is not None:
        command.extend(["-stream_loop", "-1", "-i", str(banner_video.resolve())])

    graph = (
        f"[0:v]scale={OUTPUT_WIDTH}:{TOP_HEIGHT}:"
        "force_original_aspect_ratio=increase,"
        f"crop={OUTPUT_WIDTH}:{TOP_HEIGHT},setsar=1,fps={FPS}[top];"
        f"[1:v]scale={OUTPUT_WIDTH}:{BOTTOM_HEIGHT}:"
        "force_original_aspect_ratio=increase,"
        f"crop={OUTPUT_WIDTH}:{BOTTOM_HEIGHT},setsar=1,fps={FPS}[bottom];"
        "[top][bottom]vstack=inputs=2[stack];"
        f"[stack]{_drawbox_gradient()},"
        "subtitles=captions.ass:charenc=UTF-8[v]"
    )
    video_label = "[v]"
    if banner_video is not None and banner_start is not None:
        banner_end = banner_start + banner_duration
        graph += (
            f";[2:v]trim=duration={banner_duration:.6f},"
            f"setpts=PTS-STARTPTS+{banner_start:.6f}/TB,"
            f"scale={OUTPUT_WIDTH * 3 // 4}:{OUTPUT_HEIGHT // 3}:"
            "force_original_aspect_ratio=decrease,setsar=1,format=rgba[banner];"
            f"[v][banner]overlay=(W-w)/2:(H-h)/2:"
            f"eof_action=pass:repeatlast=0:"
            f"enable='between(t,{banner_start:.6f},{banner_end:.6f})'[vout]"
        )
        video_label = "[vout]"
    command.extend(
        [
            "-filter_complex",
            graph,
            "-map",
            video_label,
            "-map",
            "0:a?",
            "-t",
            f"{clip.end - clip.start:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(output.resolve()),
        ]
    )
    try:
        result = subprocess.run(
            command,
            cwd=str(work_dir),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise RenderFailure(f"Не удалось запустить ffmpeg: {exc}") from exc
    if result.returncode != 0:
        details = (result.stderr or result.stdout).strip()
        raise RenderFailure(
            f"ffmpeg не смог собрать «{output.name}»"
            + (f":\n{details}" if details else ".")
        )
    if not output.is_file() or output.stat().st_size == 0:
        raise RenderFailure(f"ffmpeg не создал итоговый файл «{output}».")
