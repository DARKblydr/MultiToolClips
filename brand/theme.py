"""Аниме-тема интерфейса BRUT: палитра, шрифты и стили ttk."""

import tkinter as tk
from pathlib import Path
from tkinter import ttk

# --- палитра в стиле dionis-nx: глубокий фиолет, маджента, циан
BG = "#0E0A17"          # основной фон окна
SURFACE = "#181122"     # карточки и панели
SURFACE_2 = "#221832"   # поля ввода, наведение
BORDER = "#3A2E4C"      # тонкая граница карточек
TEXT = "#EDE5F8"        # основной текст
MUTED = "#CFC2E0"       # второстепенный текст
HINT = "#8E7FA6"        # подсказки и подписи
GREEN = "#C6A6FF"       # акцент по умолчанию (фиолет)
GREEN_DARK = "#7B3FE4"
RED = "#FFB0C0"         # ошибка
MAGENTA = "#FF4D8D"
CYAN = "#28D2E8"

UI_FONT = "Segoe UI"
FONT_TITLE = (UI_FONT, 22, "bold")
FONT_SECTION = (UI_FONT, 11, "bold")
FONT_H2 = (UI_FONT, 12, "bold")
FONT_BODY = (UI_FONT, 10)
FONT_NAV = (UI_FONT, 11, "bold")
FONT_NAV_HINT = (UI_FONT, 9)
FONT_SMALL = (UI_FONT, 9)
FONT_MONO = ("Consolas", 9)

BRAND_DIR = Path(__file__).resolve().parent
ICON_DIR = BRAND_DIR / "icons"


def icon_path(name: str, tone: str = "text") -> Path | None:
    """Путь к иконке вида cut-accent.png (tone: text/muted/accent)."""
    path = ICON_DIR / f"{name}-{tone}.png"
    return path if path.is_file() else None


GLOW_DIR = BRAND_DIR / "glow"


def glow_path(name: str) -> Path | None:
    """Путь к картинке свечения (halo.png, glow-corner.png)."""
    path = GLOW_DIR / name
    return path if path.is_file() else None


def logo_path(name: str = "brut-logo-wide-1200x300.png") -> Path | None:
    path = BRAND_DIR / name
    return path if path.is_file() else None


# Наборы акцентов: пользователь выбирает настроение, остальное не меняется.
ACCENTS = {
    "Фиолет": ("#C6A6FF", "#7B3FE4", "#E0CDFF", "#1B0A33"),
    "Маджента": ("#FF9DC0", "#C2275F", "#FFC6DA", "#3D0020"),
    "Циан": ("#6FE1F7", "#0E8CA6", "#BCF2FB", "#00252D"),
    "Минт": ("#36DDB0", "#128A6A", "#8CF0D6", "#00251B"),
    "Солнце": ("#FFC857", "#B8862A", "#FFE0A3", "#241802"),
}

DEFAULT_ACCENT = "Фиолет"


def apply_page_title(root) -> ttk.Style:
    """Компактный заголовок раздела: 16 pt, без глобальных override."""
    style = ttk.Style(root)
    style.configure("Page.TLabel", background=BG, foreground=TEXT,
                    font=(UI_FONT, 16, "bold"))
    return style


def apply_theme(root: tk.Misc, accent: str = DEFAULT_ACCENT) -> ttk.Style:
    """Настраивает ttk под тёмную аниме-тему. Вызывается при смене акцента."""
    green, green_dark, green_light, on_accent = ACCENTS.get(
        accent, ACCENTS[DEFAULT_ACCENT]
    )
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")

    root.option_add("*Font", FONT_BODY)
    root.option_add("*TCombobox*Listbox.background", SURFACE_2)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", green_dark)
    root.option_add("*TCombobox*Listbox.selectForeground", TEXT)

    style.configure(".", background=BG, foreground=TEXT, fieldbackground=SURFACE_2)
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=SURFACE)
    style.configure("Header.TFrame", background=SURFACE)
    style.configure("TLabel", background=BG, foreground=TEXT)
    style.configure("Card.TLabel", background=SURFACE, foreground=TEXT)
    style.configure("CardMuted.TLabel", background=SURFACE, foreground=HINT)
    style.configure("Muted.TLabel", background=BG, foreground=MUTED)
    style.configure("Title.TLabel", background=BG, foreground=TEXT, font=FONT_TITLE)
    style.configure("Brand.TLabel", background=SURFACE, foreground=green,
                    font=(UI_FONT, 16, "bold"))
    style.configure("Hint.TLabel", background=SURFACE, foreground=HINT)
    style.configure("Section.TLabel", background=SURFACE, foreground=green,
                    font=FONT_H2)

    # Карточка с тонкой рамкой вместо LabelFrame
    style.configure(
        "Panel.TLabelframe",
        background=SURFACE,
        bordercolor=BORDER,
        relief="solid",
        borderwidth=1,
    )
    style.configure(
        "Panel.TLabelframe.Label",
        background=SURFACE,
        foreground=green,
        font=FONT_H2,
    )
    style.configure(
        "TLabelframe",
        background=SURFACE,
        bordercolor=BORDER,
        relief="solid",
        borderwidth=1,
    )
    style.configure("TLabelframe.Label", background=SURFACE, foreground=green,
                    font=FONT_SECTION)

    style.configure(
        "TButton",
        background=SURFACE_2,
        foreground=TEXT,
        bordercolor=BORDER,
        focuscolor=green,
        padding=(12, 6),
        relief="flat",
        font=FONT_BODY,
    )
    style.map(
        "TButton",
        background=[("active", BORDER), ("pressed", green_dark)],
        foreground=[("disabled", MUTED)],
    )

    style.configure(
        "Accent.TButton",
        background=green,
        foreground=on_accent,
        font=(UI_FONT, 10, "bold"),
        padding=(18, 8),
        bordercolor=green,
        relief="flat",
    )
    style.map(
        "Accent.TButton",
        background=[("active", green_light), ("pressed", green_dark),
                    ("disabled", "#2A5C40")],
        foreground=[("disabled", "#0B2416")],
    )

    style.configure(
        "Danger.TButton",
        background=RED,
        foreground=TEXT,
        font=(UI_FONT, 10, "bold"),
        padding=(16, 8),
        bordercolor=RED,
        relief="flat",
    )
    style.map(
        "Danger.TButton",
        background=[("active", "#FF8FA8"), ("pressed", "#C2275F")],
        foreground=[("disabled", MUTED)],
    )

    style.configure("TEntry", fieldbackground=SURFACE_2, foreground=TEXT,
                    bordercolor=BORDER, insertcolor=green, padding=6)
    style.map("TEntry", bordercolor=[("focus", green)],
              fieldbackground=[("disabled", "#1A1D26")],
              foreground=[("disabled", MUTED)])

    style.configure("TCombobox", fieldbackground=SURFACE_2, background=SURFACE_2,
                    foreground=TEXT, arrowcolor=green, bordercolor=BORDER,
                    padding=5)
    style.map("TCombobox", fieldbackground=[("readonly", SURFACE_2)],
              foreground=[("readonly", TEXT)],
              bordercolor=[("focus", green)])

    style.configure("TSpinbox", fieldbackground=SURFACE_2, foreground=TEXT,
                    bordercolor=BORDER, arrowcolor=green, padding=4, insertcolor=green)

    style.configure("TRadiobutton", background=SURFACE, foreground=TEXT,
                    focuscolor=SURFACE)
    style.map("TRadiobutton",
              background=[("active", SURFACE)],
              foreground=[("active", green)])
    style.configure("TCheckbutton", background=SURFACE, foreground=TEXT)
    style.map("TCheckbutton", background=[("active", SURFACE)],
              foreground=[("active", green)])

    style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 6, 0, 0))
    style.configure(
        "TNotebook.Tab",
        background=SURFACE,
        foreground=MUTED,
        padding=(22, 10),
        font=(UI_FONT, 10, "bold"),
        borderwidth=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", SURFACE_2), ("active", "#2C3140")],
        foreground=[("selected", green), ("active", TEXT)],
        expand=[("selected", (0, 0, 0, 0))],
    )

    style.configure("TProgressbar", background=green, troughcolor=SURFACE_2,
                    bordercolor=BORDER, lightcolor=green, darkcolor=green_dark)
    # Тонкая полоса без белых кнопок-стрелок: только дорожка и ползунок.
    style.layout(
        "Slim.Vertical.TScrollbar",
        [
            (
                "Vertical.Scrollbar.trough",
                {
                    "sticky": "ns",
                    "children": [
                        ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})
                    ],
                },
            )
        ],
    )
    for name in ("Vertical.TScrollbar", "Slim.Vertical.TScrollbar"):
        style.configure(
            name,
            background=SURFACE_2,
            troughcolor=BG,
            bordercolor=BG,
            darkcolor=SURFACE_2,
            lightcolor=SURFACE_2,
            arrowcolor=green,
            gripcount=0,
            width=10,
        )
        style.map(
            name,
            background=[("active", green_dark), ("pressed", green_dark)],
        )
    return style
