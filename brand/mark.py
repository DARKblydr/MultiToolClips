"""Логотип BRUT в стиле dionis-nx: шестиугольный шильдик с молнией."""

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT_DIR = Path(__file__).resolve().parent
SCALE = 4

VIOLET = (123, 63, 228)
MAGENTA = (255, 77, 141)
CYAN = (40, 210, 232)
SUN = (255, 200, 87)
ORANGE = (255, 127, 63)
INK = (18, 10, 34)
TEXT = (237, 229, 248)


def _hexagon(cx: float, cy: float, r: float, flat_top: bool = True):
    """Шесть точек шестиугольника."""
    points = []
    offset = 0 if flat_top else 30
    for index in range(6):
        angle = math.radians(60 * index + offset)
        points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return points


def _gradient(size: int, colours, start, end) -> Image.Image:
    """Линейный градиент между стартовой и конечной точкой."""
    image = Image.new("RGB", (size, size))
    pixels = image.load()
    sx, sy = start
    ex, ey = end
    dx, dy = ex - sx, ey - sy
    length_sq = dx * dx + dy * dy or 1
    for y in range(size):
        for x in range(size):
            t = ((x - sx) * dx + (y - sy) * dy) / length_sq
            t = min(1.0, max(0.0, t))
            position = t * (len(colours) - 1)
            index = min(int(position), len(colours) - 2)
            local = position - index
            first, second = colours[index], colours[index + 1]
            pixels[x, y] = tuple(
                int(round(a + (b - a) * local)) for a, b in zip(first, second)
            )
    return image


def shield(size: int) -> Image.Image:
    """Шильдик: градиентный шестиугольник с тёмной вставкой и молнией."""
    big = size * SCALE
    canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    centre = big / 2
    radius = big * 0.46

    body = Image.new("L", (big, big), 0)
    ImageDraw.Draw(body).polygon(_hexagon(centre, centre, radius), fill=255)
    gradient = _gradient(
        big,
        [VIOLET, MAGENTA, CYAN],
        (centre - radius, centre - radius),
        (centre + radius, centre + radius),
    ).convert("RGBA")
    canvas.paste(gradient, (0, 0), body)

    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.polygon(
        _hexagon(centre, centre, radius),
        outline=(*INK, 140),
        width=max(2, int(big * 0.012)),
    )
    draw.polygon(_hexagon(centre, centre, radius * 0.74), fill=(*INK, 217))

    u = radius * 0.30
    bolt = [
        (centre + u * 0.20, centre - u),
        (centre - u * 0.85, centre + u * 0.12),
        (centre - u * 0.05, centre + u * 0.12),
        (centre - u * 0.22, centre + u),
        (centre + u * 0.90, centre - u * 0.18),
        (centre + u * 0.06, centre - u * 0.18),
    ]
    bolt_mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(bolt_mask).polygon(bolt, fill=255)
    bolt_colour = _gradient(
        big, [SUN, ORANGE], (centre - radius, centre - radius), (centre + radius, centre)
    ).convert("RGBA")
    canvas.paste(bolt_colour, (0, 0), bolt_mask)

    draw.ellipse(
        [
            centre - radius * 0.44 - radius * 0.11,
            centre - radius * 0.46 - radius * 0.11,
            centre - radius * 0.44 + radius * 0.11,
            centre - radius * 0.46 + radius * 0.11,
        ],
        fill=(255, 255, 255, 90),
    )
    stripe = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(stripe).rounded_rectangle(
        [
            centre - radius * 0.9,
            centre - radius * 0.14,
            centre + radius * 0.9,
            centre + radius * 0.02,
        ],
        radius=radius * 0.08,
        fill=(255, 255, 255, 26),
    )
    canvas.alpha_composite(stripe.rotate(-22, resample=Image.BICUBIC, center=(centre, centre)))

    return canvas.resize((size, size), Image.LANCZOS)


def _font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("ariblk.ttf", "arialbd.ttf", "segoeuib.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def wordmark(height: int = 96, tagline: str = "ANIME EDITION") -> Image.Image:
    """Щит + надпись BRUT + подпись."""
    badge = shield(height)
    font_main = _font(int(height * 0.52))
    font_tag = _font(int(height * 0.17))

    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    main_w = probe.textlength("BRUT", font=font_main)
    tag_w = probe.textlength(tagline, font=font_tag)
    text_w = int(max(main_w, tag_w)) + int(height * 0.3)
    width = height + text_w

    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    image.alpha_composite(badge, (0, 0))
    draw = ImageDraw.Draw(image)
    x = height + int(height * 0.22)
    draw.text((x, int(height * 0.10)), "BRUT", font=font_main, fill=TEXT)
    draw.text(
        (x + 2, int(height * 0.66)), tagline, font=font_tag, fill=(198, 166, 255, 255)
    )
    return image


def build(out_dir: Path = OUT_DIR) -> list:
    """Сохраняет логотип, вариант для шапки и иконку."""
    out_dir = Path(out_dir)
    made = []

    full = wordmark(height=160)
    path = out_dir / "brut-logo-1024.png"
    full.save(path)
    made.append(path)

    header = wordmark(height=96)
    header = header.crop(header.getbbox())
    ratio = 250 / header.width
    header = header.resize(
        (250, max(1, int(header.height * ratio))), Image.LANCZOS
    )
    path = out_dir / "brut-logo-header.png"
    header.save(path)
    made.append(path)

    icon = shield(256)
    path = out_dir / "brut-icon.ico"
    icon.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    made.append(path)

    path = out_dir / "brut-icon-1024.png"
    shield(256).resize((1024, 1024), Image.LANCZOS).save(path)
    made.append(path)
    return made


if __name__ == "__main__":
    files = build()
    print(f"Готово: {OUT_DIR}")
    for file in files:
        image = Image.open(file)
        print(f"  {file.name}: {image.size} {image.mode}")
