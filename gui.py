"""Графический интерфейс для создания вертикальных видеоклипов."""

import math
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from cutter import parse_manual_ranges
from main import process_video
from overlay import RenderFailure, apply_banner_to_video

ACCENT_COLOUR = "#C6A6FF"
ERROR_COLOUR = "#FFB0C0"

_ICON_CACHE: dict = {}


def app_icon(name: str, tone: str = "text", half: bool = False):
    """Загружает PNG-иконку и держит ссылку, чтобы Tk её не выгрузил."""
    key = (name, tone, half)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    from brand.theme import icon_path

    path = icon_path(name, tone)
    if path is None:
        return None
    try:
        image = tk.PhotoImage(file=str(path))
        if half:
            image = image.subsample(2, 2)
    except tk.TclError:
        return None
    _ICON_CACHE[key] = image
    return image


class PreviewStrip(ttk.Frame):
    """Готовые клипы: миниатюра, название, открытие по клику."""

    def __init__(self, parent, on_open, accent_getter) -> None:
        from brand.theme import BORDER, MUTED, SURFACE, TEXT

        super().__init__(parent, style="Card.TFrame", padding=(6, 4))
        self.on_open = on_open
        self.accent_getter = accent_getter
        self._images = []

        head = tk.Frame(self, bg=SURFACE)
        head.pack(fill="x")
        tk.Label(
            head, text="ГОТОВЫЕ КЛИПЫ", bg=SURFACE, fg=MUTED,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")
        self.hint = tk.Label(
            head, text="клик — открыть видео", bg=SURFACE, fg=MUTED,
            font=("Segoe UI", 8),
        )
        self.hint.pack(side="right")

        self.holder = tk.Frame(self, bg=SURFACE)
        self.holder.pack(fill="x", pady=(4, 0))
        self._placeholder("Пока пусто: готовые клипы появятся здесь")

    def _placeholder(self, text: str) -> None:
        from brand.theme import MUTED, SURFACE

        for child in self.holder.winfo_children():
            child.destroy()
        tk.Label(
            self.holder, text=text, bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)
        ).pack(anchor="w")

    def show(self, items, message: str = "") -> None:
        """Показывает карточки: [(видео, путь к миниатюре)]."""
        from brand.theme import BORDER, MUTED, SURFACE, SURFACE_2, TEXT

        for child in self.holder.winfo_children():
            child.destroy()
        self._images.clear()
        if not items:
            self._placeholder(message or "Пока пусто: готовые клипы появятся здесь")
            return

        for video, thumb in items:
            card = tk.Frame(
                self.holder, bg=SURFACE_2, highlightthickness=1,
                highlightbackground=BORDER, cursor="hand2",
            )
            card.pack(side="left", padx=(0, 8), pady=2)

            image = None
            if thumb is not None:
                try:
                    source = tk.PhotoImage(file=str(thumb))
                    image = source.subsample(5, 5)
                except tk.TclError:
                    image = None
            if image is not None:
                self._images.append(image)
                badge = tk.Label(card, image=image, bg=SURFACE_2, bd=0)
            else:
                badge = tk.Label(
                    card, text="▶", bg=SURFACE_2, fg=MUTED,
                    font=("Segoe UI", 20), width=5, height=4,
                )
            badge.pack()

            caption = video.stem.replace("_", " ")
            if len(caption) > 12:
                caption = caption[:11] + "…"
            label = tk.Label(
                card, text=caption, bg=SURFACE_2, fg=TEXT,
                font=("Segoe UI", 8), anchor="w",
            )
            label.pack(padx=3, pady=(0, 2), anchor="w")

            def enter(_event, widget=card):
                widget.configure(highlightbackground=self.accent_getter())

            def leave(_event, widget=card):
                widget.configure(highlightbackground=BORDER)

            for widget in (card, badge, label):
                widget.bind("<Button-1>", lambda _e, v=video: self.on_open(v))
                widget.bind("<Enter>", enter)
                widget.bind("<Leave>", leave)


class ClipMakerApp:
    """Окно приложения. Весь долгий пайплайн выполняется в worker-потоке."""

    def __init__(self, root) -> None:
        self.root = root
        self.events = queue.Queue()
        self.running = False
        self.make_window = False
        self.licence = None
        if isinstance(root, tk.Tk):
            from brand.theme import BG

            root.configure(bg=BG)

        self.source_var = tk.StringVar(value="url")
        self.url_var = tk.StringVar()
        self.file_var = tk.StringVar()
        self.banner_var = tk.StringVar()
        self.banner_duration_var = tk.StringVar(value="6")
        self.stamp_var = tk.StringVar()
        self.stamp_image_var = tk.StringVar()
        self.stamp_duration_var = tk.StringVar(value="4")
        self.stamp_width_var = tk.StringVar(value="0.75")
        self.stamp_output_var = tk.StringVar()
        self.mode_var = tk.StringVar(value="auto")
        self.count_var = tk.StringVar(value="5")
        self.length_var = tk.StringVar(value="")
        self.manual_var = tk.StringVar()
        self.model_var = tk.StringVar(value="small")
        self.output_var = tk.StringVar(value="output")
        self.background_var = tk.StringVar(value="backgrounds")
        self.status_var = tk.StringVar(value="Готово к запуску")

        self._configure_style()
        self._restore_settings()
        self._built = False
        if isinstance(root, tk.Tk):
            from brand.theme import BG

            root.configure(bg=BG)

    def _restore_settings(self) -> None:
        """Возвращает поля к значениям прошлого запуска."""
        from brand.settings import load_settings, pick

        data = load_settings()
        self.source_var.set(pick(data, "source", "url"))
        self.url_var.set(pick(data, "url", ""))
        self.file_var.set(pick(data, "file", ""))
        self.banner_var.set(pick(data, "banner", ""))
        self.banner_duration_var.set(pick(data, "banner_duration", "6"))
        self.mode_var.set(pick(data, "mode", "auto"))
        self.count_var.set(pick(data, "count", "5"))
        self.length_var.set(pick(data, "length", ""))
        self.manual_var.set(pick(data, "manual", ""))
        self.model_var.set(pick(data, "model", "small"))
        self.output_var.set(pick(data, "output", "output"))
        self.background_var.set(pick(data, "backgrounds", "backgrounds"))

    def _store_settings(self) -> None:
        """Запоминает поля, чтобы не вводить их заново."""
        from brand.settings import save_settings

        save_settings(
            {
                "source": self.source_var.get(),
                "url": self.url_var.get(),
                "file": self.file_var.get(),
                "banner": self.banner_var.get(),
                "banner_duration": self.banner_duration_var.get(),
                "mode": self.mode_var.get(),
                "count": self.count_var.get(),
                "length": self.length_var.get(),
                "manual": self.manual_var.get(),
                "model": self.model_var.get(),
                "output": self.output_var.get(),
                "backgrounds": self.background_var.get(),
            }
        )

    def _open_output_folder(self) -> None:
        """Открывает папку с готовыми клипами в Проводнике."""
        import os
        import subprocess
        import sys

        target = Path(self.output_var.get().strip() or "output").expanduser()
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror(
                "Не удалось открыть папку", str(exc), parent=self.root
            )
            return
        try:
            if sys.platform == "win32":
                os.startfile(str(target))
            elif sys.platform == "darwin":
                subprocess.run(["open", str(target)], check=False)
            else:
                subprocess.run(["xdg-open", str(target)], check=False)
        except OSError as exc:
            messagebox.showerror(
                "Не удалось открыть папку",
                f"{target}\n{exc}",
                parent=self.root,
            )

    def set_licence(self, info) -> None:
        """Принимает текущую лицензию, чтобы знать лимит клипов."""
        self.licence = info
        self._apply_pro_state()

    def _pro(self) -> bool:
        """Есть ли активная подписка PRO прямо сейчас."""
        info = getattr(self, "licence", None)
        if info is None:
            try:
                from brand import licensing

                info = licensing.current()
            except Exception:
                return False
        return bool(getattr(info, "is_pro", False))

    def _apply_pro_state(self) -> None:
        """Закрывает PRO-функции, пока подписка не активирована."""
        from brand import licensing

        pro = self._pro()
        state = "normal" if pro else "disabled"
        for widget in getattr(self, "_banner_widgets", []):
            try:
                widget.configure(state=state)
            except Exception:
                pass
        hint = getattr(self, "banner_hint", None)
        if hint is not None:
            hint.configure(
                text="" if pro else f"{licensing.feature_title('banner')} — "
                                     "в подписке PRO"
            )
        button = getattr(self, "stamp_button", None)
        if button is not None:
            button.configure(state=state)
        stamp_hint = getattr(self, "stamp_hint", None)
        if stamp_hint is not None:
            stamp_hint.configure(
                text="" if pro else f"{licensing.feature_title('stamp')} — "
                                     "в подписке PRO"
            )

    def _clip_limit(self):
        """Сколько клипов разрешено за запуск (None — без лимита)."""
        info = getattr(self, "licence", None)
        if info is None:
            try:
                from brand import licensing

                info = licensing.current()
            except Exception:
                return None
        return info.clip_limit()

    def _accent_colour(self) -> str:
        """Текущий акцентный цвет интерфейса."""
        return getattr(self, "_accent", ACCENT_COLOUR)

    def _open_video(self, video) -> None:
        """Открывает готовый клип системным плеером."""
        import os
        import subprocess
        import sys

        path = Path(video)
        if not path.is_file():
            messagebox.showerror(
                "Файл не найден", f"Клип не найден:\n{path}", parent=self.root
            )
            return
        try:
            if sys.platform == "win32":
                os.startfile(str(path))
            elif sys.platform == "darwin":
                subprocess.run(["open", str(path)], check=False)
            else:
                subprocess.run(["xdg-open", str(path)], check=False)
        except OSError as exc:
            messagebox.showerror(
                "Не удалось открыть видео", f"{path}\n{exc}", parent=self.root
            )

    def _refresh_previews(self) -> None:
        """Считает миниатюры готовых клипов в отдельном потоке."""
        if getattr(self, "_previews_running", False):
            return
        self._previews_running = True
        folder = Path(self.output_var.get().strip() or "output").expanduser()

        def work() -> None:
            try:
                from brand.preview import thumbs_for

                items = thumbs_for(folder)
                message = "" if items else "В папке результатов пока нет клипов"
            except Exception as exc:  # noqa: BLE001 - показываем причину
                items, message = [], f"Не удалось прочитать клипы: {exc}"
            finally:
                self._previews_running = False
            self.events.put(("previews", (items, message)))

        threading.Thread(target=work, name="previews", daemon=True).start()

    def _copy_log(self) -> None:
        """Копирует журнал в буфер обмена, чтобы отправить текст ошибки."""
        text = self.log.get("1.0", "end").strip()
        if not text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status_var.set("Журнал скопирован в буфер обмена")

    def _configure_style(self) -> None:
        from brand.settings import load_settings, pick
        from brand.theme import ACCENTS, DEFAULT_ACCENT, FONT_SMALL, apply_theme

        accent = pick(load_settings(), "accent", DEFAULT_ACCENT)
        if accent not in ACCENTS:
            accent = DEFAULT_ACCENT
        if getattr(self.root, "_brut_accent", None) != accent:
            apply_theme(self.root, accent)
            self.root._brut_accent = accent
        ttk.Style(self.root).configure("Status.TLabel", font=FONT_SMALL)

    def build_ui(self, clips_page, stamp_page, footer) -> None:
        """Строит интерфейс по страницам: нарезка, баннер, общий футер."""
        self._build_clip_page(clips_page)
        self._build_stamp_page(stamp_page)
        self._build_footer(footer)
        self._switch_source()
        self._switch_mode()
        self._apply_pro_state()
        self._built = True
        self.root.after(120, self._poll_events)
        self.root.after(400, self._refresh_previews)

    def _build_clip_page(self, page) -> None:
        """Две колонки: источник и параметры, ниже баннер и папки."""
        page.columnconfigure(0, weight=3, uniform="clip")
        page.columnconfigure(1, weight=2, uniform="clip")

        from brand.theme import apply_page_title

        apply_page_title(self.root)
        ttk.Label(page, text="НАРЕЗКА", style="Page.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 4)
        )

        source_box = ttk.LabelFrame(page, text="Источник", padding=12)
        source_box.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=(0, 6))
        source_box.columnconfigure(1, weight=1)
        ttk.Radiobutton(
            source_box,
            text="Ссылка YouTube",
            variable=self.source_var,
            value="url",
            command=self._switch_source,
        ).grid(row=0, column=0, sticky="w", pady=(0, 6))
        ttk.Radiobutton(
            source_box,
            text="Локальный файл",
            variable=self.source_var,
            value="file",
            command=self._switch_source,
        ).grid(row=0, column=1, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Label(source_box, text="Ссылка").grid(row=1, column=0, sticky="w", padx=(0, 8))
        self.url_entry = ttk.Entry(source_box, textvariable=self.url_var)
        self.url_entry.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(0, 6))
        ttk.Label(source_box, text="Файл").grid(row=2, column=0, sticky="w", padx=(0, 8))
        self.file_entry = ttk.Entry(source_box, textvariable=self.file_var)
        self.file_entry.grid(row=2, column=1, sticky="ew")
        self.file_button = ttk.Button(
            source_box, text="Обзор…", width=8, command=self._choose_video_file
        )
        self.file_button.grid(row=2, column=2, padx=(6, 0))

        options_box = ttk.LabelFrame(page, text="Параметры клипов", padding=8)
        options_box.grid(row=1, column=1, sticky="nsew", pady=(0, 6))
        options_box.columnconfigure(0, weight=1)
        mode_row = ttk.Frame(options_box)
        mode_row.grid(row=0, column=0, sticky="w", pady=(0, 6))
        ttk.Radiobutton(
            mode_row,
            text="Автоотбор",
            variable=self.mode_var,
            value="auto",
            command=self._switch_mode,
        ).pack(side="left", padx=(0, 14))
        ttk.Radiobutton(
            mode_row,
            text="Ручные таймкоды",
            variable=self.mode_var,
            value="manual",
            command=self._switch_mode,
        ).pack(side="left")

        self.auto_options = ttk.Frame(options_box)
        self.auto_options.grid(row=1, column=0, sticky="ew")
        self.auto_options.columnconfigure(1, weight=1)

        parts_row = ttk.Frame(self.auto_options)
        parts_row.grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(parts_row, text="Частей").pack(side="left")
        ttk.Spinbox(
            parts_row,
            from_=1,
            to=200,
            width=5,
            textvariable=self.count_var,
        ).pack(side="left", padx=(6, 8))
        for preset in (5, 10, 15, 20):
            ttk.Button(
                parts_row,
                text=str(preset),
                width=3,
                command=lambda value=preset: self.count_var.set(str(value)),
            ).pack(side="left", padx=(0, 3))

        length_row = ttk.Frame(self.auto_options)
        length_row.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Label(length_row, text="Длина, сек.").pack(side="left")
        ttk.Spinbox(
            length_row,
            from_=1,
            to=600,
            width=5,
            textvariable=self.length_var,
        ).pack(side="left", padx=(6, 8))
        ttk.Label(
            length_row,
            text="пусто — делим поровну",
            style="Hint.TLabel",
        ).pack(side="left")

        self.manual_options = ttk.Frame(options_box)
        self.manual_options.grid(row=2, column=0, sticky="ew")
        self.manual_options.columnconfigure(1, weight=1)
        ttk.Label(self.manual_options, text="Отрезки").grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        ttk.Entry(self.manual_options, textvariable=self.manual_var).grid(
            row=0, column=1, sticky="ew"
        )
        ttk.Label(
            self.manual_options,
            text="00:10-00:50, 01:05-01:45",
            style="Hint.TLabel",
        ).grid(row=1, column=1, sticky="w", pady=(3, 0))

        model_row = ttk.Frame(options_box)
        model_row.grid(row=3, column=0, sticky="w", pady=(8, 0))
        ttk.Label(model_row, text="Модель").pack(side="left")
        self.model_box = ttk.Combobox(
            model_row,
            textvariable=self.model_var,
            values=("tiny", "base", "small", "medium", "large-v3"),
            state="readonly",
            width=12,
        )
        self.model_box.pack(side="left", padx=(8, 0))

        banner_box = ttk.LabelFrame(
            page, text="Видео-баннер в клипе (необязательно)", padding=12
        )
        banner_box.grid(row=2, column=0, sticky="nsew", padx=(0, 8))
        banner_box.columnconfigure(1, weight=1)
        ttk.Label(banner_box, text="Видео").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.banner_entry = ttk.Entry(banner_box, textvariable=self.banner_var)
        self.banner_entry.grid(row=0, column=1, sticky="ew")
        self.banner_pick = ttk.Button(
            banner_box, text="Обзор…", width=8, command=self._choose_banner_video
        )
        self.banner_pick.grid(row=0, column=2, padx=(6, 0))
        ttk.Label(banner_box, text="Показ, сек.").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(6, 0)
        )
        self.banner_duration = ttk.Spinbox(
            banner_box,
            from_=0.1,
            to=60,
            increment=0.5,
            width=8,
            textvariable=self.banner_duration_var,
        )
        self.banner_duration.grid(row=1, column=1, sticky="w", pady=(6, 0))
        self.banner_hint = ttk.Label(
            banner_box, text="", style="Hint.TLabel", wraplength=320
        )
        self.banner_hint.grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self._banner_widgets = [self.banner_entry, self.banner_pick,
                                self.banner_duration]

        folders_box = ttk.LabelFrame(page, text="Папки", padding=12)
        folders_box.grid(row=2, column=1, sticky="nsew")
        folders_box.columnconfigure(1, weight=1)
        self._add_folder_row(
            folders_box, 0, "Результаты", self.output_var, self._choose_output
        )
        self._add_folder_row(
            folders_box,
            1,
            "Видео-фоны",
            self.background_var,
            self._choose_backgrounds,
        )

        self.previews = PreviewStrip(
            page, self._open_video, lambda: getattr(self, "_accent", "#C6A6FF")
        )
        self.previews.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))

    def _build_stamp_page(self, page) -> None:
        """Отдельная страница: баннер на уже готовое видео."""
        page.columnconfigure(0, weight=1)
        card = ttk.LabelFrame(
            page, text="Наложить баннер на готовое видео", padding=12
        )
        card.grid(row=0, column=0, sticky="ew")
        card.columnconfigure(1, weight=1)
        ttk.Label(card, text="Готовое видео").grid(
            row=0, column=0, sticky="w", padx=(0, 10)
        )
        ttk.Entry(card, textvariable=self.stamp_var).grid(row=0, column=1, sticky="ew")
        ttk.Button(
            card, text="Обзор…", width=8, command=self._choose_stamp_video
        ).grid(row=0, column=2, padx=(8, 0))
        ttk.Label(card, text="Баннер").grid(
            row=1, column=0, sticky="w", padx=(0, 10), pady=(8, 0)
        )
        ttk.Entry(card, textvariable=self.stamp_image_var).grid(
            row=1, column=1, sticky="ew", pady=(8, 0)
        )
        ttk.Button(
            card, text="Обзор…", width=8, command=self._choose_stamp_banner
        ).grid(row=1, column=2, padx=(8, 0), pady=(8, 0))

        params = ttk.Frame(card)
        params.grid(row=2, column=0, columnspan=3, sticky="w", pady=(10, 0))
        ttk.Label(params, text="Показ, сек.").pack(side="left")
        ttk.Spinbox(
            params,
            from_=0.1,
            to=60,
            increment=0.5,
            width=6,
            textvariable=self.stamp_duration_var,
        ).pack(side="left", padx=(6, 16))
        ttk.Label(params, text="Ширина (доля кадра)").pack(side="left")
        ttk.Spinbox(
            params,
            from_=0.1,
            to=1.0,
            increment=0.05,
            width=6,
            textvariable=self.stamp_width_var,
        ).pack(side="left", padx=(6, 16))
        ttk.Label(params, text="Куда сохранить").pack(side="left")
        ttk.Entry(params, textvariable=self.stamp_output_var, width=22).pack(
            side="left", padx=(6, 0)
        )

        ttk.Label(
            card,
            text="Баннер появится по центру кадра на середине ролика. "
            "Пусто в «Куда сохранить» — файл рядом с исходником.",
            style="Hint.TLabel",
        ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))

        actions = ttk.Frame(card)
        actions.grid(row=4, column=0, columnspan=3, sticky="e", pady=(12, 0))
        self.stamp_button = ttk.Button(
            actions,
            text=" Добавить баннер",
            image=app_icon("banner", "accent"),
            compound="left",
            style="Accent.TButton",
            command=self._stamp_clicked,
        )
        self.stamp_button.pack(side="right")
        self.stamp_hint = ttk.Label(
            card, text="", style="Hint.TLabel", wraplength=520
        )
        self.stamp_hint.grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(8, 0)
        )

    def _stamp_clicked(self) -> None:
        """Кнопка страницы баннера: проверяет поля и запускает наложение."""
        if not self._pro():
            from brand import licensing

            self._append_log(licensing.feature_blocked_message("stamp"))
            self.status_var.set("Наложение баннера доступно в PRO")
            return
        self._start_stamp(
            self.stamp_var.get().strip(), self.stamp_image_var.get().strip()
        )

    def _build_footer(self, footer) -> None:
        """Общие статус, журнал, прогресс и кнопки — видны на всех страницах."""
        footer.columnconfigure(0, weight=1)

        from brand.theme import BG, MUTED

        top = ttk.Frame(footer)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)

        self.dot = tk.Canvas(top, width=12, height=12, bg=BG,
                             highlightthickness=0, bd=0)
        self.dot.grid(row=0, column=0, sticky="w", padx=(0, 8))
        self._dot_item = self.dot.create_oval(3, 3, 9, 9, fill=MUTED, outline="")
        self._pulse_running = False
        self._pulse_step = 0

        self.status_label = ttk.Label(
            top, textvariable=self.status_var, style="Status.TLabel"
        )
        self.status_label.grid(row=0, column=1, sticky="w")
        self.progress = ttk.Progressbar(
            top, mode="determinate", length=160, maximum=1, value=0
        )
        self.progress.grid(row=0, column=2, sticky="e")
        self.progress_text = ttk.Label(top, text="", style="Muted.TLabel")
        self.progress_text.grid(row=0, column=3, sticky="e", padx=(8, 0))

        log_frame = ttk.Frame(footer)
        log_frame.grid(row=1, column=0, sticky="ew", pady=(6, 8))
        log_frame.columnconfigure(0, weight=1)
        from brand.theme import BORDER, SURFACE

        self.log = tk.Text(
            log_frame,
            height=3,
            wrap="word",
            state="disabled",
            bg=SURFACE,
            fg="#F2F5FF",
            insertbackground=self._accent_colour(),
            selectbackground=self._accent_colour(),
            selectforeground="#F2F5FF",
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=self._accent_colour(),
            padx=10,
            pady=7,
            font=("Consolas", 9),
        )
        self.log.grid(row=0, column=0, sticky="ew")
        self.log_scrollbar = ttk.Scrollbar(
            log_frame,
            orient="vertical",
            style="Slim.Vertical.TScrollbar",
            command=self.log.yview,
        )
        self.log_scrollbar.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=self.log_scrollbar.set)
        self.log.bind("<Configure>", lambda _e: self._sync_log_bar())

        buttons = ttk.Frame(footer)
        buttons.grid(row=2, column=0, sticky="ew")
        buttons.columnconfigure(0, weight=1)
        ttk.Button(
            buttons,
            text=" Открыть папку",
            image=app_icon("folder"),
            compound="left",
            command=self._open_output_folder,
        ).grid(row=0, column=1, padx=(0, 8))
        ttk.Button(
            buttons,
            text=" Копировать журнал",
            image=app_icon("copy"),
            compound="left",
            command=self._copy_log,
        ).grid(row=0, column=2, padx=(0, 12))
        self.start_button = ttk.Button(
            buttons,
            text=" Создать клипы   Ctrl+Enter",
            image=app_icon("play", "accent"),
            compound="left",
            style="Accent.TButton",
            command=self._start,
        )
        self.start_button.grid(row=0, column=3, sticky="e")


    @staticmethod
    def _add_folder_row(
        parent: ttk.LabelFrame,
        row: int,
        title: str,
        variable: tk.StringVar,
        command,
    ) -> None:
        ttk.Label(parent, text=title).grid(
            row=row, column=0, sticky="w", padx=(0, 10), pady=4
        )
        ttk.Entry(parent, textvariable=variable).grid(
            row=row, column=1, sticky="ew", pady=4
        )
        ttk.Button(parent, text="Обзор…", command=command).grid(
            row=row, column=2, padx=(8, 0), pady=4
        )

    def _switch_mode(self) -> None:
        if self.mode_var.get() == "manual":
            self.auto_options.grid_remove()
            self.manual_options.grid()
        else:
            self.manual_options.grid_remove()
            self.auto_options.grid()

    def _switch_source(self) -> None:
        is_url = self.source_var.get() == "url"
        self.url_entry.configure(state="normal" if is_url else "disabled")
        file_state = "disabled" if is_url else "normal"
        self.file_entry.configure(state=file_state)
        self.file_button.configure(state=file_state)

    def _choose_video_file(self) -> None:
        selected = filedialog.askopenfilename(
            title="Выберите локальный видеофайл",
            initialdir=str(Path.home()),
            filetypes=(
                (
                    "Видеофайлы",
                    "*.mp4 *.mkv *.mov *.webm *.avi *.m4v *.mpeg *.mpg *.flv *.wmv *.ts",
                ),
                ("Все файлы", "*.*"),
            ),
            parent=self.root,
        )
        if selected:
            self.file_var.set(selected)

    def _choose_banner_video(self) -> None:
        selected = filedialog.askopenfilename(
            title="Выберите видео-баннер",
            initialdir=str(Path.home()),
            filetypes=(
                (
                    "Видеофайлы",
                    "*.mp4 *.mkv *.mov *.webm *.avi *.m4v *.mpeg *.mpg *.flv *.wmv *.ts",
                ),
                ("Все файлы", "*.*"),
            ),
            parent=self.root,
        )
        if selected:
            self.banner_var.set(selected)

    def _choose_output(self) -> None:
        selected = filedialog.askdirectory(
            title="Выберите папку для готовых клипов",
            initialdir=self.output_var.get() or str(Path.cwd()),
            parent=self.root,
        )
        if selected:
            self.output_var.set(selected)

    def _choose_backgrounds(self) -> None:
        selected = filedialog.askdirectory(
            title="Выберите папку с видео-фонами",
            initialdir=self.background_var.get() or str(Path.cwd()),
            parent=self.root,
        )
        if selected:
            self.background_var.set(selected)

    def _choose_stamp_video(self) -> None:
        selected = filedialog.askopenfilename(
            title="Выберите готовое видео",
            initialdir=str(Path.home()),
            filetypes=(
                (
                    "Видеофайлы",
                    "*.mp4 *.mkv *.mov *.webm *.avi *.m4v *.mpeg *.mpg *.flv *.wmv *.ts",
                ),
                ("Все файлы", "*.*"),
            ),
            parent=self.root,
        )
        if selected:
            self.stamp_var.set(selected)

    def _choose_stamp_banner(self) -> None:
        selected = filedialog.askopenfilename(
            title="Выберите баннер (PNG или видео)",
            initialdir=str(Path.home()),
            filetypes=(
                (
                    "Изображения",
                    "*.png *.webp *.gif",
                ),
                (
                    "Видеофайлы",
                    "*.mp4 *.mkv *.mov *.webm *.avi",
                ),
                ("Все файлы", "*.*"),
            ),
            parent=self.root,
        )
        if selected:
            self.stamp_image_var.set(selected)

    def _append_log(self, message: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", message.rstrip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        self._sync_log_bar()

    def _start_pulse(self) -> None:
        """Включает пульсацию точки, пока идёт обработка."""
        self._pulse_running = True
        self._pulse_tick()

    def _stop_pulse(self) -> None:
        """Останавливает пульсацию и возвращает точку в спокойный вид."""
        from brand.theme import MUTED

        self._pulse_running = False
        self._pulse_fill = None
        if hasattr(self, "dot"):
            self.dot.coords(self._dot_item, 3, 3, 9, 9)
            self.dot.itemconfigure(self._dot_item, fill=MUTED)

    def _pulse_tick(self) -> None:
        """Плавно «дышит» точкой: размер и цвет по синусу."""
        import math

        from brand.theme import ACCENTS, GREEN

        if not self._pulse_running or not hasattr(self, "dot"):
            return
        try:
            if not self.dot.winfo_exists():
                return
        except tk.TclError:
            return
        self._pulse_step = (self._pulse_step + 1) % 40
        phase = math.sin(self._pulse_step / 40 * 2 * math.pi)
        radius = 3.0 + 1.6 * (phase + 1) / 2
        centre = 6
        self.dot.coords(
            self._dot_item,
            centre - radius,
            centre - radius,
            centre + radius,
            centre + radius,
        )
        accent = getattr(self, "_accent", GREEN)
        if getattr(self, "_pulse_fill", None) != accent:
            self.dot.itemconfigure(self._dot_item, fill=accent)
            self._pulse_fill = accent
        self.dot.after(50, self._pulse_tick)

    def _sync_log_bar(self) -> None:
        """Прячет полосу журнала, пока весь текст виден целиком."""
        if not hasattr(self, "log_scrollbar"):
            return
        try:
            first, last = self.log.yview()
        except tk.TclError:
            return
        fits = first <= 0.0 and last >= 1.0
        shown = self.log_scrollbar.winfo_ismapped() == 1
        if fits and shown:
            self.log_scrollbar.grid_remove()
        elif not fits and not shown:
            self.log_scrollbar.grid()

    def _start(self) -> None:
        if self.running:
            return
        if self.banner_var.get().strip() and not self._pro():
            from brand import licensing

            self._append_log(licensing.feature_blocked_message("banner"))
            self.status_var.set("Баннер на клипы доступен в PRO")
            return
        url: Optional[str] = None
        file_path: Optional[Path] = None
        if self.source_var.get() == "url":
            url = self.url_var.get().strip()
            if not url.startswith(("https://", "http://")):
                messagebox.showerror(
                    "Проверьте ссылку",
                    "Введите полную ссылку, начинающуюся с http:// или https://.",
                    parent=self.root,
                )
                return
        else:
            selected_file = self.file_var.get().strip()
            if not selected_file:
                messagebox.showerror(
                    "Выберите видео",
                    "Укажите путь к локальному видеофайлу или нажмите «Обзор…».",
                    parent=self.root,
                )
                return
            file_path = Path(selected_file).expanduser()
            if not file_path.exists():
                messagebox.showerror(
                    "Файл не найден",
                    f"Локальный видеофайл не найден:\n{file_path}",
                    parent=self.root,
                )
                return
            if not file_path.is_file():
                messagebox.showerror(
                    "Выберите файл",
                    f"Указанный путь не является файлом:\n{file_path}",
                    parent=self.root,
                )
                return

        banner_video: Optional[Path] = None
        banner_duration = 6.0
        selected_banner = self.banner_var.get().strip()
        if selected_banner:
            banner_video = Path(selected_banner).expanduser()
            if not banner_video.exists():
                messagebox.showerror(
                    "Видео-баннер не найден",
                    f"Видео-баннер не найден:\n{banner_video}",
                    parent=self.root,
                )
                return
            if not banner_video.is_file():
                messagebox.showerror(
                    "Выберите видео-баннер",
                    f"Указанный путь не является файлом:\n{banner_video}",
                    parent=self.root,
                )
                return
            try:
                banner_duration = float(self.banner_duration_var.get())
            except ValueError:
                messagebox.showerror(
                    "Проверьте длительность баннера",
                    "Введите длительность показа баннера числом больше нуля.",
                    parent=self.root,
                )
                return
            if not math.isfinite(banner_duration) or banner_duration <= 0:
                messagebox.showerror(
                    "Проверьте длительность баннера",
                    "Длительность показа баннера должна быть числом больше нуля.",
                    parent=self.root,
                )
                return

        manual: Optional[str] = None
        count = 5
        clip_length: Optional[float] = None
        if self.mode_var.get() == "manual":
            manual = self.manual_var.get().strip()
            try:
                parse_manual_ranges(manual)
            except ValueError as exc:
                messagebox.showerror("Неверные таймкоды", str(exc), parent=self.root)
                return
        else:
            try:
                count = int(self.count_var.get())
            except ValueError:
                messagebox.showerror(
                    "Проверьте параметры",
                    "Количество должно быть целым числом.",
                    parent=self.root,
                )
                return
            if count < 1:
                messagebox.showerror(
                    "Проверьте параметры",
                    "Количество клипов должно быть не меньше 1.",
                    parent=self.root,
                )
                return
            limit = self._clip_limit()
            if limit is not None and count > limit:
                count = limit
                self._append_log(
                    f"Бесплатная версия: не больше {limit} клипов за запуск. "
                    "Лимит снимается подпиской PRO."
                )
            length_text = self.length_var.get().strip().replace(",", ".")
            if length_text:
                try:
                    clip_length = float(length_text)
                except ValueError:
                    messagebox.showerror(
                        "Проверьте параметры",
                        "Длительность должна быть числом или пустой — "
                        "тогда она считается автоматически.",
                        parent=self.root,
                    )
                    return
                if not math.isfinite(clip_length) or clip_length <= 0:
                    messagebox.showerror(
                        "Проверьте параметры",
                        "Длительность клипа должна быть больше нуля.",
                        parent=self.root,
                    )
                    return

        output_dir = self.output_var.get().strip()
        background_dir = self.background_var.get().strip()
        if not output_dir or not background_dir:
            messagebox.showerror(
                "Не выбраны папки",
                "Укажите папки для результатов и видео-фонов.",
                parent=self.root,
            )
            return

        self._store_settings()
        self.running = True
        self.start_button.configure(state="disabled")
        self._start_pulse()
        self.status_var.set("Запуск обработки…")
        self.status_label.configure(foreground=self._accent_colour())
        self._reset_progress()
        source_label = url if url is not None else str(file_path)
        self._append_log(f"Начата обработка: {source_label}")
        if banner_video is not None:
            self._append_log(
                f"Баннер: {banner_video} ({banner_duration:g} сек. по центру клипа)"
            )

        arguments = {
            "url": url,
            "file_path": file_path,
            "banner_video": banner_video,
            "banner_duration": banner_duration,
            "manual": manual,
            "count": count,
            "max_clips": self._clip_limit(),
            "clip_length": clip_length,
            "model": self.model_var.get(),
            "output_dir": Path(output_dir),
            "background_dir": Path(background_dir),
        }
        threading.Thread(
            target=self._worker,
            kwargs=arguments,
            name="clip-maker-worker",
            daemon=True,
        ).start()

    def _start_stamp(self, video_text: str, banner_text: str) -> None:
        if self.running:
            return
        if not video_text or not banner_text:
            messagebox.showerror(
                "Заполните блок баннера",
                "Для наложения баннера на готовое видео укажите и видео, "
                "и файл баннера.",
                parent=self.root,
            )
            return
        video = Path(video_text).expanduser()
        banner = Path(banner_text).expanduser()
        for path, label in ((video, "Готовое видео"), (banner, "Баннер")):
            if not path.exists():
                messagebox.showerror(
                    f"{label} не найден", f"Файл не найден:\n{path}", parent=self.root
                )
                return
            if not path.is_file():
                messagebox.showerror(
                    f"Выберите {label.lower()}",
                    f"Путь не является файлом:\n{path}",
                    parent=self.root,
                )
                return
        try:
            duration = float(self.stamp_duration_var.get())
            width_ratio = float(self.stamp_width_var.get())
        except ValueError:
            messagebox.showerror(
                "Проверьте параметры",
                "Длительность и ширина баннера должны быть числами.",
                parent=self.root,
            )
            return
        if not math.isfinite(duration) or duration <= 0:
            messagebox.showerror(
                "Проверьте параметры",
                "Длительность показа баннера должна быть больше нуля.",
                parent=self.root,
            )
            return
        if not math.isfinite(width_ratio) or not 0 < width_ratio <= 1:
            messagebox.showerror(
                "Проверьте параметры",
                "Ширина баннера должна быть долей от 0 до 1.",
                parent=self.root,
            )
            return
        output_text = self.stamp_output_var.get().strip()
        output = Path(output_text).expanduser() if output_text else None
        if output is not None:
            if output.is_dir():
                messagebox.showerror(
                    "Укажите файл",
                    f"«Куда сохранить» должно быть файлом, а не папкой:\n{output}",
                    parent=self.root,
                )
                return
            if output.resolve() == video.resolve():
                messagebox.showerror(
                    "Другое имя",
                    "Результат не может перезаписать исходное видео. "
                    "Укажите другое имя файла.",
                    parent=self.root,
                )
                return

        self.running = True
        self.start_button.configure(state="disabled")
        self.status_var.set("Добавляю баннер в готовое видео…")
        self.status_label.configure(foreground=self._accent_colour())
        self._reset_progress()
        self._append_log(
            f"Баннер поверх готового видео: {video} "
            f"({duration:g} сек. по центру)"
        )
        threading.Thread(
            target=self._stamp_worker,
            kwargs={
                "video": video,
                "banner": banner,
                "output": output,
                "duration": duration,
                "width_ratio": width_ratio,
            },
            name="stamp-banner-worker",
            daemon=True,
        ).start()

    def _stamp_worker(
        self,
        *,
        video: Path,
        banner: Path,
        output: Optional[Path],
        duration: float,
        width_ratio: float,
    ) -> None:
        try:
            if output is None:
                output = video.with_name(
                    f"{video.stem}_с_баннером{video.suffix or '.mp4'}"
                )
            result = apply_banner_to_video(
                video,
                banner,
                output,
                duration=duration,
                width_ratio=width_ratio,
            )
        except (RenderFailure, OSError) as exc:
            self.events.put(("error", str(exc)))
        else:
            self.events.put(("done", [result]))

    def _worker(
        self,
        *,
        url: Optional[str],
        file_path: Optional[Path],
        banner_video: Optional[Path],
        banner_duration: float,
        manual: Optional[str],
        count: int,
        max_clips,
        clip_length: Optional[float],
        model: str,
        output_dir: Path,
        background_dir: Path,
    ) -> None:
        try:
            outputs = process_video(
                url,
                file_path=file_path,
                banner_video=banner_video,
                banner_duration=banner_duration,
                manual=manual,
                count=count,
                max_clips=max_clips,
                clip_length=clip_length,
                model=model,
                output_dir=output_dir,
                background_dir=background_dir,
                progress=lambda message: self.events.put(("progress", message)),
                on_progress=lambda done, total: self.events.put(
                    ("step", (done, total))
                ),
            )
        except Exception as exc:
            self.events.put(("error", str(exc) or repr(exc)))
        else:
            self.events.put(("done", outputs))

    def _reset_progress(self) -> None:
        """Обнуляет полосу прогресса перед новой задачей."""
        self.progress.configure(mode="determinate", maximum=1, value=0)
        try:
            self.progress_text.configure(text="")
        except Exception:
            pass

    def bind_hotkey(self) -> None:
        """Ctrl+Enter запускает нарезку, пока открыта эта страница."""
        self.root.bind_all("<Control-Return>", lambda _e: self._start())

    def _finish(self) -> None:
        self.running = False
        self._stop_pulse()
        self.start_button.configure(state="normal")
        try:
            self.progress.configure(maximum=1, value=0)
            self.progress_text.configure(text="")
        except Exception:
            pass

    def _poll_events(self) -> None:
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "progress":
                    self.status_var.set(str(payload))
                    self._append_log(str(payload))
                elif event == "step":
                    done, total = payload
                    self.progress.configure(maximum=max(1, total), value=done)
                    try:
                        self.progress_text.configure(text=f"{done}/{total}")
                    except Exception:
                        pass
                    self.status_var.set(f"Сборка клипов: {done} из {total}")
                    self.status_label.configure(foreground=self._accent_colour())
                elif event == "previews":
                    items, message = payload
                    if hasattr(self, "previews"):
                        self.previews.show(items, message)
                elif event == "done":
                    self._finish()
                    self._refresh_previews()
                    outputs = list(payload)
                    self.status_var.set(f"Готово: создано клипов — {len(outputs)}")
                    self.status_label.configure(foreground=self._accent_colour())
                    self._append_log(f"Обработка завершена. Файлов: {len(outputs)}")
                elif event == "error":
                    self._finish()
                    message = str(payload)
                    self.status_var.set("Ошибка при обработке")
                    self.status_label.configure(foreground=ERROR_COLOUR)
                    self._append_log(f"Ошибка: {message}")
                    messagebox.showerror(
                        "Не удалось создать клипы",
                        message,
                        parent=self.root,
                    )
        except queue.Empty:
            pass
        self.root.after(120, self._poll_events)


def launch_gui() -> None:
    """Создаёт и запускает окно приложения."""
    root = tk.Tk()
    MainApp(root)
    root.mainloop()


class ScrollArea(ttk.Frame):
    """Область с вертикальной прокруткой: содержимое больше экрана."""

    def __init__(self, parent) -> None:
        super().__init__(parent)
        from brand.theme import BG

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self.canvas = tk.Canvas(self, highlightthickness=0, bg=BG)
        self.scrollbar = ttk.Scrollbar(
            self,
            orient="vertical",
            style="Slim.Vertical.TScrollbar",
            command=self.canvas.yview,
        )
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self._bar_visible = True

        self.inner = tk.Frame(self.canvas, bg=BG)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._fit_scrollregion)
        self.canvas.bind("<Configure>", self._fit_width)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)
        self._bind_wheel()

    def _fit_scrollregion(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self._sync_bar()

    def _sync_bar(self) -> None:
        """Показывает полосу только когда содержимое не помещается."""
        needed = self.inner.winfo_reqheight() > self.canvas.winfo_height() + 2
        if needed and not self._bar_visible:
            self.scrollbar.grid()
            self._bar_visible = True
        elif not needed and self._bar_visible:
            self.scrollbar.grid_remove()
            self._bar_visible = False

    def _fit_width(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)
        self._sync_bar()

    _areas: list = []

    def _bind_wheel(self, _event=None) -> None:
        """Одна общая привязка колеса на всё приложение."""
        if not ScrollArea._areas:
            ScrollArea._areas = [self]
            self.canvas.bind_all("<MouseWheel>", ScrollArea._wheel)
        elif self not in ScrollArea._areas:
            ScrollArea._areas.append(self)

    def _unbind_wheel(self, _event=None) -> None:
        """Привязка общая, поэтому при уходе курсора ничего не снимаем."""

    @staticmethod
    def _wheel(event) -> None:
        """Прокручивает ту область, над которой находится курсор."""
        for area in list(ScrollArea._areas):
            canvas = getattr(area, "canvas", None)
            if canvas is None or not canvas.winfo_exists():
                continue
            left = canvas.winfo_rootx()
            top = canvas.winfo_rooty()
            if not (
                left <= event.x_root <= left + canvas.winfo_width()
                and top <= event.y_root <= top + canvas.winfo_height()
            ):
                continue
            first, last = canvas.yview()
            if first <= 0.0 and last >= 1.0:
                return
            step = -1 if event.delta > 0 else 1
            canvas.yview_scroll(step * 3, "units")
            return


class SubscriptionPage(ttk.Frame):
    """Активация ключа и состояние подписки."""

    def __init__(self, parent, on_change) -> None:
        from brand import licensing
        from brand.theme import MUTED, SURFACE, TEXT

        super().__init__(parent)
        self.on_change = on_change
        self.columnconfigure(0, weight=1)
        self.pack(fill="both", expand=True)

        card = ttk.LabelFrame(self, text="Подписка", padding=14)
        card.grid(row=0, column=0, sticky="ew")
        card.columnconfigure(0, weight=1)

        self.status = tk.Label(
            card, text="", bg=SURFACE, fg=TEXT,
            font=("Segoe UI", 18, "bold"), anchor="w",
        )
        self.status.grid(row=0, column=0, sticky="w")

        self.detail = tk.Label(
            card, text="", bg=SURFACE, fg=MUTED,
            font=("Segoe UI", 10), anchor="w", justify="left",
        )
        self.detail.grid(row=1, column=0, sticky="w", pady=(4, 12))

        ttk.Label(card, text="Ключ активации").grid(row=2, column=0, sticky="w")
        self.entry = ttk.Entry(card, font=("Consolas", 10))
        self.entry.grid(row=3, column=0, sticky="ew", pady=(4, 8))

        ttk.Label(card, text="Сервер активации (необязательно)").grid(
            row=4, column=0, sticky="w", pady=(4, 0)
        )
        self.server_var = tk.StringVar(value=self._saved_server())
        ttk.Entry(card, textvariable=self.server_var).grid(
            row=5, column=0, sticky="ew", pady=(4, 10)
        )

        actions = ttk.Frame(card)
        actions.grid(row=6, column=0, sticky="ew")
        actions.columnconfigure(0, weight=1)
        ttk.Button(
            actions, text=" Проверить онлайн", command=self._check_online,
        ).grid(row=0, column=0, sticky="w")
        ttk.Button(
            actions, text=" Ключ", image=app_icon("key"),
            compound="left", style="Accent.TButton", command=self._activate,
        ).grid(row=0, column=1, sticky="e")

        self.message = tk.Label(
            card, text="", bg=SURFACE, fg=MUTED,
            font=("Segoe UI", 9), anchor="w", justify="left",
        )
        self.message.grid(row=7, column=0, sticky="w", pady=(10, 0))

        ttk.Label(
            self,
            text="Бесплатно: до 3 клипов, без баннера и UI-кита. PRO снимает "
                 "лимиты; ключ проверяется и без интернета.",
            style="Muted.TLabel", wraplength=560, justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(12, 0))

        self.refresh()

    def refresh(self) -> None:
        """Перечитывает состояние лицензии и обновляет тексты."""
        from brand import licensing
        from brand.theme import MUTED, TEXT

        info = licensing.current()
        self.status.configure(
            text=info.title, fg=TEXT if info.valid else "#FFB0C0"
        )
        if info.is_pro:
            tail = (f" до {info.expires.strftime('%d.%m.%Y')}, осталось "
                    f"{info.days_left} дн." if info.expires else " бессрочно")
            detail = (f"Активна подписка PRO{tail}. Лимит снят, "
                      "баннер и UI-кит доступны.")
        elif info.trial:
            detail = (f"Пробный период: осталось {info.days_left} дн. "
                      "Доступно как во FREE: 3 клипа, без баннера и UI-кита.")
        else:
            detail = info.reason or (
                "Активируйте ключ: PRO снимает лимит клипов и открывает "
                "баннер и UI-кит."
            )
        self.detail.configure(text=detail)
        self.message.configure(text=licensing.status_line(info), fg=MUTED)

    @staticmethod
    def _saved_server() -> str:
        """Адрес сервера из настроек прошлого запуска."""
        from brand.settings import load_settings, pick

        return pick(load_settings(), "server_url", "")

    def _server_url(self) -> str:
        """Возвращает и запоминает адрес сервера активации."""
        from brand.settings import load_settings, save_settings

        url = self.server_var.get().strip()
        data = load_settings()
        if data.get("server_url") != url:
            data["server_url"] = url
            save_settings(data)
        return url

    def _check_online(self) -> None:
        """Проверяет связь с сервером и состояние токена."""
        from brand import activation

        url = self._server_url()
        if not url:
            self.message.configure(
                text="Укажите адрес сервера, чтобы проверять подписку онлайн.",
                fg="#FFB0C0",
            )
            return
        token = activation.load_token().get("token", "")
        if not token:
            self.message.configure(
                text="Онлайн-токена ещё нет: активируйте ключ с сервером.",
                fg="#FFB0C0",
            )
            return
        try:
            activation.heartbeat(token, url)
        except activation.ActivationError as exc:
            state = activation.decide(server_ok=False)
            self.message.configure(
                text=f"{state.get('message', '')} ({exc})", fg="#FFB0C0"
            )
            return
        state = activation.decide(server_ok=True)
        self.message.configure(
            text=state.get("message", "Сервер подтвердил подписку."), fg="#C6A6FF"
        )

    def _activate(self) -> None:
        """Проверяет ключ и сохраняет его."""
        from brand import licensing

        key = self.entry.get().strip()
        if not key:
            self.message.configure(text="Вставьте ключ активации.", fg="#FFB0C0")
            return
        url = self._server_url()
        if url:
            from brand import activation

            try:
                result = activation.activate_online(key, url)
            except activation.ActivationError as exc:
                self.message.configure(
                    text=f"Сервер недоступен ({exc}). Пробую офлайн-ключ…",
                    fg="#FFB0C0",
                )
            else:
                self.message.configure(
                    text=f"Активировано на сервере: {result.get('expires', '')}",
                    fg="#C6A6FF",
                )
        try:
            info = licensing.activate(key)
        except licensing.LicenseError as exc:
            self.message.configure(text=f"Не удалось активировать: {exc}", fg="#FFB0C0")
            return
        self.refresh()
        self.message.configure(
            text=f"Ключ активирован: {info.plan}, осталось {info.days_left} дн.",
            fg="#C6A6FF",
        )
        self.on_change(info)


class NeonStrip(tk.Canvas):
    """Акцентная полоса под шапкой с бегущим световым бликом."""

    def __init__(self, parent, colour: str) -> None:
        super().__init__(parent, height=4, highlightthickness=0, bd=0, bg=colour)
        self.colour = colour
        self.glow = _mix(colour, "#FFFFFF", 0.55)
        self._x = -160.0
        self._beams = [
            self.create_rectangle(-160, 0, 0, 4, fill=_mix(colour, "#FFFFFF", 0.25),
                                  outline=""),
            self.create_rectangle(-160, 0, 0, 4, fill=self.glow, outline=""),
            self.create_rectangle(-160, 0, 0, 4, fill=_mix(colour, "#FFFFFF", 0.85),
                                  outline=""),
        ]
        self.after(30, self._tick)

    def set_colour(self, colour: str) -> None:
        """Меняет цвет полосы и блика."""
        self.colour = colour
        self.glow = _mix(colour, "#FFFFFF", 0.55)
        self.configure(bg=colour)
        self.itemconfigure(self._beams[0], fill=_mix(colour, "#FFFFFF", 0.25))
        self.itemconfigure(self._beams[1], fill=self.glow)
        self.itemconfigure(self._beams[2], fill=_mix(colour, "#FFFFFF", 0.85))

    def _tick(self) -> None:
        try:
            if not self.winfo_exists():
                return
            width = self.winfo_width()
        except tk.TclError:
            return
        try:
            if not self.winfo_ismapped() or \
                    self.winfo_toplevel().state() == "iconic":
                self.after(250, self._tick)
                return
        except tk.TclError:
            return
        self._x += 7
        if self._x > width + 180:
            self._x = -180
        try:
            self.coords(self._beams[0], self._x - 34, 0, self._x + 4, 4)
            self.coords(self._beams[1], self._x - 18, 0, self._x + 18, 4)
            self.coords(self._beams[2], self._x - 4, 0, self._x + 34, 4)
            self.after(30, self._tick)
        except tk.TclError:
            return


class BrandHeader(ttk.Frame):
    """Шапка с логотипом BRUT, слоганом и выбором акцентного цвета."""

    def __init__(self, parent, accent: str = "Фиолет", on_accent=None) -> None:
        from brand.theme import ACCENTS, SURFACE, logo_path

        super().__init__(parent, style="Header.TFrame", padding=(18, 12))
        self.columnconfigure(1, weight=1)

        halo_file = None
        try:
            from brand.theme import glow_path

            halo_file = glow_path("halo.png")
        except Exception:
            halo_file = None
        if halo_file is not None:
            try:
                self._halo = tk.PhotoImage(file=str(halo_file))
                halo = tk.Canvas(
                    self, height=110, bg=SURFACE, highlightthickness=0, bd=0,
                )
                halo.create_image(-10, -40, anchor="nw", image=self._halo)
                halo.place(x=0, y=0, relwidth=1)
            except tk.TclError:
                self._halo = None

        path = logo_path("brut-logo-header.png")
        self._image = None
        if path is not None:
            try:
                self._image = tk.PhotoImage(file=str(path))
            except tk.TclError:
                self._image = None

        if self._image is not None:
            ttk.Label(self, image=self._image, style="Card.TLabel").grid(
                row=0, column=0, rowspan=2, sticky="w", padx=(0, 16)
            )
        else:
            ttk.Label(self, text="BRUT", style="Brand.TLabel").grid(
                row=0, column=0, rowspan=2, sticky="w", padx=(0, 16)
            )

        ttk.Label(
            self,
            text="CLIP FACTORY",
            style="Card.TLabel",
            font=("Segoe UI", 13, "bold"),
        ).grid(row=0, column=1, sticky="sw")
        ttk.Label(
            self,
            text="нарезка YouTube на вертикальные клипы · генератор UI-кита",
            style="CardMuted.TLabel",
        ).grid(row=1, column=1, sticky="nw")

        self.strip = NeonStrip(self, ACCENTS.get(accent, next(iter(ACCENTS.values())))[0])
        self.strip.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(10, 0))

        if on_accent is not None:
            self.accent_var = tk.StringVar(value=accent)
            picker = ttk.Frame(self, style="Header.TFrame")
            picker.grid(row=0, column=2, rowspan=2, sticky="ne")
            ttk.Label(picker, text="Акцент", style="CardMuted.TLabel").pack(
                side="left", padx=(0, 6)
            )
            box = ttk.Combobox(
                picker,
                textvariable=self.accent_var,
                values=tuple(ACCENTS),
                state="readonly",
                width=10,
            )
            box.pack(side="left")
            box.bind(
                "<<ComboboxSelected>>",
                lambda _e: on_accent(self.accent_var.get()),
            )

    def set_accent_color(self, colour: str) -> None:
        """Перекрашивает неоновую полосу под выбранный акцент."""
        self.strip.set_colour(colour)


def _mix(first: str, second: str, ratio: float) -> str:
    """Смешивает два цвета: ratio 0 — первый, 1 — второй."""
    a = tuple(int(first[i : i + 2], 16) for i in (1, 3, 5))
    b = tuple(int(second[i : i + 2], 16) for i in (1, 3, 5))
    mixed = tuple(int(round(x + (y - x) * ratio)) for x, y in zip(a, b))
    return "#%02X%02X%02X" % mixed


class SideNav(tk.Frame):
    """Вертикальное меню разделов: иконка, заголовок, подпись."""

    ICONS = {"clips": "cut", "stamp": "banner", "kit": "kit"}

    def __init__(self, parent, items, on_select, accent: str) -> None:
        from brand.theme import FONT_NAV, FONT_NAV_HINT, MUTED, SURFACE, TEXT

        super().__init__(parent, bg=SURFACE, width=208)
        self.pack_propagate(False)
        self.on_select = on_select
        self.accent = accent
        self.rows = {}
        self._tokens = {}

        from brand.theme import HINT

        tk.Label(
            self, text="РАЗДЕЛЫ", bg=SURFACE, fg=HINT, anchor="w",
            font=("Segoe UI", 9, "bold"),
        ).pack(fill="x", padx=(14, 10), pady=(12, 8))

        for key, title, subtitle in items:
            row = tk.Frame(self, bg=SURFACE, cursor="hand2")
            row.pack(fill="x", pady=(0, 4))
            bar = tk.Frame(row, bg=SURFACE, width=3)
            bar.pack(side="left", fill="y")

            icon_name = self.ICONS.get(key)
            icon = app_icon(icon_name, "muted", half=True) if icon_name else None
            badge = tk.Label(row, bg=SURFACE, image=icon)
            if icon is not None:
                badge.image = icon
            badge.pack(side="left", padx=(10, 8), pady=8)

            box = tk.Frame(row, bg=SURFACE)
            box.pack(side="left", fill="x", expand=True, pady=8, padx=(0, 8))
            label = tk.Label(
                box, text=title, bg=SURFACE, fg=TEXT, anchor="w", font=FONT_NAV
            )
            label.pack(fill="x")
            hint = tk.Label(
                box, text=subtitle, bg=SURFACE, fg=HINT, anchor="w",
                font=FONT_NAV_HINT,
            )
            hint.pack(fill="x")

            widgets = (row, box, label, hint, bar, badge)
            for widget in widgets:
                widget.bind("<Button-1>", lambda _e, k=key: self.on_select(k))
                widget.bind("<Enter>", lambda _e, k=key: self._fade(k, 1))
                widget.bind("<Leave>", lambda _e, k=key: self._fade(k, 0))
            self.rows[key] = widgets
            self._tokens[key] = 0

    def _paint(self, key: str, colour: str, active: bool) -> None:
        from brand.theme import HINT, TEXT

        row, box, label, hint, bar, badge = self.rows[key]
        for widget in (row, box, badge):
            widget.configure(bg=colour)
        label.configure(bg=colour, fg=self.accent if active else TEXT)
        hint.configure(bg=colour, fg=HINT)
        hint.configure(bg=colour)
        bar.configure(bg=self.accent if active else colour)
        icon_name = self.ICONS.get(key)
        if icon_name:
            icon = app_icon(icon_name, "accent" if active else "muted", half=True)
            if icon is not None:
                badge.configure(image=icon)
                badge.image = icon

    def _fade(self, key: str, direction: int) -> None:
        """Плавно подсвечивает пункт при наведении."""
        from brand.theme import SURFACE, SURFACE_2

        if key == getattr(self, "_active", None):
            return
        self._tokens[key] += 1
        token = self._tokens[key]
        steps = 6

        def step(ratio: float = 0.0, index: int = 0) -> None:
            if token != self._tokens[key]:
                return
            if direction:
                progress = index / steps
            else:
                progress = 1 - index / steps
            colour = _mix(SURFACE, SURFACE_2, progress)
            self._paint(key, colour, False)
            if index < steps:
                self.after(16, lambda: step(0.0, index + 1))

        step()

    def set_active(self, key: str) -> None:
        """Подсвечивает выбранный раздел."""
        from brand.theme import SURFACE, SURFACE_2

        self._active = key
        for name in self.rows:
            active = name == key
            colour = SURFACE_2 if active else SURFACE
            self._tokens[name] += 1
            self._paint(name, colour, active)


class MainApp:
    """Окно BRUT: шапка, боковое меню разделов и общий футер."""

    PAGES = (
        ("clips", "НАРЕЗКА", "YouTube → 9:16"),
        ("stamp", "БАННЕР", "на готовое видео"),
        ("kit", "UI-КИТ", "ассеты интерфейса"),
        ("subs", "ПОДПИСКА", "ключ и срок"),
    )

    def __init__(self, root: tk.Tk) -> None:
        from brand.settings import load_settings, pick
        from brand.theme import ACCENTS, BG, apply_theme

        self.root = root
        self.root.title("BRUT — клипы и UI-кит")
        self._fit_to_screen()

        self.accent_name = pick(load_settings(), "accent", "Фиолет")
        if self.accent_name not in ACCENTS:
            self.accent_name = "Фиолет"
        apply_theme(self.root, self.accent_name)
        self.root._brut_accent = self.accent_name
        self.root.configure(bg=BG)
        self._set_icon()

        self.header = BrandHeader(self.root, self.accent_name, self._change_accent)
        self.header.pack(side="top", fill="x")

        footer = ttk.Frame(self.root, padding=(14, 8, 14, 8))
        footer.pack(side="bottom", fill="x")

        body = ttk.Frame(self.root, padding=(14, 12, 14, 0))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        self.nav = SideNav(
            body, self.PAGES, self._select, ACCENTS[self.accent_name][0]
        )
        self.nav.grid(row=0, column=0, sticky="ns", padx=(0, 12))

        host = ttk.Frame(body)
        host.grid(row=0, column=1, sticky="nsew")
        host.columnconfigure(0, weight=1)
        host.rowconfigure(0, weight=1)

        self.pages = {}
        for key, _title, _hint in self.PAGES:
            frame = ttk.Frame(host)
            frame.grid(row=0, column=0, sticky="nsew")
            self.pages[key] = frame

        self.clips = ClipMakerApp(self.root)
        self.clips.build_ui(
            self._scroll_host(self.pages["clips"]),
            self._scroll_host(self.pages["stamp"]),
            footer,
        )

        from ui_kit_app import KitApp

        self.kit = KitApp(self._scroll_host(self.pages["kit"]))

        from brand import licensing

        self.subscription = SubscriptionPage(
            self._scroll_host(self.pages["subs"]), self._licence_changed
        )
        licence = licensing.current()
        self.clips.set_licence(licence)
        self.clips._append_log(licensing.status_line(licence))

        self._select("clips")

    def _licence_changed(self, info) -> None:
        """Сообщает нарезке о новой лицензии без перезапуска приложения."""
        from brand import licensing

        self.clips.set_licence(info)
        self.clips._append_log(f"Лицензия обновлена: {licensing.status_line(info)}")

    @staticmethod
    def _scroll_host(page):
        """Страница с прокруткой: содержимое не обрежется на малом экране."""
        area = ScrollArea(page)
        area.pack(fill="both", expand=True)
        return area.inner

    def _select(self, key: str) -> None:
        """Показывает раздел с коротким слайдом слева."""
        if getattr(self, "current", None) == key:
            return
        job = getattr(self, "_slide_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
            self._slide_job = None
        previous = getattr(self, "current", None)
        if previous is not None:
            old = self.pages[previous]
            if old.winfo_manager() == "place":
                old.place_forget()
                old.grid(row=0, column=0, sticky="nsew")
        self.current = key
        page = self.pages[key]
        page.tkraise()
        self.nav.set_active(key)
        try:
            self.root.unbind_all("<Control-Return>")
        except Exception:
            pass
        if key == "clips":
            self.clips.bind_hotkey()
        elif key == "kit":
            self.kit.bind_hotkey()
        self._slide_in(page, 0, key)

    def _slide_in(self, page, step: int = 0, key: str = "") -> None:
        """Мягко выводит страницу слева: 18 → 0 px с замедлением."""
        if key and getattr(self, "current", None) != key:
            return
        steps = 9
        progress = step / steps
        offset = int(18 * (1 - progress) ** 2)
        if step == 0:
            page.place(in_=page.master, x=offset, y=0, relwidth=1, relheight=1)
        else:
            if page.winfo_manager() != "place":
                return
            page.place_configure(x=offset)
        if step < steps:
            self._slide_job = page.after(
                12, lambda: self._slide_in(page, step + 1, key)
            )
        else:
            self._slide_job = None
            page.place_forget()
            page.grid(row=0, column=0, sticky="nsew")


    def _change_accent(self, accent: str) -> None:
        """Перекрашивает интерфейс и запоминает выбор акцента."""
        from brand.settings import load_settings, save_settings
        from brand.theme import ACCENTS, apply_theme

        if accent not in ACCENTS:
            return
        self.accent_name = accent
        apply_theme(self.root, accent)
        self.root._brut_accent = accent
        colour = ACCENTS[accent][0]
        self.clips._accent = colour
        try:
            self.clips.log.configure(
                insertbackground=colour, selectbackground=colour,
                highlightcolor=colour,
            )
        except Exception:
            pass
        try:
            self.clips.status_label.configure(foreground=colour)
        except Exception:
            pass
        self.header.set_accent_color(colour)
        self.nav.accent = ACCENTS[accent][0]
        self.nav.set_active(getattr(self, "current", "clips"))
        data = load_settings()
        data["accent"] = accent
        save_settings(data)

    def _fit_to_screen(self) -> None:
        """Подгоняет окно под доступную область экрана."""
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(1180, max(900, screen_w - 60))
        height = min(820, max(600, screen_h - 90))
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(900, 600)
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _set_icon(self) -> None:
        """Ставит иконку BRUT в заголовок окна."""
        from brand.theme import logo_path

        path = logo_path("brut-icon.ico")
        if path is not None:
            try:
                self.root.iconbitmap(default=str(path))
                return
            except tk.TclError:
                pass
        png = logo_path("brut-icon-1024.png")
        if png is None:
            return
        try:
            self._icon_image = tk.PhotoImage(file=str(png))
            self.root.iconphoto(True, self._icon_image)
        except tk.TclError:
            pass


if __name__ == "__main__":
    from launcher import launch_gui as launch_with_setup

    launch_with_setup()