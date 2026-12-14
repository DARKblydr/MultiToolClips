"""Чёткие иконки интерфейса BRUT: рисуются в 4x и уменьшаются с Lanczos."""

from pathlib import Path

from PIL import Image, ImageDraw

OUT_DIR = Path(__file__).resolve().parent / "icons"
SCALE = 4
SIZE = 32          # итоговый размер иконки в пикселях
TEXT = (237, 229, 248, 255)     # основной светлый цвет (dionis-nx onBackground)
MUTED = (207, 194, 224, 255)    # приглушённый (onSurfaceVariant)
ACCENT = (198, 166, 255, 255)   # фиолетовый акцент (primary)
PALETTE = {"text": TEXT, "muted": MUTED, "accent": ACCENT}


def _canvas():
    size = SIZE * SCALE
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    return image, ImageDraw.Draw(image), size


def _finish(image, path: Path) -> Path:
    small = image.resize((SIZE, SIZE), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    small.save(path)
    return path


def icon_cut(colour) -> Image.Image:
    """Нарезка: кадр плёнки с линией разреза."""
    image, d, s = _canvas()
    u = s / 32
    d.rounded_rectangle([4 * u, 6 * u, 19 * u, 26 * u], radius=3 * u,
                        outline=colour, width=max(1, int(2 * u)))
    for y in (9, 13, 17, 21):
        d.rectangle([6 * u, y * u, 8 * u, (y + 2) * u], fill=colour)
        d.rectangle([15 * u, y * u, 17 * u, (y + 2) * u], fill=colour)
    d.line([(24 * u, 4 * u), (24 * u, 28 * u)], fill=colour, width=max(1, int(2 * u)))
    d.line([(23 * u, 9 * u), (12 * u, 16 * u)], fill=colour, width=max(1, int(2 * u)))
    d.line([(23 * u, 23 * u), (12 * u, 16 * u)], fill=colour, width=max(1, int(2 * u)))
    return image


def icon_banner(colour) -> Image.Image:
    """Баннер: прямоугольник с лентой и звездой."""
    image, d, s = _canvas()
    u = s / 32
    d.rounded_rectangle([3 * u, 6 * u, 29 * u, 22 * u], radius=3 * u,
                        outline=colour, width=max(1, int(2 * u)))
    d.polygon(
        [(16 * u, 10 * u), (17.6 * u, 13.4 * u), (21 * u, 13.9 * u),
         (18.6 * u, 16.2 * u), (19.2 * u, 19.6 * u), (16 * u, 17.9 * u),
         (12.8 * u, 19.6 * u), (13.4 * u, 16.2 * u), (11 * u, 13.9 * u),
         (14.4 * u, 13.4 * u)],
        fill=colour,
    )
    d.line([(9 * u, 26 * u), (23 * u, 26 * u)], fill=colour, width=max(1, int(2 * u)))
    return image


def icon_kit(colour) -> Image.Image:
    """UI-кит: сетка из четырёх плиток."""
    image, d, s = _canvas()
    u = s / 32
    for x, y in ((4, 4), (18, 4), (4, 18), (18, 18)):
        d.rounded_rectangle(
            [x * u, y * u, (x + 10) * u, (y + 10) * u],
            radius=2.5 * u,
            outline=colour,
            width=max(1, int(2 * u)),
        )
    d.ellipse([7 * u, 7 * u, 11 * u, 11 * u], fill=colour)
    return image


def icon_folder(colour) -> Image.Image:
    """Папка."""
    image, d, s = _canvas()
    u = s / 32
    d.polygon(
        [(3 * u, 9 * u), (13 * u, 9 * u), (15.5 * u, 12 * u), (29 * u, 12 * u),
         (29 * u, 25 * u), (3 * u, 25 * u)],
        outline=colour,
        width=max(1, int(2 * u)),
    )
    d.line([(3 * u, 15 * u), (29 * u, 15 * u)], fill=colour, width=max(1, int(2 * u)))
    return image


def icon_copy(colour) -> Image.Image:
    """Копирование: два листа."""
    image, d, s = _canvas()
    u = s / 32
    d.rounded_rectangle([4 * u, 3 * u, 20 * u, 21 * u], radius=2.5 * u,
                        outline=colour, width=max(1, int(2 * u)))
    d.rounded_rectangle([11 * u, 10 * u, 27 * u, 28 * u], radius=2.5 * u,
                        outline=colour, width=max(1, int(2 * u)))
    d.line([(15 * u, 16 * u), (23 * u, 16 * u)], fill=colour, width=max(1, int(2 * u)))
    d.line([(15 * u, 21 * u), (23 * u, 21 * u)], fill=colour, width=max(1, int(2 * u)))
    return image


def icon_play(colour) -> Image.Image:
    """Запуск: треугольник."""
    image, d, s = _canvas()
    u = s / 32
    d.polygon([(11 * u, 6 * u), (26 * u, 16 * u), (11 * u, 26 * u)], fill=colour)
    return image


def icon_key(colour) -> Image.Image:
    """Ключ активации."""
    image, d, s = _canvas()
    u = s / 32
    d.ellipse([5 * u, 11 * u, 15 * u, 21 * u], outline=colour,
              width=max(1, int(2 * u)))
    d.line([(15 * u, 16 * u), (27 * u, 16 * u)], fill=colour, width=max(1, int(2 * u)))
    d.line([(23 * u, 16 * u), (23 * u, 21 * u)], fill=colour, width=max(1, int(2 * u)))
    d.line([(27 * u, 16 * u), (27 * u, 20 * u)], fill=colour, width=max(1, int(2 * u)))
    return image


ICONS = {
    "cut": icon_cut,
    "banner": icon_banner,
    "kit": icon_kit,
    "folder": icon_folder,
    "copy": icon_copy,
    "play": icon_play,
    "key": icon_key,
}


def build(out_dir: Path = OUT_DIR) -> dict:
    """Рисует все иконки в трёх цветах и возвращает пути."""
    made = {}
    for name, factory in ICONS.items():
        for tone, colour in PALETTE.items():
            path = Path(out_dir) / f"{name}-{tone}.png"
            made[f"{name}-{tone}"] = _finish(factory(colour), path)
    return made


if __name__ == "__main__":
    files = build()
    print(f"Готово: {OUT_DIR} ({len(files)} файлов)")
    for key in sorted(files):
        image = Image.open(files[key])
        print(f"  {key}: {image.size} {image.mode}")
