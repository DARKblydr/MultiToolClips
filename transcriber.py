"""Распознавание речи и получение таймкодов отдельных слов."""

from pathlib import Path
from typing import Dict, List


class TranscriptionFailure(RuntimeError):
    """Ошибка инициализации модели или распознавания речи."""


WordWithText = Dict[str, object]


def _collect_words(segments) -> List[WordWithText]:
    """Превращает сегменты faster-whisper в список слов с таймкодами."""
    words: List[WordWithText] = []
    for segment in segments:
        segment_words = getattr(segment, "words", None) or []
        if segment_words:
            for word in segment_words:
                text = str(getattr(word, "word", "")).strip()
                start = float(getattr(word, "start", segment.start))
                end = float(getattr(word, "end", segment.end))
                if text and end > start:
                    words.append({"start": start, "end": end, "text": text})
            continue

        # Редкий fallback: если модель вернула только текст сегмента,
        # распределяем слова по его длительности для субтитров.
        text_parts = str(getattr(segment, "text", "")).split()
        duration = max(0.0, float(segment.end) - float(segment.start))
        if text_parts and duration > 0:
            step = duration / len(text_parts)
            for index, text in enumerate(text_parts):
                words.append(
                    {
                        "start": float(segment.start) + index * step,
                        "end": float(segment.start) + (index + 1) * step,
                        "text": text,
                    }
                )
    return words


def transcribe(
    video_path: Path,
    model_name: str = "small",
    device: str = "auto",
    compute_type: str = "auto",
) -> List[WordWithText]:
    """Распознаёт слова. faster-whisper скачает модель при первом запуске.

    Если выбранное устройство недоступно (нет CUDA/cuBLAS), автоматически
    повторяем на CPU: так программа работает и без видеокарты.
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise TranscriptionFailure(
            "Не найден faster-whisper. Установите зависимости командой "
            "python -m pip install -r requirements.txt."
        ) from exc

    # Без CUDA первая попытка только тратит время на загрузку модели и падение.
    if device != "cpu":
        try:
            import ctranslate2

            has_cuda = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            has_cuda = False
        if not has_cuda:
            device, compute_type = "cpu", "int8"
    attempts = [(device, compute_type)]
    if device != "cpu":
        attempts.append(("cpu", "int8"))

    last_error = None
    for attempt_device, attempt_compute in attempts:
        try:
            model = WhisperModel(
                model_name,
                device=attempt_device,
                compute_type=attempt_compute,
            )
            segments, _info = model.transcribe(
                str(video_path),
                word_timestamps=True,
                vad_filter=True,
                beam_size=1,
                condition_on_previous_text=False,
            )
            return _collect_words(segments)
        except Exception as exc:  # noqa: BLE001 - нужен точный текст ошибки
            last_error = exc
            continue

    raise TranscriptionFailure(
        f"Не удалось распознать речь или загрузить модель «{model_name}». "
        "Проверьте интернет при первом запуске и доступную RAM/VRAM. "
        f"Подробности: {last_error}"
    ) from last_error
