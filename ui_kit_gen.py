"""Генератор UI-элементов в фэнтези-аниме стиле (эльфийская ковка), PNG с альфой.

Палитра строго из трёх цветов: тёмно-синий, золото, лаванда (+ глубокая тень базы).
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

NAVY = (14, 20, 48)      # #0E1430 — основа
DEEP = (9, 13, 32)       # #090D20 — канавки, тень
GOLD = (212, 175, 55)    # #D4AF37 — конструктив и силуэт
LAV = (199, 182, 238)    # #C7B6EE — декор и магия

PALETTE = (NAVY, DEEP, GOLD, LAV)
OUT = Path(__file__).resolve().parent / "ui-kit"
PAD = 30            # запас канвы под декор и мягкий свет
SCALE = 2            # рисуем крупнее и уменьшаем — ровные края
BAND = 8            # ширина золотой рамы кнопки
R_BTN, R_PANEL = 10, 14


def _layer(size):
    return Image.new("RGBA", size, (0, 0, 0, 0))


# ----------------------------------------------------------------- мотивы

def _diamond(d, cx, cy, w, h, outline=GOLD, width=1, fill=None, gem=None):
    """Ромб-камень: контур с фаской, внутрь — самоцвет."""
    pts = [(cx, cy - h / 2), (cx + w / 2, cy), (cx, cy + h / 2), (cx - w / 2, cy)]
    if fill:
        d.polygon(pts, fill=fill)
    if outline:
        d.line(pts + [pts[0]], fill=outline, width=width, joint="curve")
    if gem:
        gx, gy, gs = cx, cy, gem
        d.ellipse([gx - gs / 2, gy - gs / 2, gx + gs / 2, gy + gs / 2], fill=LAV)
        d.line([(gx, gy - gs / 2), (gx, gy + gs / 2)], fill=GOLD, width=1)


def _crystal(d, cx, cy, size, fill=LAV, outline=GOLD):
    """Огранённый кристалл: ромбовидное тело с двумя гранями."""
    h = size * 1.6
    top = (cx, cy - h / 2)
    right = (cx + size / 2, cy - h / 8)
    bottom = (cx, cy + h / 2)
    left = (cx - size / 2, cy - h / 8)
    belt_r = (cx + size / 2, cy + h / 8)
    belt_l = (cx - size / 2, cy + h / 8)
    d.polygon([top, right, belt_r, bottom, belt_l, left], fill=fill)
    d.line([top, right, belt_r, bottom, belt_l, left, top], fill=outline, width=1)
    d.line([top, (cx, cy + h / 4), bottom], fill=outline, width=1)


def _curl(d, cx, cy, r, flip=1, colour=LAV, width=1):
    """S-образный завиток-волюта из двух дуг."""
    d.arc([cx - r, cy - r, cx + r, cy + r], 0, 180, fill=colour, width=width)
    d.arc([cx - r, cy - r * 0.15, cx + r, cy + r * 1.85],
          180, 360, fill=colour, width=width)
    tip_x = cx + flip * r
    d.line([(tip_x, cy), (tip_x + flip * 3, cy - 2)], fill=colour, width=width)


def _beads(d, x0, x1, y, step=7, colour=LAV):
    """Плетёные бусины по канавке рамы."""
    x = x0
    while x < x1:
        d.line([(x, y), (x + 1, y)], fill=colour, width=1)
        x += step


def _runes(d, x0, x1, y, step=13, colour=GOLD):
    """Рунные насечки: пара диагональных штрихов разной высоты."""
    patterns = ((-2, 2), (-1, 1), (2, 2))
    i = 0
    x = x0
    while x < x1:
        a, b = patterns[i % len(patterns)]
        d.line([(x, y - 2), (x + b, y + 2)], fill=colour, width=1)
        d.line([(x + 3, y - 1), (x + 3 - a, y + 2)], fill=LAV, width=1)
        x += step
        i += 1


def _rosette(size=22):
    """Цветочная розетка-самоцвет для середины стороны (левый верх)."""
    tile = _layer((size * 2, size * 2))
    d = ImageDraw.Draw(tile)
    cx = cy = size
    for k in range(4):
        ang = k * math.pi / 2 + math.pi / 4
        dx, dy = math.cos(ang) * size * 0.62, math.sin(ang) * size * 0.62
        d.ellipse([cx + dx - 2.6, cy + dy - 2.6, cx + dx + 2.6, cy + dy + 2.6],
                  outline=LAV, width=1)
    d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], outline=GOLD, width=1)
    d.line([(cx - 5, cy), (cx + 5, cy)], fill=GOLD, width=1)
    d.line([(cx, cy - 5), (cx, cy + 5)], fill=GOLD, width=1)
    _diamond(d, cx, cy, 5, 7, fill=DEEP, gem=2)
    return tile


def _crystal_tile(size=28, band=BAND):
    """Альтернативный угол: крупный кристалл в самоцветной оправе (левый верх)."""
    tile = _layer((size, size))
    d = ImageDraw.Draw(tile)
    d.arc([size * 0.1, size * 0.1, size * 1.5, size * 1.5],
          180, 270, fill=GOLD, width=2)
    _curl(d, size * 0.66, band - 1, 4, flip=1, colour=LAV)
    _curl(d, band - 1, size * 0.66, 4, flip=1, colour=LAV)
    cx = cy = band + 5
    _diamond(d, cx, cy, size * 0.62, size * 0.78, outline=GOLD, fill=DEEP)
    _crystal(d, cx, cy, size * 0.30, fill=LAV, outline=GOLD)
    return tile


def _corner_tile(size=26, band=BAND, ring=False):
    """Угловой мотив: арка эльфийской ковки, завитки и самоцвет (левый верх)."""
    tile = _layer((size, size))
    d = ImageDraw.Draw(tile)
    # арка, соединяющая внешние канты
    d.arc([size * 0.15, size * 0.15, size * 1.6, size * 1.6],
          180, 270, fill=GOLD, width=2)
    d.arc([size * 0.34, size * 0.34, size * 1.42, size * 1.42],
          180, 270, fill=LAV, width=1)
    # диагональный шпиль к углу
    d.line([(band + 1, band + 7), (band + 7, band + 1)], fill=GOLD, width=2)
    # завитки по сторонам
    _curl(d, size * 0.62, band - 1, 4, flip=1, colour=LAV)
    _curl(d, band - 1, size * 0.62, 4, flip=1, colour=LAV)
    # самоцвет в арке
    _diamond(d, size * 0.34 + 1, size * 0.34 + 1, 7, 9, fill=NAVY, gem=3)
    if ring:
        d.arc([2, 2, size * 1.35, size * 1.35], 180, 270, fill=LAV, width=1)
    return tile


def _side_gem(size=11):
    """Ромб с самоцветом для середины стороны."""
    tile = _layer((size * 2, size * 2))
    d = ImageDraw.Draw(tile)
    _diamond(d, size, size, size, size * 1.25, fill=DEEP, gem=size * 0.4)
    return tile


def _rune_tile(size=28, band=BAND):
    """Угол в рунном стиле: насечки и шип вместо арки или кристалла."""
    tile = _layer((size, size))
    d = ImageDraw.Draw(tile)
    d.line([(band, band + 9), (band + 9, band)], fill=GOLD, width=2)
    d.line([(band + 2, band + 2), (band + 12, band + 12)], fill=LAV, width=1)
    _runes(d, band + 2, size - 3, band - 1, step=6)
    _runes(d, band + 2, size - 3, band + 4, step=6)
    _diamond(d, band + 3, band + 3, 6, 8, fill=DEEP, gem=2)
    return tile


def _tile(style="arch", size=26, band=BAND):
    """Угловой мотив под выбранный стиль."""
    if style == "crystal":
        return _crystal_tile(size=size, band=band)
    if style == "rune":
        return _rune_tile(size=size, band=band)
    return _corner_tile(size=size, band=band)


# ----------------------------------------------------------------- кнопка

def _button_core(w, h, state, band=BAND, radius=R_BTN, style="arch"):
    img = _layer((w, h))
    d = ImageDraw.Draw(img)
    lift = 1 if state == "pressed" else 0

    if state == "disabled":
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=DEEP)
        d.rounded_rectangle([band, band, w - 1 - band, h - 1 - band],
                            radius=max(2, radius - band), fill=NAVY)
        d.rounded_rectangle([1, 1, w - 2, h - 2], radius=radius - 1,
                            outline=GOLD, width=1)
        d.rounded_rectangle([band, band, w - 1 - band, h - 1 - band],
                            radius=max(2, radius - band), outline=GOLD, width=1)
        return img

    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=DEEP)
    d.rounded_rectangle(
        [band, band, w - 1 - band, h - 1 - band],
        radius=max(2, radius - band),
        fill=NAVY,
    )
    # внешний кант
    d.rounded_rectangle([1, 1, w - 2, h - 2], radius=radius - 1,
                        outline=GOLD, width=2)
    # внутренний кант (граница контента)
    d.rounded_rectangle(
        [band, band, w - 1 - band, h - 1 - band],
        radius=max(2, radius - band),
        outline=GOLD,
        width=1,
    )
    if state == "hover":
        d.rounded_rectangle([3, 3, w - 4, h - 4], radius=radius - 3,
                            outline=LAV, width=1)

    mid = band // 2
    _beads(d, radius + 6, w - radius - 6, mid + lift, step=7)
    _beads(d, radius + 6, w - radius - 6, h - 1 - mid, step=7)
    # рунные насечки по канту — между ромбами
    _runes(d, w // 2 - 118, w // 2 - 26, mid + lift)
    _runes(d, w // 2 + 26, w // 2 + 118, mid + lift)
    _runes(d, w // 2 - 118, w // 2 - 26, h - 1 - mid)
    _runes(d, w // 2 + 26, w // 2 + 118, h - 1 - mid)

    # ромбы-самоцветы на длинных сторонах
    for cx in (w // 2, w // 2 - 92, w // 2 + 92):
        _diamond(d, cx, mid + lift, 13, 7, fill=DEEP, gem=4)
        _diamond(d, cx, h - 1 - mid, 13, 7, fill=DEEP, gem=4)
    # на торцах — кристалл
    _crystal(d, mid + lift, h // 2, 9)
    _crystal(d, w - 1 - mid, h // 2, 9)

    tile = _tile(style, band=band)
    img.alpha_composite(tile, (0, 0))
    img.alpha_composite(tile.transpose(Image.Transpose.ROTATE_90), (w - tile.width, 0))
    img.alpha_composite(
        tile.transpose(Image.Transpose.ROTATE_180), (w - tile.width, h - tile.height)
    )
    img.alpha_composite(tile.transpose(Image.Transpose.ROTATE_270), (0, h - tile.height))
    return img


def _inner_glow(img, radius, opacity, colour=LAV):
    """Мягкий свет внутри силуэта (наружу не выходит — альфа остаётся честной)."""
    shape = img.getchannel("A")
    inner = shape.filter(ImageFilter.MinFilter(3))
    glow_alpha = inner.filter(ImageFilter.GaussianBlur(radius))
    glow_alpha = glow_alpha.point(lambda v: int(v * opacity))
    glow_alpha = Image.composite(glow_alpha, Image.new("L", img.size, 0), shape)
    glow = Image.new("RGBA", img.size, (*colour, 255))
    glow.putalpha(glow_alpha)
    out = img.copy()
    out.alpha_composite(glow)
    return out


def button(w=320, h=76, state="normal"):
    size = (w + PAD * 2, h + PAD * 2)
    core = _button_core(w * SCALE, h * SCALE, state)
    canvas = _layer((size[0] * SCALE, size[1] * SCALE))
    canvas.alpha_composite(core, (PAD * SCALE, PAD * SCALE))
    if state != "disabled":
        params = {"normal": (7, 0.22), "hover": (11, 0.42),
                  "pressed": (4, 0.14)}[state]
        canvas = _inner_glow(canvas, params[0] * SCALE, params[1])
    return canvas.resize(size, Image.LANCZOS)


# ------------------------------------------------------------ панель, рамка

def _panel_core(w=520, h=340, radius=R_PANEL, band=10, style="arch"):
    img = _layer((w, h))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=DEEP)
    d.rounded_rectangle([band, band, w - 1 - band, h - 1 - band],
                        radius=max(4, radius - band), fill=NAVY)
    d.rounded_rectangle([1, 1, w - 2, h - 2], radius=radius - 1, outline=GOLD, width=2)
    d.rounded_rectangle([band, band, w - 1 - band, h - 1 - band],
                        radius=max(4, radius - band), outline=GOLD, width=1)

    mid = band // 2
    _beads(d, radius + 8, w - radius - 8, mid, step=8)
    _beads(d, radius + 8, w - radius - 8, h - 1 - mid, step=8)
    for y in range(radius + 8, h - radius - 8, 8):
        d.line([(mid, y), (mid + 1, y)], fill=LAV, width=1)
        d.line([(w - 1 - mid, y), (w - 1 - mid + 1, y)], fill=LAV, width=1)
    # рунные насечки — между самоцветами
    _runes(d, w // 4 + 22, w * 3 // 4 - 22, mid, step=14)
    _runes(d, w // 4 + 22, w * 3 // 4 - 22, h - 1 - mid, step=14)
    for y in range(h // 4 + 22, h * 3 // 4 - 22, 14):
        d.line([(mid - 2, y), (mid + 2, y + 2)], fill=GOLD, width=1)
        d.line([(w - 1 - mid - 2, y), (w - 1 - mid + 2, y + 2)], fill=GOLD, width=1)

    for cx in (w // 4, w // 2, w * 3 // 4):
        _diamond(d, cx, mid, 15, 8, fill=DEEP, gem=5)
        _diamond(d, cx, h - 1 - mid, 15, 8, fill=DEEP, gem=5)
    # розетки на серединах торцов
    for flip in (0, 180):
        r = _rosette()
        if flip:
            r = r.transpose(Image.Transpose.ROTATE_180)
        img.alpha_composite(r, (mid - r.width // 2, h // 2 - r.height // 2))
        img.alpha_composite(
            r.transpose(Image.Transpose.ROTATE_180) if not flip else r,
            (w - 1 - mid - r.width // 2, h // 2 - r.height // 2),
        )

    # картуш с кристаллом на верхней кромке
    cw, chh = 96, 26
    x0 = w // 2 - cw // 2
    d.polygon(
        [(x0, 0), (x0 + 12, chh), (x0 + cw - 12, chh), (x0 + cw, 0)],
        fill=DEEP,
    )
    d.line([(x0, 0), (x0 + 12, chh), (x0 + cw - 12, chh), (x0 + cw, 0)],
           fill=GOLD, width=1)
    _crystal(d, w // 2, chh // 2 + 2, 9)

    # волосяная линия — граница контента (дальше тихая зона)
    d.rounded_rectangle([band + 10, band + 10, w - 11 - band, h - 11 - band],
                        radius=max(4, radius - band - 8), outline=DEEP, width=1)

    tile = _tile(style, size=32, band=band)
    img.alpha_composite(tile, (0, 0))
    img.alpha_composite(tile.transpose(Image.Transpose.ROTATE_90), (w - tile.width, 0))
    img.alpha_composite(tile.transpose(Image.Transpose.ROTATE_180),
                        (w - tile.width, h - tile.height))
    img.alpha_composite(tile.transpose(Image.Transpose.ROTATE_270),
                        (0, h - tile.height))
    return img


def panel(w=520, h=340, style="arch"):
    core = _panel_core(w * SCALE, h * SCALE, style=style)
    size = (w + PAD * 2, h + PAD * 2)
    canvas = _layer((size[0] * SCALE, size[1] * SCALE))
    canvas.alpha_composite(core, (PAD * SCALE, PAD * SCALE))
    canvas = _inner_glow(canvas, 13 * SCALE, 0.26)
    return canvas.resize(size, Image.LANCZOS)


def _frame_core(w=520, h=340, radius=R_PANEL, band=8, style="arch"):
    img = _layer((w, h))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, outline=GOLD, width=2)
    d.rounded_rectangle([band, band, w - 1 - band, h - 1 - band],
                        radius=max(4, radius - band), outline=GOLD, width=1)
    mid = band // 2
    _beads(d, radius + 8, w - radius - 8, mid, step=8)
    _beads(d, radius + 8, w - radius - 8, h - 1 - mid, step=8)
    for y in range(radius + 8, h - radius - 8, 8):
        d.line([(mid, y), (mid + 1, y)], fill=LAV, width=1)
        d.line([(w - 1 - mid, y), (w - 1 - mid + 1, y)], fill=LAV, width=1)
    _runes(d, w // 4 + 22, w * 3 // 4 - 22, mid, step=14)
    _runes(d, w // 4 + 22, w * 3 // 4 - 22, h - 1 - mid, step=14)
    for y in range(h // 4 + 22, h * 3 // 4 - 22, 14):
        d.line([(mid - 2, y), (mid + 2, y + 2)], fill=GOLD, width=1)
        d.line([(w - 1 - mid - 2, y), (w - 1 - mid + 2, y + 2)], fill=GOLD, width=1)
    # самоцветы по сторонам
    for cx in (w // 4, w // 2, w * 3 // 4):
        _diamond(d, cx, mid, 15, 8, fill=NAVY, gem=5)
        _diamond(d, cx, h - 1 - mid, 15, 8, fill=NAVY, gem=5)
    # розетки на серединах торцов
    for gx in (mid, w - 1 - mid):
        r = _rosette()
        img.alpha_composite(r, (gx - r.width // 2, h // 2 - r.height // 2))
    tile = _tile(style, size=28, band=band)
    img.alpha_composite(tile, (0, 0))
    img.alpha_composite(tile.transpose(Image.Transpose.ROTATE_90), (w - tile.width, 0))
    img.alpha_composite(tile.transpose(Image.Transpose.ROTATE_180),
                        (w - tile.width, h - tile.height))
    img.alpha_composite(tile.transpose(Image.Transpose.ROTATE_270),
                        (0, h - tile.height))
    return img


def frame(w=520, h=340, style="arch"):
    core = _frame_core(w * SCALE, h * SCALE, style=style)
    size = (w + PAD * 2, h + PAD * 2)
    canvas = _layer((size[0] * SCALE, size[1] * SCALE))
    canvas.alpha_composite(core, (PAD * SCALE, PAD * SCALE))
    canvas = _inner_glow(canvas, 9 * SCALE, 0.24)
    return canvas.resize(size, Image.LANCZOS)


# ----------------------------------------------------------------- иконки

ICON_NAMES = ("sword", "shield", "star", "key")


def _icon_core(name, size):
    img = _layer((size, size))
    d = ImageDraw.Draw(img)
    c = size / 2
    w = max(2, size // 40)
    if name == "sword":
        d.polygon([(c, size * 0.05), (c + size * 0.10, size * 0.18),
                   (c + size * 0.10, size * 0.60), (c - size * 0.10, size * 0.60),
                   (c - size * 0.10, size * 0.18)], fill=LAV, outline=GOLD)
        d.line([(c, size * 0.10), (c, size * 0.56)], fill=GOLD, width=w)
        d.line([(c - size * 0.28, size * 0.60), (c + size * 0.28, size * 0.60)],
               fill=GOLD, width=w * 2)
        d.rectangle([c - size * 0.05, size * 0.60, c + size * 0.05, size * 0.90],
                    fill=NAVY, outline=GOLD, width=w)
        d.ellipse([c - size * 0.075, size * 0.86, c + size * 0.075, size * 0.99],
                  outline=GOLD, width=w)
    elif name == "shield":
        pts = [(c, size * 0.06), (size * 0.84, size * 0.20),
               (size * 0.76, size * 0.68), (c, size * 0.94),
               (size * 0.24, size * 0.68), (size * 0.16, size * 0.20)]
        d.polygon(pts, fill=NAVY, outline=GOLD)
        d.polygon(pts, outline=GOLD, width=w * 2)
        _diamond(d, c, size * 0.46, size * 0.30, size * 0.42, fill=DEEP, gem=size * 0.10)
    elif name == "star":
        pts = []
        for k in range(10):
            ang = -math.pi / 2 + k * math.pi / 5
            r = size * (0.40 if k % 2 == 0 else 0.17)
            pts.append((c + math.cos(ang) * r, c + math.sin(ang) * r))
        d.polygon(pts, fill=LAV, outline=GOLD)
        d.polygon(pts, outline=GOLD, width=w)
        d.ellipse([c - size * 0.07, c - size * 0.07, c + size * 0.07, c + size * 0.07],
                  fill=GOLD)
    else:  # key
        d.ellipse([size * 0.10, size * 0.12, size * 0.42, size * 0.44],
                  outline=GOLD, width=w * 2)
        d.ellipse([size * 0.18, size * 0.20, size * 0.34, size * 0.36],
                  outline=LAV, width=w)
        d.line([(size * 0.36, size * 0.36), (size * 0.88, size * 0.88)],
               fill=GOLD, width=w * 2)
        d.line([(size * 0.70, size * 0.70), (size * 0.78, size * 0.62)],
               fill=GOLD, width=w * 2)
        d.line([(size * 0.62, size * 0.62), (size * 0.70, size * 0.54)],
               fill=GOLD, width=w * 2)
    return img


def icon(name, size=64):
    """Иконка в фэнтези-стиле на прозрачном фоне."""
    if name not in ICON_NAMES:
        raise ValueError(f"неизвестная иконка: {name}")
    return _icon_core(name, size * SCALE).resize((size, size), Image.LANCZOS)


def icons():
    return {name: _snap(icon(name)) for name in ICON_NAMES}


# ----------------------------------------------------------------- сборка

def _snap_loop(img):
    """Медленный эталон: цикл по пикселям (оставлен для проверки)."""
    out = img.convert("RGBA").copy()
    px = out.load()
    cache = {}
    for y in range(out.height):
        for x in range(out.width):
            r, g, b, a = px[x, y]
            if a == 0:
                continue
            key = (r, g, b)
            hit = cache.get(key)
            if hit is None:
                hit = min(
                    PALETTE,
                    key=lambda c: (c[0] - r) ** 2 + (c[1] - g) ** 2 + (c[2] - b) ** 2,
                )
                cache[key] = hit
            px[x, y] = (*hit, a)
    return out


def _snap(img):
    """Квантует цвета к палитре набора: numpy вместо пиксельного цикла."""
    out = img.convert("RGBA")
    try:
        import numpy as np
    except ImportError:
        return _snap_loop(out)
    arr = np.asarray(out, dtype=np.int32)
    palette = np.array(PALETTE, dtype=np.int32)
    rgb = arr[..., :3]
    diff = ((rgb[:, :, None, :] - palette[None, None, :, :]) ** 2).sum(axis=-1)
    result = arr.copy()
    visible = arr[..., 3] > 0
    snapped = palette[diff.argmin(axis=-1)]
    result[..., :3][visible] = snapped[visible]
    return Image.fromarray(result.astype(np.uint8), "RGBA")


def _sheet(assets, size=(1600, 900), title="button kit — эльфийская ковка"):
    sheet = Image.new("RGBA", size, (*DEEP, 255))
    d = ImageDraw.Draw(sheet)
    try:
        from PIL import ImageFont
        font = ImageFont.truetype("segoeui.ttf", 17)
    except Exception:
        font = None

    d.rounded_rectangle([20, 20, size[0] - 21, size[1] - 21], radius=18,
                        outline=GOLD, width=2)
    d.rounded_rectangle([30, 30, size[0] - 31, size[1] - 31], radius=14,
                        outline=GOLD, width=1)

    for i, state in enumerate(("normal", "hover", "pressed", "disabled")):
        im = assets[f"btn_{state}"]
        x, y = 70, 105 + i * 150
        sheet.alpha_composite(im, (x, y))
        if font:
            d.text((x + im.width + 18, y + im.height // 2 - 9), state,
                   font=font, fill=LAV)

    sheet.alpha_composite(assets["panel"], (620, 80))
    sheet.alpha_composite(assets["frame"], (1005, 455))
    x = 640
    for name in ICON_NAMES:
        im = assets[f"icon_{name}"]
        sheet.alpha_composite(im, (x, 700))
        if font:
            d.text((x, 770), name, font=font, fill=LAV)
        x += 92
    if font:
        d.text((640, 58), "panel", font=font, fill=LAV)
        d.text((1025, 433), "frame", font=font, fill=LAV)
        d.text((640, 815), title, font=font, fill=LAV)
    return sheet


def _build_kit(out_dir, style, title):
    """Общая сборка: кнопки, панель, рамка, иконки и превью."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    assets = {}
    for state in ("normal", "hover", "pressed", "disabled"):
        im = _snap(button(state=state))
        im.save(out_dir / f"button-{state}.png")
        assets[f"btn_{state}"] = im
    panel_img = _snap(panel(style=style))
    panel_img.save(out_dir / "panel-parchment.png")
    assets["panel"] = panel_img
    frame_img = _snap(frame(style=style))
    frame_img.save(out_dir / "frame-leaves.png")
    assets["frame"] = frame_img
    for name, im in icons().items():
        im.save(out_dir / f"icon-{name}.png")
        assets[f"icon_{name}"] = im
    sheet = _snap(_sheet(assets, title=title))
    sheet.save(out_dir / "ui-preview-16x9.png")
    return assets, sheet


def build(out_dir=OUT):
    """Основной набор: арочные углы эльфийской ковки."""
    return _build_kit(out_dir, "arch", "button kit — эльфийская ковка")


def build_crystal(out_dir=None):
    """Второй вариант: кристаллы вместо арочных углов, отдельная папка."""
    return _build_kit(out_dir or OUT.parent / "ui-kit-crystal",
                      "crystal", "вариант: углы-кристаллы")


def build_rune(out_dir=None):
    """Третий вариант: рунная ковка."""
    return _build_kit(out_dir or OUT.parent / "ui-kit-rune",
                      "rune", "вариант: рунная ковка")


if __name__ == "__main__":
    assets, sheet = build()
    print("Готово:", OUT)
    for name in sorted(assets):
        print(f"  {name}: {assets[name].size}")
    print(f"  превью: {sheet.size}")
    c_assets, c_sheet = build_crystal()
    print("Готово (кристаллы):", OUT.parent / "ui-kit-crystal")
    print(f"  превью: {c_sheet.size}")
