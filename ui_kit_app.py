"""Окно генератора фэнтезийного UI-кита: выбор папки и стиля, сборка PNG."""

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import ui_kit_gen


class KitApp:
    def __init__(self, root) -> None:
        self.root = root
        if isinstance(root, tk.Tk):
            self.root.title("Фэнтези UI-кит")
            self.root.geometry("640x460")
            self.root.minsize(560, 420)
            from brand.theme import BG

            self.root.configure(bg=BG)

        self.events = queue.Queue()
        self.running = False
        saved_dir = ""
        try:
            from brand.settings import load_settings, pick

            saved_dir = pick(load_settings(), "kit_output", "")
        except Exception:
            saved_dir = ""
        self.out_var = tk.StringVar(
            value=saved_dir or str(Path.cwd() / "ui-kit")
        )
        self.style_var = tk.StringVar(value="arch")
        self.status_var = tk.StringVar(value="Готово к сборке")

        self._style()
        self._widgets()
        if isinstance(root, tk.Tk):
            self.bind_hotkey()
        self.root.after(120, self._poll)

    def _style(self) -> None:
        # Тема задаётся один раз в MainApp; здесь только локальный заголовок.
        from brand.theme import BG

        style = ttk.Style(self.root)
        style.configure("KitTitle.TLabel", background=BG,
                        foreground=__import__("brand.theme", fromlist=["TEXT"]).TEXT,
                        font=("Segoe UI", 17, "bold"))

    def _widgets(self) -> None:
        box = ttk.Frame(self.root, padding=(20, 16))
        box.pack(fill="both", expand=True)
        box.columnconfigure(0, weight=1)

        ttk.Label(box, text="Фэнтези UI-кит", style="KitTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            box,
            text="Кнопки, панель и рамка в стиле эльфийской ковки — PNG с прозрачностью",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 14))

        opts = ttk.LabelFrame(box, text="Параметры", padding=12)
        opts.grid(row=2, column=0, sticky="ew")
        opts.columnconfigure(1, weight=1)

        ttk.Label(opts, text="Папка результата").grid(
            row=0, column=0, sticky="w", padx=(0, 10)
        )
        ttk.Entry(opts, textvariable=self.out_var).grid(row=0, column=1, sticky="ew")
        ttk.Button(opts, text="Обзор…", command=self._choose_dir).grid(
            row=0, column=2, padx=(8, 0)
        )

        ttk.Label(opts, text="Стиль углов").grid(
            row=1, column=0, sticky="w", padx=(0, 10), pady=(10, 0)
        )
        styles = ttk.Frame(opts)
        styles.grid(row=1, column=1, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Radiobutton(styles, text="Арки и завитки", value="arch",
                        variable=self.style_var).pack(side="left", padx=(0, 18))
        ttk.Radiobutton(styles, text="Кристаллы", value="crystal",
                        variable=self.style_var).pack(side="left", padx=(0, 18))
        ttk.Radiobutton(styles, text="Рунная ковка", value="rune",
                        variable=self.style_var).pack(side="left")

        ttk.Label(
            box,
            text="Палитра: тёмно-синий #0E1430 · золото #D4AF37 · лаванда #C7B6EE",
            style="Muted.TLabel",
        ).grid(row=3, column=0, sticky="w", pady=(10, 0))

        ttk.Label(box, textvariable=self.status_var).grid(
            row=4, column=0, sticky="w", pady=(14, 6)
        )
        self.log = tk.Text(box, height=9, wrap="word", state="disabled",
                           bg="#1F222A", fg="#F2F5FF", relief="solid",
                           borderwidth=1, padx=9, pady=8, font=("Consolas", 9))
        self.log.grid(row=5, column=0, sticky="nsew")
        box.rowconfigure(5, weight=1)

        row = ttk.Frame(box)
        row.grid(row=6, column=0, sticky="ew", pady=(12, 0))
        row.columnconfigure(0, weight=1)
        ttk.Button(row, text="Открыть папку", command=self._open_folder).grid(
            row=0, column=1, padx=(0, 8)
        )
        ttk.Button(row, text="Копировать журнал", command=self._copy_log).grid(
            row=0, column=2, padx=(0, 12)
        )
        self.button = ttk.Button(row, text="Собрать набор   Ctrl+Enter",
                                 style="Accent.TButton", command=self._start)
        self.button.grid(row=0, column=3, sticky="e")


    def _choose_dir(self) -> None:
        chosen = filedialog.askdirectory(
            title="Куда сохранить набор", parent=self.root
        )
        if chosen:
            self.out_var.set(chosen)

    def _open_folder(self) -> None:
        """Открывает папку результата в системном Проводнике."""
        import os
        import subprocess
        import sys

        target = Path(self.out_var.get().strip() or "ui-kit").expanduser()
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("Не удалось открыть папку", str(exc),
                                 parent=self.root)
            return
        try:
            if sys.platform == "win32":
                os.startfile(str(target))
            elif sys.platform == "darwin":
                subprocess.run(["open", str(target)], check=False)
            else:
                subprocess.run(["xdg-open", str(target)], check=False)
        except OSError as exc:
            messagebox.showerror("Не удалось открыть папку",
                                 f"{target}\n{exc}", parent=self.root)

    def _copy_log(self) -> None:
        """Кладёт текст журнала в буфер обмена."""
        text = self.log.get("1.0", "end").strip()
        if not text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    def _log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text.rstrip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def bind_hotkey(self) -> None:
        """Ctrl+Enter собирает набор, пока открыта эта страница."""
        self.root.bind_all("<Control-Return>", lambda _e: self._start())

    def _start(self) -> None:
        if self.running:
            return
        from brand import licensing

        if not licensing.feature_available(None, "ui_kit"):
            messagebox.showinfo(
                "Подписка PRO",
                licensing.feature_blocked_message("ui_kit"),
                parent=self.root,
            )
            self.status_var.set("UI-кит доступен в подписке PRO")
            return
        target = self.out_var.get().strip()
        if not target:
            messagebox.showerror("Нет папки", "Укажите папку для результата.",
                                 parent=self.root)
            return
        self.running = True
        self.button.configure(state="disabled")
        self.status_var.set("Собираю набор…")
        threading.Thread(target=self._worker,
                         args=(Path(target), self.style_var.get()),
                         daemon=True).start()

    def _worker(self, out_dir: Path, style: str) -> None:
        try:
            self.events.put(("log", f"Папка: {out_dir}"))
            if style == "crystal":
                assets, sheet = ui_kit_gen.build_crystal(out_dir)
            elif style == "rune":
                assets, sheet = ui_kit_gen.build_rune(out_dir)
            else:
                assets, sheet = ui_kit_gen.build(out_dir)
        except Exception as exc:
            self.events.put(("error", str(exc) or repr(exc)))
        else:
            self.events.put(("done", (out_dir, sorted(assets), sheet.size)))

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "log":
                    self._log(str(payload))
                elif kind == "done":
                    out_dir, names, size = payload
                    self.running = False
                    self.button.configure(state="normal")
                    self.status_var.set(f"Готово: {out_dir}")
                    for name in names:
                        self._log(f"  {name}")
                    self._log(f"  превью {size[0]}×{size[1]}")
                    try:
                        from brand.settings import load_settings, save_settings

                        data = load_settings()
                        data["kit_output"] = str(out_dir)
                        save_settings(data)
                    except Exception:
                        pass
                elif kind == "error":
                    self.running = False
                    self.button.configure(state="normal")
                    self.status_var.set("Ошибка сборки")
                    self._log(f"Ошибка: {payload}")
                    messagebox.showerror("Не удалось собрать", str(payload),
                                         parent=self.root)
        except queue.Empty:
            pass
        self.root.after(120, self._poll)


def main() -> None:
    root = tk.Tk()
    KitApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
