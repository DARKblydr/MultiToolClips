"""Поиск фоновых файлов и создание анимированного fallback-фона."""

import math
import random
from pathlib import Path
from typing import List

import numpy as np
from PIL import Image


BACKGROUND_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".mkv",
    ".webm",
    ".avi",
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".gif",
}


def _make_animated_background(destination: Path, seed: int) -> Path:
    """Создаёт короткий зацикливаемый градиентный GIF."""
    rng = random.Random(seed)
    width, height, frame_count = 640, 368, 16
    color_a = np.array(
        [rng.randint(12, 45), rng.randint(25, 80), rng.randint(65, 135)],
        dtype=np.float32,
    )
    color_b = np.array(
        [rng.randint(45, 115), rng.randint(12, 50), rng.randint(55, 120)],
        dtype=np.float32,
    )
    x = np.linspace(0, 1, width, dtype=np.float32)[None, :, None]
    y = np.linspace(0, 1, height, dtype=np.float32)[:, None, None]
    images = []
    for frame_index in range(frame_count):
        phase = frame_index * 2 * math.pi / frame_count
        wave = (np.sin(x * 5 + y * 3 + phase) + 1) / 2
        vertical = np.clip(y * 0.65 + wave * 0.35, 0, 1)
        pixels = color_a * (1 - vertical) + color_b * vertical
        pixels = np.broadcast_to(pixels, (height, width, 3)).astype(np.uint8)
        images.append(Image.fromarray(pixels, mode="RGB"))

    destination.parent.mkdir(parents=True, exist_ok=True)
    images[0].save(
        destination,
        save_all=True,
        append_images=images[1:],
        duration=100,
        loop=0,
        optimize=True,
    )
    return destination


def choose_backgrounds(folder: Path, count: int, temp_dir: Path) -> List[Path]:
    """Выбирает файлы без повторов; нехватку пополняет уникальными GIF-фонами."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        available = sorted(
            path
            for path in folder.iterdir()
            if path.is_file() and path.suffix.lower() in BACKGROUND_EXTENSIONS
        )
    except OSError as exc:
        raise OSError(f"Не удалось прочитать папку фонов «{folder}»: {exc}") from exc

    chosen = random.SystemRandom().sample(available, min(count, len(available)))
    backgrounds = list(chosen)
    while len(backgrounds) < count:
        index = len(backgrounds) + 1
        path = temp_dir / f"generated_background_{index:02d}.gif"
        backgrounds.append(_make_animated_background(path, seed=random.randrange(1 << 30)))
    return backgrounds
