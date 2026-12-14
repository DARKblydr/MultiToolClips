"""Выбор фрагментов по плотности речи и ручным таймкодам."""

import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from typing import Dict, List, Sequence


@dataclass
class Clip:
    start: float
    end: float
    words: List[Dict[str, object]]


def parse_time(value: str) -> float:
    """Принимает секунды, MM:SS или HH:MM:SS."""
    value = value.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return float(value)
    parts = value.split(":")
    if len(parts) not in (2, 3):
        raise ValueError(f"Неверный формат таймкода: {value!r}")
    try:
        numbers = [float(part) for part in parts]
    except ValueError as exc:
        raise ValueError(f"Неверный формат таймкода: {value!r}") from exc
    if any(part < 0 for part in numbers):
        raise ValueError(f"Таймкод не может быть отрицательным: {value!r}")
    if len(numbers) == 2:
        minutes, seconds = numbers
        if seconds >= 60:
            raise ValueError(f"Секунды должны быть меньше 60: {value!r}")
        return minutes * 60 + seconds
    hours, minutes, seconds = numbers
    if minutes >= 60 or seconds >= 60:
        raise ValueError(f"Минуты и секунды должны быть меньше 60: {value!r}")
    return hours * 3600 + minutes * 60 + seconds


def parse_manual_ranges(value: str) -> List[tuple]:
    """Разбирает список диапазонов, например 00:10-00:50,01:00-01:40."""
    ranges = []
    for item in value.split(","):
        match = re.fullmatch(r"\s*(.+?)\s*-\s*(.+?)\s*", item)
        if not match:
            raise ValueError(
                f"Неверный диапазон {item!r}; ожидается начало-конец."
            )
        start, end = parse_time(match.group(1)), parse_time(match.group(2))
        if end <= start:
            raise ValueError(f"Конец должен быть позже начала: {item!r}")
        if not 30 <= end - start <= 60:
            raise ValueError(
                f"Длительность ручного фрагмента должна быть 30–60 секунд: "
                f"{item!r}"
            )
        ranges.append((start, end))
    if not ranges:
        raise ValueError("Список ручных диапазонов пуст.")
    return ranges


def _clip_words(
    words: Sequence[Dict[str, object]], start: float, end: float
) -> List[Dict[str, object]]:
    """Возвращает только целые слова; границы фрагмента не режут их таймкоды."""
    result = []
    for word in words:
        word_start = float(word["start"])
        word_end = float(word["end"])
        if word_start < start or word_end > end:
            continue
        result.append(
            {
                "start": word_start - start,
                "end": word_end - start,
                "text": str(word["text"]),
            }
        )
    return result


def manual_clips(
    ranges: Sequence[tuple],
    duration: float,
    words: Sequence[Dict[str, object]],
) -> List[Clip]:
    clips = []
    for start, end in ranges:
        if start < 0 or end > duration:
            raise ValueError(
                f"Таймкод {start:.2f}–{end:.2f} выходит за длительность "
                f"видео ({duration:.2f} сек.)."
            )
        clips.append(Clip(start, end, _clip_words(words, start, end)))
    return clips


MIN_CLIP_LENGTH = 4.0
MAX_CLIP_LENGTH = 600.0


def resolve_clip_length(
    duration: float,
    count: int,
    clip_length: float | None = None,
) -> float:
    """Считает длину одного клипа: явную или как duration / count."""
    if count < 1:
        raise ValueError("Количество клипов должно быть положительным числом.")
    if clip_length is not None:
        return clip_length
    if duration <= 0:
        raise ValueError("Длительность видео должна быть больше нуля.")
    length = duration / count
    if length < MIN_CLIP_LENGTH:
        raise ValueError(
            f"Видео слишком короткое для {count} клипов: получается "
            f"{length:.1f} сек. на клип при минимуме {MIN_CLIP_LENGTH:.0f} сек. "
            f"Уменьшите количество до {int(duration // MIN_CLIP_LENGTH)}."
        )
    return length


def even_clips(
    duration: float,
    words: Sequence[Dict[str, object]],
    count: int,
) -> List[Clip]:
    """Делит видео ровно на count частей, сдвигая границы к границам слов.

    Используется, когда длительность клипа не задана вручную: пользователь
    указывает только число частей, а длина считается сама.
    """
    if count < 1:
        raise ValueError("Количество клипов должно быть положительным числом.")
    if duration <= 0:
        raise ValueError("Длительность видео должна быть больше нуля.")

    step = duration / count
    if step < MIN_CLIP_LENGTH:
        raise ValueError(
            f"Видео слишком короткое для {count} клипов: на часть приходится "
            f"{step:.1f} сек. при минимуме {MIN_CLIP_LENGTH:.0f} сек. "
            f"Уменьшите количество до {int(duration // MIN_CLIP_LENGTH)}."
        )

    # Точки, к которым можно привязать разрез: начала и концы слов.
    points: List[float] = []
    for word in words:
        try:
            points.append(float(word["start"]))
            points.append(float(word["end"]))
        except (KeyError, TypeError, ValueError):
            continue
    points.sort()
    tolerance = min(2.0, step * 0.15)

    cuts = [0.0]
    for index in range(1, count):
        target = index * step
        best = target
        if points:
            nearest = min(points, key=lambda point: abs(point - target))
            if abs(nearest - target) <= tolerance:
                best = nearest
        # Держим части не короче минимума и строго по возрастанию.
        best = max(best, cuts[-1] + MIN_CLIP_LENGTH)
        best = min(best, duration - (count - index) * MIN_CLIP_LENGTH)
        cuts.append(best)
    cuts.append(duration)

    clips: List[Clip] = []
    for start, end in zip(cuts, cuts[1:]):
        if end - start < MIN_CLIP_LENGTH - 1e-6:
            raise ValueError(
                f"Видео слишком короткое для {count} клипов по "
                f"{MIN_CLIP_LENGTH:.0f} секунд."
            )
        clips.append(Clip(start, end, _clip_words(words, start, end)))
    return clips


def automatic_clips(
    duration: float,
    words: Sequence[Dict[str, object]],
    count: int = 5,
    clip_length: float = 45,
) -> List[Clip]:
    """Выбирает плотные по речи клипы, привязывая края к границам слов."""
    if not MIN_CLIP_LENGTH <= clip_length <= MAX_CLIP_LENGTH:
        raise ValueError(
            f"Длина автоматического клипа должна быть от {MIN_CLIP_LENGTH:.0f} "
            f"до {MAX_CLIP_LENGTH:.0f} секунд."
        )
    if duration < clip_length:
        raise ValueError(
            f"Видео длится только {duration:.1f} сек.; клип должен быть "
            f"длиной не более {duration:.0f} секунд."
        )
    if count < 1:
        raise ValueError("Количество клипов должно быть положительным числом.")

    ordered_words = sorted(
        words,
        key=lambda word: (float(word["start"]), float(word["end"])),
    )
    if not ordered_words:
        raise ValueError(
            "Речь не распознана. Для видео без речи укажите таймкоды вручную "
            "через --manual."
        )

    count = min(count, max(1, int(duration // clip_length)))
    starts = [float(word["start"]) for word in ordered_words]
    word_ends = [float(word["end"]) for word in ordered_words]
    word_durations = [
        max(0.0, word_end - word_start)
        for word_start, word_end in zip(starts, word_ends)
    ]
    prefix_speech = [0.0]
    for word_duration in word_durations:
        prefix_speech.append(prefix_speech[-1] + word_duration)

    def boundary_strength(word_index: int, is_start: bool) -> float:
        if is_start:
            if word_index == 0:
                gap = max(0.0, starts[word_index])
                punctuation_text = ""
            else:
                gap = starts[word_index] - word_ends[word_index - 1]
                punctuation_text = str(ordered_words[word_index - 1]["text"])
        else:
            if word_index + 1 == len(ordered_words):
                gap = max(0.0, duration - word_ends[word_index])
            else:
                gap = starts[word_index + 1] - word_ends[word_index]
            punctuation_text = str(ordered_words[word_index]["text"])

        # Большие паузы и знаки конца фразы повышают привлекательность края.
        pause_score = min(max(gap, 0.0) / 1.5, 1.0) * 2.5
        if re.search(r"[.!?…][\"»')\]]?$", punctuation_text):
            punctuation_score = 2.0
        elif re.search(r"[,;:][\"»')\]]?$", punctuation_text):
            punctuation_score = 0.8
        else:
            punctuation_score = 0.0
        return pause_score + punctuation_score

    start_strengths = [
        boundary_strength(index, is_start=True)
        for index in range(len(ordered_words))
    ]
    end_strengths = [
        boundary_strength(index, is_start=False)
        for index in range(len(ordered_words))
    ]
    end_boundaries = sorted(
        (word_end, index, end_strengths[index])
        for index, word_end in enumerate(word_ends)
    )
    sorted_end_times = [item[0] for item in end_boundaries]
    start_indices = []
    last_start_time = starts[0]
    for index, strength in enumerate(start_strengths):
        if index == 0 or strength >= 0.8 or starts[index] - last_start_time >= 10:
            start_indices.append(index)
            last_start_time = starts[index]

    candidates = []
    for start_index in start_indices:
        start = starts[start_index]
        earliest_end = start + clip_length * 0.85
        latest_end = min(start + clip_length * 1.15, duration)
        first = bisect_left(sorted_end_times, earliest_end)
        after_last = bisect_right(sorted_end_times, latest_end)
        eligible = [
            item
            for item in end_boundaries[first:after_last]
            if item[1] >= start_index
        ]
        if not eligible:
            continue

        # Берём близкие к целевой длительности края и сильные паузы/фразы,
        # чтобы не строить квадратичное число интервалов для длинных видео.
        nearest = sorted(
            eligible,
            key=lambda item: (
                abs((item[0] - start) - clip_length),
                -item[2],
            ),
        )[:3]
        strongest = sorted(
            eligible,
            key=lambda item: (
                -item[2],
                abs((item[0] - start) - clip_length),
            ),
        )[:5]
        selected_ends = {
            (end_time, end_index)
            for end_time, end_index, _strength in nearest + strongest
        }

        for end_time, end_index in sorted(selected_ends):
            clip_duration = end_time - start
            speech_seconds = prefix_speech[end_index + 1] - prefix_speech[start_index]
            word_count = end_index - start_index + 1
            if speech_seconds < 3 or word_count <= 0:
                continue
            density = speech_seconds / clip_duration
            edge_bonus = 1.5 * (
                start_strengths[start_index] + end_strengths[end_index]
            )
            length_penalty = abs(clip_duration - clip_length) * 0.5
            score = (
                density * clip_length
                + density * 10
                + min(word_count, 100) * 0.025
                + edge_bonus
                - length_penalty
            )
            candidates.append((score, start, end_time))

    if not candidates:
        raise ValueError(
            "Не удалось найти фрагменты с достаточной речью. Укажите "
            "таймкоды вручную через --manual."
        )
    candidates.sort(key=lambda item: item[2])
    ends = [candidate[2] for candidate in candidates]
    # Weighted interval scheduling: сначала выбираем максимум непересекающихся
    # окон (до --count), затем среди них — наибольшую суммарную плотность речи.
    table = [[None for _ in range(count + 1)] for _ in range(len(candidates) + 1)]
    table[0][0] = (0.0, [])
    for index, candidate in enumerate(candidates, start=1):
        score, start, _end = candidate
        compatible_count = bisect_right(ends, start, 0, index - 1)
        for clip_count in range(count + 1):
            best = table[index - 1][clip_count]
            if clip_count and table[compatible_count][clip_count - 1] is not None:
                previous_score, previous_items = table[compatible_count][clip_count - 1]
                option = (previous_score + score, previous_items + [candidate])
                if best is None or option[0] > best[0]:
                    best = option
            table[index][clip_count] = best

    selected = next(
        table[len(candidates)][clip_count]
        for clip_count in range(count, 0, -1)
        if table[len(candidates)][clip_count] is not None
    )[1]
    if not selected:
        raise ValueError("Не удалось выбрать подходящие фрагменты.")
    selected.sort(key=lambda item: item[1])
    return [
        Clip(start, end, _clip_words(ordered_words, start, end))
        for _score, start, end in selected
    ]
