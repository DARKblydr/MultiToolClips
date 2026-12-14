"""Свечения для интерфейса: мягкие ореолы в палитре dionis-nx."""

from pathlib import Path

from PIL import Image, ImageFilter

OUT_DIR = Path(__file__).resolve().parent / "glow"
VIOLET = (123, 63, 228)
MAGENTA = (255, 77, 141)
CYAN = (40, 210, 232)


def _blob(size, colour, radius_ratio=0.42, opacity=150):
    """Мягкое круглое пятно на прозрачном фоне."""
    width, height = size
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    radius = int(min(width, height) * radius_ratio)
    centre = (width // 2, height // 2)
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    from PIL import ImageDraw

    ImageDraw.Draw(layer).ellipse(
        [
            centre[0] - radius,
            centre[1] - radius,
            centre[0] + radius,
            centre[1] + radius,
        ],
        fill=(*colour, opacity),
    )
    layer = layer.filter(ImageFilter.GaussianBlur(radius * 0.55))
    image.alpha_composite(layer)
    return image


def halo(width=560, height=150) -> Image.Image:
    """Вытянутый ореол за логотипом: фиолет + маджента."""
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    violet = _blob((int(width * 0.55), height), VIOLET, 0.44, 150)
    magenta = _blob((int(width * 0.5), int(height * 0.9)), MAGENTA, 0.42, 120)
    canvas.alpha_composite(violet, (0, 0))
    canvas.alpha_composite(magenta, (int(width * 0.30), int(height * 0.10)))
    return canvas


def corner(size=420) -> Image.Image:
    """Угловое свечение для фона окна: циан + фиолет."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(_blob((size, size), CYAN, 0.40, 70), (0, 0))
    canvas.alpha_composite(_blob((int(size * 0.8), int(size * 0.8)), VIOLET, 0.40, 90),
                           (int(size * 0.2), int(size * 0.2)))
    return canvas


def build(out_dir: Path = OUT_DIR) -> list:
    """Сохраняет все свечения и возвращает пути."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    path = out_dir / "halo.png"
    halo().save(path)
    made.append(path)
    path = out_dir / "glow-corner.png"
    corner().save(path)
    made.append(path)
    return made


if __name__ == "__main__":
    for file in build():
        image = Image.open(file)
        print(f"{file.name}: {image.size} {image.mode}")
