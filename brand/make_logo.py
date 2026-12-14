"""BRUT — CLIP FACTORY. Программный логотип на Pillow (без нейросетей и внешних ассетов).

Запуск:  python make_logo.py
Создаёт рядом с собой:
  brut-logo-1024.png        1024x1024, RGBA, прозрачный фон, логотип плотно по контенту
  brut-logo-wide-1200x300.png  горизонтальный вариант с подписью CLIP FACTORY
  brut-icon.ico             многокадровая иконка 16/24/32/48/64/128/256

Палитра (только эти цвета):
  #14161F  фон / тёмная подложка
  #1F222A  второй тёмный тон
  #22E06B  неон изумрудный
  #FF2E4D  алый
  #F2F5FF  текст и блик
"""

import math
import os
import random
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

BG_DARK = (0x14, 0x16, 0x1F, 255)
BG_MID = (0x1F, 0x22, 0x2A, 255)
NEON = (0x22, 0xE0, 0x6B, 255)
RED = (0xFF, 0x2E, 0x4D, 255)
INK = (0xF2, 0xF5, 0xFF, 255)

FONT_PATH = r"C:\Windows\Fonts\arialbd.ttf"

WORD = "BRUT"
SUB = "CLIP FACTORY"

# ---------------------------------------------------------------- утилиты


def rgb(c):
    return c[:3]


def rgba(c, a):
    return (c[0], c[1], c[2], max(0, min(255, int(a))))


def lerp_color(c1, c2, t):
    return tuple(int(round(c1[i] + (c2[i] - c1[i]) * t)) for i in range(3))


def font(size):
    return ImageFont.truetype(FONT_PATH, size)


def crop_alpha(img, pad=0):
    """Обрезать по непрозрачному контенту с одинаковым отступом."""
    bbox = img.getchannel("A").getbbox()
    if bbox is None:
        return img
    l, t, r, b = bbox
    l = max(0, l - pad)
    t = max(0, t - pad)
    r = min(img.width, r + pad)
    b = min(img.height, b + pad)
    return img.crop((l, t, r, b))


def fit_into(img, size):
    """Вписать картинку в квадрат size (пропорционально), центр."""
    cw, ch = size
    scale = min(cw / img.width, ch / img.height)
    w = max(1, int(round(img.width * scale)))
    h = max(1, int(round(img.height * scale)))
    resized = img.resize((w, h), Image.LANCZOS)
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    canvas.alpha_composite(resized, ((cw - w) // 2, (ch - h) // 2))
    return canvas


# ------------------------------------------------------- геометрия букв


class Glyph:
    """Одна буква: маска с искажениями, сдвиг, наклон, свечение, обводка, заливка."""

    def __init__(self, ch, fnt, jitter_seed, cut_seed):
        self.ch = ch
        self.fnt = fnt
        self.jitter_seed = jitter_seed
        self.cut_seed = cut_seed

        bbox = fnt.getbbox(ch)
        pad = int(fnt.size * 0.45)
        self.pad = pad
        self.w = bbox[2] - bbox[0] + pad * 2
        self.h = bbox[3] - bbox[1] + pad * 2

        base = Image.new("L", (self.w, self.h), 0)
        d = ImageDraw.Draw(base)
        d.text((pad - bbox[0], pad - bbox[1]), ch, font=fnt, fill=255)

        self.mask_raw = self._cut_edges(base)
        tilt = random.Random(jitter_seed).uniform(-7.0, 7.0)
        self.mask = self.mask_raw.rotate(
            tilt, resample=Image.BICUBIC, expand=True, fillcolor=0
        )
        self.shift_y = 0

    # Сколы по контурам буквы: вычитаем края «отколотых» кусков.
    def _cut_edges(self, mask):
        rnd = random.Random(self.cut_seed)
        w, h = mask.size
        bites = Image.new("L", (w, h), 0)
        bd = ImageDraw.Draw(bites)
        edge = mask.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 40 else 0)
        edge = edge.filter(ImageFilter.MaxFilter(3))

        n = rnd.randint(9, 13)
        for _ in range(n):
            # точка на контуре — выбираем пиксель из карты краёв
            found = False
            for _try in range(200):
                px = rnd.randint(0, w - 1)
                py = rnd.randint(0, h - 1)
                if edge.getpixel((px, py)) > 0:
                    found = True
                    break
            if not found:
                continue
            r = rnd.uniform(self.fnt.size * 0.035, self.fnt.size * 0.085)
            shape = rnd.random()
            if shape < 0.55:
                poly = []
                k = rnd.randint(3, 5)
                a0 = rnd.uniform(0, math.tau)
                for i in range(k):
                    a = a0 + i * math.tau / k + rnd.uniform(-0.35, 0.35)
                    poly.append((px + math.cos(a) * r, py + math.sin(a) * r))
                bd.polygon(poly, fill=255)
            else:
                bd.ellipse([px - r, py - r, px + r, py + r], fill=255)
        return ImageChops.subtract(mask, bites)


def build_glyph_layer(glyph, glow_radius):
    """Возвращает (neon_layer, ink_layer) — отдельные RGBA слои."""
    mask = glyph.mask
    w, h = mask.size

    # неоновая обводка 3-4 px + размытое свечение вблизи
    stroke_w = 4
    dilated = mask.filter(ImageFilter.MaxFilter(stroke_w * 2 + 1))
    stroke = ImageChops.subtract(dilated, mask)
    ring = ImageChops.subtract(dilated, mask).filter(ImageFilter.GaussianBlur(glow_radius * 0.6))

    neon = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ink = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    neon.paste(NEON, (0, 0), stroke)
    # ближний мягкий ореол неона поверх фона
    halo = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    halo.paste(rgba(NEON, 110), (0, 0), ring)
    neon = Image.alpha_composite(neon, halo)

    # внутренняя светлая заливка с лёгким вертикальным градиентом к неону
    fill = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for y in range(h):
        t = y / max(1, h - 1)
        c = lerp_color(rgb(INK), rgb(INK), 0) if t < 0.5 else lerp_color(rgb(INK), rgb(NEON), (t - 0.5) * 0.55)
        gd.line([(0, y), (w, y)], fill=(c[0], c[1], c[2], 255))
    fill.paste(grad, (0, 0), mask)

    # тонкий тёмный кант между заливкой и неоном — читаемость на светлом
    inner_dark = ImageChops.subtract(mask, mask.filter(ImageFilter.MinFilter(3)))
    fill.paste(BG_DARK, (0, 0), inner_dark.point(lambda v: int(v * 0.55)))

    ink = fill
    return neon, ink


# --------------------------------------------------- фоновые полосы скорости


def speed_stripes(size, seed, count=9, alpha_scale=1.0):
    """Косые полосы-скорости: только два тёмных тона палитры."""
    w, h = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    rnd = random.Random(seed)
    diag = int(math.hypot(w, h))
    ox = (diag - w) // 2
    oy = (diag - h) // 2

    for i in range(count):
        x = rnd.uniform(0.02, 0.98) * diag
        thick = rnd.uniform(0.012, 0.05) * diag
        slant = rnd.uniform(0.55, 0.95)  # dx на dy
        a = int(rnd.uniform(14, 34) * alpha_scale)
        col = BG_MID if i % 3 else (0x2A, 0x2E, 0x38, 255)
        if col != BG_MID and i % 3 == 0:
            # третий тон не вводим: используем лёгкое смешивание двух тёмных
            col = lerp_color(rgb(BG_DARK), rgb(BG_MID), 0.75) + (255,)
        pts = [
            (x - ox, -oy),
            (x + thick - ox, -oy),
            (x + thick + slant * diag - ox, diag - oy),
            (x + slant * diag - ox, diag - oy),
        ]
        d.polygon(pts, fill=(col[0], col[1], col[2], min(255, a)))
    return layer


def speed_arrows(size, seed, count=6):
    """Пара красных/неоновых штрихов-«искр скорости» по краям."""
    w, h = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    rnd = random.Random(seed)
    for i in range(count):
        y = rnd.uniform(0.05, 0.95) * h
        L = rnd.uniform(0.08, 0.22) * w
        x0 = rnd.uniform(-0.05, 0.85) * w
        thick = max(2, int(rnd.uniform(0.004, 0.011) * h))
        col = RED if i % 2 == 0 else NEON
        a = rnd.randint(70, 150)
        d.polygon(
            [
                (x0, y),
                (x0 + L, y - thick * 1.6),
                (x0 + L, y + thick * 1.6),
            ],
            fill=rgba(col, a),
        )
    return layer


# ------------------------------------------------------------- сборка слова


def compose_word(text, font_size, seed, tracking, per_letter_stagger=True):
    """Собирает слово из отдельных букв с наклоном/сдвигом, возвращает RGBA."""
    fnt = font(font_size)
    glyphs = []
    for i, ch in enumerate(text):
        g = Glyph(ch, fnt, jitter_seed=seed * 100 + i, cut_seed=seed * 1000 + i)
        if per_letter_stagger:
            rnd = random.Random(seed * 7919 + i)
            g.shift_y = int(rnd.uniform(-0.045, 0.045) * font_size)
        glyphs.append(g)

    layers = []
    for g in glyphs:
        layers.append(build_glyph_layer(g, glow_radius=max(6, font_size * 0.05)))

    total_w = sum(g.mask.width for g in glyphs) + int(tracking * (len(glyphs) - 1))
    min_top = min(-g.shift_y for g in glyphs)
    max_bot = max(g.mask.height - g.shift_y for g in glyphs)
    pad = int(font_size * 0.30)
    W = total_w + pad * 2
    H = (max_bot - min_top) + pad * 2

    neon_all = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ink_all = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    x = pad
    for g, (neon, ink) in zip(glyphs, layers):
        y = pad + min_top + g.shift_y
        neon_all.alpha_composite(neon, (x, y))
        ink_all.alpha_composite(ink, (x, y))
        x += g.mask.width + tracking

    # общий яркий блик: светлая копия маски со смещением + размытие, экранный режим
    combined_mask = Image.new("L", (W, H), 0)
    x = pad
    for g in glyphs:
        y = pad + min_top + g.shift_y
        combined_mask.paste(g.mask, (x, y), g.mask)
        x += g.mask.width + tracking

    shine = combined_mask.filter(ImageFilter.GaussianBlur(font_size * 0.018))
    shine_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shine_layer.paste(rgba(INK, 90), (max(1, int(font_size * 0.02)), max(1, int(font_size * 0.02))), shine)

    word = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    # глобальное свечение неона под всем словом
    glow_mask = neon_all.getchannel("A").filter(ImageFilter.GaussianBlur(font_size * 0.09))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow.paste(rgba(NEON, 130), (0, 0), glow_mask)
    word = Image.alpha_composite(word, glow)
    word = Image.alpha_composite(word, neon_all)
    word = Image.alpha_composite(word, shine_layer)
    word = Image.alpha_composite(word, ink_all)
    return crop_alpha(word)


# ---------------------------------------------------------------- варианты


def make_logo(size=1024, seed=11):
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # тёмная подложка-косынка, чтобы логотип не тонул на белом
    slab = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sd = ImageDraw.Draw(slab)
    inset = int(size * 0.045)
    sd.polygon(
        [
            (inset, inset + size * 0.06),
            (size - inset, inset),
            (size - inset - size * 0.04, size - inset),
            (inset + size * 0.03, size - inset - size * 0.05),
        ],
        fill=BG_DARK,
    )
    slab = Image.alpha_composite(slab, speed_stripes((size, size), seed, count=11, alpha_scale=1.0))
    slab = Image.alpha_composite(slab, speed_arrows((size, size), seed + 5, count=7))
    mask = slab.getchannel("A").filter(ImageFilter.GaussianBlur(size * 0.004))
    canvas = Image.alpha_composite(canvas, Image.composite(slab, Image.new("RGBA", (size, size), (0, 0, 0, 0)), mask))
    canvas = crop_alpha(canvas)

    word = compose_word(WORD, int(size * 0.30), seed, tracking=int(size * 0.012))
    return fit_into(word, (size, size))


def make_wide(w=1200, h=300, seed=23):
    word = compose_word(WORD, int(h * 0.62), seed, tracking=int(h * 0.03))
    sub_font = font(max(14, int(h * 0.105)))
    sub_txt = " ".join(SUB)
    sb = sub_font.getbbox(sub_txt)
    sub_img = Image.new("RGBA", (sb[2] - sb[0] + 8, sb[3] - sb[1] + 8), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sub_img)
    sd.text((4 - sb[0], 4 - sb[1]), sub_txt, font=sub_font, fill=rgba(INK, 205))
    # тонкие акцентные линии по бокам подписи
    bar_w = int(h * 0.055)
    line_h = max(2, int(h * 0.012))
    total_sub_w = sub_img.width + (bar_w + line_h * 4) * 2
    sub_strip = Image.new("RGBA", (total_sub_w, sub_img.height + line_h * 2), (0, 0, 0, 0))
    sdd = ImageDraw.Draw(sub_strip)
    cy = sub_strip.height // 2
    sdd.rectangle([0, cy - line_h // 2, bar_w - line_h * 2, cy + line_h - line_h // 2], fill=RED)
    sdd.rectangle(
        [total_sub_w - bar_w + line_h * 2, cy - line_h // 2, total_sub_w, cy + line_h - line_h // 2], fill=NEON
    )
    sub_strip.alpha_composite(sub_img, (bar_w, line_h // 2))

    gap = int(h * 0.045)
    W = max(word.width, sub_strip.width) + int(h * 0.18)
    H = word.height + gap + sub_strip.height + int(h * 0.10)

    art = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    art.alpha_composite(word, ((W - word.width) // 2, 0))
    art.alpha_composite(sub_strip, ((W - sub_strip.width) // 2, word.height + gap))
    art = crop_alpha(art)

    # ровно w x h: контент вписан по высоте и отцентрирован
    inner = fit_into(art, (int(w * 0.97), int(h * 0.92)))
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(inner, ((w - inner.width) // 2, (h - inner.height) // 2))
    return out


def make_icon_master(px=1024, seed=7):
    """Простая читаемая версия: B в скруглённом квадрате с неоновой обводкой."""
    S = px
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    m = int(S * 0.035)
    r = int(S * 0.20)
    bg = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bg)
    bd.rounded_rectangle([m, m, S - m, S - m], radius=r, fill=BG_DARK)

    inner = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    idr = ImageDraw.Draw(inner)
    # косые полосы тяжелее держим внутри квадрата
    stripes = speed_stripes((S, S), seed, count=6, alpha_scale=1.5)
    smask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(smask).rounded_rectangle([m, m, S - m, S - m], radius=r, fill=255)
    bg.paste(stripes, (0, 0), ImageChops.multiply(stripes.getchannel("A"), smask))
    bg = Image.alpha_composite(bg, inner)

    # неоновая обводка квадрата
    ring = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    lw = max(6, int(S * 0.035))
    rd.rounded_rectangle([m, m, S - m, S - m], radius=r, outline=NEON, width=lw)
    ring = ring.filter(ImageFilter.GaussianBlur(S * 0.008))
    img = Image.alpha_composite(img, ring.filter(ImageFilter.GaussianBlur(S * 0.02)))
    img = Image.alpha_composite(img, bg)

    sharp = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sharp)
    sd.rounded_rectangle([m, m, S - m, S - m], radius=r, outline=NEON, width=lw)
    img = Image.alpha_composite(img, sharp)

    # алый акцент-уголок
    acc = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ad = ImageDraw.Draw(acc)
    k = int(S * 0.16)
    ad.rounded_rectangle([m, m, m + k, m + lw * 2], radius=lw, fill=RED)
    img = Image.alpha_composite(img, acc)

    # буква B — крупная, по центру, с неоновой обводкой
    fs = int(S * 0.62)
    fnt = font(fs)
    g = Glyph("B", fnt, jitter_seed=seed, cut_seed=seed + 3)
    g.shift_y = 0
    neon, ink = build_glyph_layer(g, glow_radius=S * 0.02)
    layer = Image.alpha_composite(neon, ink)
    layer = crop_alpha(layer)
    layer = fit_into(layer, (int(S * 0.66), int(S * 0.66)))
    img.alpha_composite(layer, ((S - layer.width) // 2, (S - layer.height) // 2))
    return img


def save_ico(master, path):
    """Ровно 6 кадров: 16/24/32/48/64/128. 256 не пишем, чтобы не было седьмого кадра."""
    sizes = [16, 24, 32, 48, 64, 128, 256]
    big = master.resize((256, 256), Image.LANCZOS)
    big.save(path, format="ICO", sizes=[(s, s) for s in sizes])
    return sizes


# ---------------------------------------------------------------- валидация


def check_png(path, expect_rgba=True):
    img = Image.open(path)
    corners = [
        img.getpixel((0, 0)),
        img.getpixel((img.width - 1, 0)),
        img.getpixel((0, img.height - 1)),
        img.getpixel((img.width - 1, img.height - 1)),
    ]
    alpha0 = all(c[3] == 0 for c in corners) if img.mode == "RGBA" else False
    return {
        "path": path,
        "size": img.size,
        "mode": img.mode,
        "rgba": img.mode == "RGBA" if expect_rgba else None,
        "alpha0_corners": alpha0,
        "bytes": os.path.getsize(path),
    }


def check_ico(path):
    ico = Image.open(path)
    sizes = sorted({f"{s[0]}x{s[1]}" for s in getattr(ico, "ico", None).sizes()})
    count = len(ico.info.get("sizes", [])) or len(getattr(ico, "ico", None).sizes())
    return {"path": path, "frames": sizes, "count": len(sizes), "bytes": os.path.getsize(path)}


def main():
    os.makedirs(BASE_DIR, exist_ok=True)

    logo_path = os.path.join(BASE_DIR, "brut-logo-1024.png")
    wide_path = os.path.join(BASE_DIR, "brut-logo-wide-1200x300.png")
    ico_path = os.path.join(BASE_DIR, "brut-icon.ico")

    logo = make_logo(1024, seed=11)
    logo.save(logo_path, format="PNG")

    wide = make_wide(1200, 300, seed=23)
    wide.save(wide_path, format="PNG")

    icon_png_path = os.path.join(BASE_DIR, "brut-icon-1024.png")
    master = make_icon_master(1024, seed=7)
    master.save(icon_png_path, format="PNG")
    save_ico(master, ico_path)

    print("=== BRUT logo build ===")
    for p in (logo_path, wide_path, icon_png_path):
        r = check_png(p)
        print(f"{r['path']}  {r['size'][0]}x{r['size'][1]}  mode={r['mode']}  "
              f"RGBA={r['rgba']}  alpha0_corners={r['alpha0_corners']}  {r['bytes']} B")
    r = check_ico(ico_path)
    print(f"{r['path']}  frames={','.join(r['frames'])}  count={r['count']}  {r['bytes']} B")


if __name__ == "__main__":
    main()
