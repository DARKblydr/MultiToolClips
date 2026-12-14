"""Проверка окружения и запуск GUI в исходном виде или из EXE."""

import importlib
import http.client
import os
import queue
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import webbrowser
import zipfile
import zlib
from pathlib import Path
from urllib.parse import urlsplit
from tkinter import messagebox, ttk
import tkinter as tk

APP_NAME = "YouTubeTikTokClips"
FFMPEG_DOWNLOAD_URL = (
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
)
FFMPEG_INFO_URL = "https://www.gyan.dev/ffmpeg/builds/"
FFMPEG_DOWNLOAD_HOSTS = frozenset(
    {
        "www.gyan.dev",
        "gyan.dev",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)
FFMPEG_ARCHIVE_LIMIT = 500 * 1024 * 1024
FFMPEG_EXPANDED_LIMIT = 1536 * 1024 * 1024
MODEL_NAME = "small"
DEPENDENCIES = (
    "yt-dlp>=2024.10.22",
    "faster-whisper>=1.0.3",
    "Pillow>=10.0.0",
    "numpy>=1.24.0",
)
IMPORT_NAMES = ("yt_dlp", "faster_whisper", "PIL", "numpy")
_DLL_DIRECTORY_HANDLES = []


def _app_data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return base / APP_NAME


def _missing_dependencies():
    missing = []
    for module_name in IMPORT_NAMES:
        try:
            importlib.import_module(module_name)
        except Exception:
            missing.append(module_name)
    return missing


def _python_pip_command():
    py_launcher = shutil.which("py") if sys.platform == "win32" else None
    if py_launcher:
        version = f"{sys.version_info.major}.{sys.version_info.minor}"
        return [py_launcher, f"-{version}", "-m", "pip"]
    if not getattr(sys, "frozen", False):
        return [sys.executable, "-m", "pip"]
    return None


def _install_dependencies(target: Path) -> None:
    command = _python_pip_command()
    if not command:
        raise RuntimeError(
            "Для установки недостающих Python-пакетов нужен Python 3 и "
            "команда py. Установите Python с python.org, включите Python "
            "Launcher и перезапустите приложение."
        )
    target.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        command
        + [
            "--disable-pip-version-check",
            "--index-url",
            "https://pypi.org/simple",
            "--only-binary=:all:",
            "install",
            "--upgrade",
            "--target",
            str(target),
            *DEPENDENCIES,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        shell=False,
    )
    _add_dependency_path(target)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(
            "Не удалось установить Python-зависимости."
            + (f"\n\n{detail}" if detail else "")
        )
    missing = _missing_dependencies()
    if missing:
        raise RuntimeError(
            "Установка завершилась, но не удалось загрузить модули: "
            + ", ".join(missing)
        )


def _add_dependency_path(target: Path) -> None:
    if not target.is_dir():
        return
    target_text = str(target)
    if target_text not in sys.path:
        sys.path.insert(0, target_text)
    if hasattr(os, "add_dll_directory"):
        for directory in (target, *target.iterdir()):
            if directory.is_dir():
                try:
                    _DLL_DIRECTORY_HANDLES.append(
                        os.add_dll_directory(str(directory))
                    )
                except OSError:
                    continue


def _ffmpeg_directory() -> Path:
    return _app_data_dir() / "ffmpeg" / "bin"


def _check_ffmpeg_pair(ffmpeg: Path, ffprobe: Path) -> str | None:
    for binary in (ffmpeg, ffprobe):
        try:
            result = subprocess.run(
                [str(binary), "-version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=15,
                shell=False,
            )
        except subprocess.TimeoutExpired:
            return f"PATH/запуск: {binary.name} не ответил за 15 секунд."
        except OSError as exc:
            return f"PATH/запуск: не удалось запустить {binary}: {exc}"
        if result.returncode:
            output = (result.stderr or result.stdout).strip()
            detail = f"\n{output}" if output else ""
            return (
                f"PATH/запуск: {binary.name} завершился с кодом "
                f"{result.returncode}.{detail}"
            )
    return ""


def _ffmpeg_problem() -> str | None:
    bin_dir = _ffmpeg_directory()
    if (bin_dir / "ffmpeg.exe").is_file() and (bin_dir / "ffprobe.exe").is_file():
        os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    missing = [
        name
        for name, path in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe))
        if not path
    ]
    if missing:
        return (
            "PATH: не найдены "
            + " и ".join(missing)
            + ". Проверьте, что папка bin с обоими файлами добавлена в PATH."
        )
    return _check_ffmpeg_pair(Path(ffmpeg), Path(ffprobe)) or None


def _find_ffmpeg() -> bool:
    return _ffmpeg_problem() is None


def _validate_ffmpeg_url(url: str) -> None:
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise RuntimeError(f"URL FFmpeg некорректен: {exc}") from exc
    if (
        parsed.scheme.lower() != "https"
        or parsed.hostname not in FFMPEG_DOWNLOAD_HOSTS
        or parsed.username
        or parsed.password
    ):
        host = parsed.hostname or "неизвестный адрес"
        raise RuntimeError(
            f"URL/перенаправление: отклонён небезопасный адрес {host}. "
            "Разрешены только HTTPS-ссылки Gyan.dev и официальные домены "
            "GitHub Releases."
        )


def _network_error(exc: urllib.error.URLError) -> str:
    reason = exc.reason
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return (
            "Сеть: превышено время ожидания ответа от Gyan.dev. "
            "Проверьте интернет или повторите попытку позже."
        )
    detail = str(reason or exc)
    if isinstance(reason, ssl.SSLError):
        return (
            f"TLS: защищённое соединение с сервером FFmpeg не удалось ({detail}). "
            "Проверьте дату/сертификаты Windows и настройки прокси."
        )
    return (
        "Сеть/DNS/TLS: не удалось подключиться к Gyan.dev "
        f"({detail}). Проверьте интернет, прокси, DNS и настройки TLS."
    )


def _download_ffmpeg() -> None:
    if sys.platform != "win32":
        raise RuntimeError(
            "Автоматическая загрузка portable FFmpeg предусмотрена только для "
            "Windows. Установите ffmpeg и ffprobe пакетным менеджером системы."
        )

    app_dir = _app_data_dir()
    app_dir.mkdir(parents=True, exist_ok=True)
    archive_path = None
    extract_dir = None
    install_staging = None
    try:
        extract_dir = Path(tempfile.mkdtemp(prefix="ffmpeg_extract_", dir=app_dir))
        with tempfile.NamedTemporaryFile(
            prefix="ffmpeg_", suffix=".zip", dir=app_dir, delete=False
        ) as archive:
            archive_path = Path(archive.name)
            request = urllib.request.Request(
                FFMPEG_DOWNLOAD_URL,
                headers={"User-Agent": "YTShortsClipMaker/1.0"},
            )
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    _validate_ffmpeg_url(response.geturl())
                    content_length = response.headers.get("Content-Length")
                    if content_length:
                        try:
                            if int(content_length) > FFMPEG_ARCHIVE_LIMIT:
                                raise RuntimeError(
                                    "HTTP: сервер сообщил, что архив FFmpeg "
                                    "больше допустимого лимита 500 МБ."
                                )
                        except ValueError:
                            pass
                    total = 0
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > FFMPEG_ARCHIVE_LIMIT:
                            raise RuntimeError(
                                "HTTP: архив FFmpeg превысил допустимый лимит 500 МБ."
                            )
                        archive.write(chunk)
            except urllib.error.HTTPError as exc:
                raise RuntimeError(
                    f"HTTP: сервер FFmpeg вернул {exc.code} ({exc.reason}). "
                    "Повторите попытку позже или откройте страницу загрузок "
                    f"в браузере: {FFMPEG_INFO_URL}"
                ) from exc
            except urllib.error.URLError as exc:
                raise RuntimeError(_network_error(exc)) from exc
            except ssl.SSLError as exc:
                raise RuntimeError(
                    f"TLS: не удалось установить защищённое соединение с сервером "
                    f"FFmpeg ({exc}). Проверьте дату/сертификаты Windows и "
                    "настройки прокси."
                ) from exc
            except (TimeoutError, socket.timeout) as exc:
                raise RuntimeError(
                    "Сеть: соединение с сервером FFmpeg прервалось по тайм-ауту. "
                    "Проверьте интернет или повторите попытку позже."
                ) from exc
            except http.client.HTTPException as exc:
                raise RuntimeError(
                    f"HTTP: ответ сервера FFmpeg оборвался или повреждён: {exc}. "
                    "Повторите загрузку или воспользуйтесь ручной установкой."
                ) from exc
            if total == 0:
                raise RuntimeError(
                    "HTTP: сервер вернул пустой файл вместо ZIP-архива FFmpeg."
                )

        target_root = extract_dir.resolve()
        try:
            bundle = zipfile.ZipFile(archive_path)
        except (zipfile.BadZipFile, OSError, zipfile.LargeZipFile) as exc:
            raise RuntimeError(
                "ZIP: полученный файл не является корректным ZIP-архивом. "
                "Возможно, сервер вернул страницу ошибки; повторите загрузку."
            ) from exc
        with bundle:
            uncompressed_size = 0
            for entry in bundle.infolist():
                uncompressed_size += entry.file_size
                if uncompressed_size > FFMPEG_EXPANDED_LIMIT:
                    raise RuntimeError(
                        "ZIP: распакованный архив FFmpeg превышает лимит 1,5 ГБ."
                    )
                target = (extract_dir / entry.filename).resolve()
                if target != target_root and target_root not in target.parents:
                    raise RuntimeError(
                        f"ZIP: найден недопустимый путь в архиве: {entry.filename}"
                    )
            try:
                corrupt_entry = bundle.testzip()
            except (
                EOFError,
                OSError,
                RuntimeError,
                ValueError,
                zipfile.BadZipFile,
                zlib.error,
            ) as exc:
                raise RuntimeError(
                    f"ZIP: не удалось проверить целостность архива: {exc}"
                ) from exc
            if corrupt_entry:
                raise RuntimeError(
                    f"ZIP: архив повреждён (ошибка CRC: {corrupt_entry})."
                )
            try:
                bundle.extractall(extract_dir)
            except (
                EOFError,
                OSError,
                RuntimeError,
                ValueError,
                zipfile.BadZipFile,
                zlib.error,
            ) as exc:
                raise RuntimeError(
                    f"Распаковка: не удалось извлечь архив в {extract_dir}: {exc}"
                ) from exc

        binaries = list(extract_dir.glob("*/bin/ffmpeg.exe"))
        if not binaries:
            raise RuntimeError(
                "ZIP: в архиве не найдена ожидаемая папка */bin/ffmpeg.exe."
            )
        source_bin = binaries[0].parent
        if not (source_bin / "ffprobe.exe").is_file():
            raise RuntimeError("ZIP: в папке bin отсутствует ffprobe.exe.")
        install_bin = _ffmpeg_directory()
        install_bin.parent.mkdir(parents=True, exist_ok=True)
        install_staging = Path(
            tempfile.mkdtemp(prefix="ffmpeg_install_", dir=install_bin.parent)
        )
        staged_bin = install_staging / "bin"
        try:
            shutil.copytree(source_bin, staged_bin)
        except (OSError, shutil.Error) as exc:
            raise RuntimeError(
                f"Распаковка/установка: не удалось скопировать FFmpeg "
                f"в {staged_bin}: {exc}"
            ) from exc
        problem = _check_ffmpeg_pair(
            staged_bin / "ffmpeg.exe", staged_bin / "ffprobe.exe"
        )
        if problem:
            raise RuntimeError(
                f"PATH/запуск: распакованные файлы FFmpeg не запускаются.\n{problem}"
            )

        backup_bin = install_staging / "previous"
        if install_bin.exists():
            try:
                install_bin.rename(backup_bin)
            except OSError as exc:
                raise RuntimeError(
                    f"PATH/права: не удалось заменить старую установку "
                    f"{install_bin}: {exc}"
                ) from exc
        try:
            staged_bin.rename(install_bin)
        except OSError as exc:
            if backup_bin.exists():
                try:
                    backup_bin.rename(install_bin)
                except OSError as restore_exc:
                    raise RuntimeError(
                        "PATH/права: установка не удалась, и не удалось "
                        f"восстановить прежнюю версию ({restore_exc})."
                    ) from exc
            raise RuntimeError(
                f"PATH/права: не удалось установить FFmpeg в {install_bin}: {exc}"
            ) from exc
        if backup_bin.exists():
            shutil.rmtree(backup_bin, ignore_errors=True)
        os.environ["PATH"] = str(install_bin) + os.pathsep + os.environ.get("PATH", "")
        problem = _ffmpeg_problem()
        if problem:
            raise RuntimeError(
                f"PATH/запуск: FFmpeg установлен в {install_bin}, но проверка "
                f"не пройдена.\n{problem}"
            )
    except PermissionError as exc:
        raise RuntimeError(
            "Права доступа: Windows запретил запись в папку данных приложения "
            f"({app_dir}). Проверьте права пользователя и свободное место.\n{exc}"
        ) from exc
    except OSError as exc:
        raise RuntimeError(
            f"Файловая система: ошибка загрузки или установки FFmpeg: {exc}. "
            "Проверьте свободное место и права на папку данных приложения."
        ) from exc
    finally:
        if archive_path and archive_path.exists():
            try:
                archive_path.unlink()
            except OSError:
                pass
        if extract_dir:
            shutil.rmtree(extract_dir, ignore_errors=True)
        if install_staging:
            shutil.rmtree(install_staging, ignore_errors=True)


def _model_cache_exists(model_name: str) -> bool:
    cache = Path(
        os.environ.get(
            "HF_HUB_CACHE",
            os.environ.get(
                "HUGGINGFACE_HUB_CACHE",
                Path(
                    os.environ.get(
                        "HF_HOME",
                        Path.home() / ".cache" / "huggingface",
                    )
                )
                / "hub",
            ),
        )
    )
    model_dir = cache / f"models--Systran--faster-whisper-{model_name}"
    snapshots = model_dir / "snapshots"
    return snapshots.is_dir() and any(snapshots.iterdir())


def _download_model(model_name: str) -> None:
    from faster_whisper import WhisperModel

    WhisperModel(model_name, device="cpu", compute_type="int8")


def _run_with_progress(root: tk.Tk, title: str, action) -> None:
    window = tk.Toplevel(root)
    window.title(title)
    window.transient(root)
    window.resizable(False, False)
    window.protocol("WM_DELETE_WINDOW", lambda: None)
    frame = ttk.Frame(window, padding=18)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=title, font=("Segoe UI", 10, "bold")).pack(anchor="w")
    ttk.Label(
        frame,
        text="Это может занять несколько минут. Не закрывайте приложение.",
        wraplength=420,
    ).pack(anchor="w", pady=(6, 12))
    progress = ttk.Progressbar(frame, mode="indeterminate", length=420)
    progress.pack(fill="x")
    progress.start(12)
    events = queue.Queue()

    def worker():
        try:
            action()
        except Exception as exc:
            events.put(exc)
        else:
            events.put(None)

    threading.Thread(target=worker, name="startup-setup", daemon=True).start()
    window.update_idletasks()
    window.grab_set()
    result = {"error": None}

    def poll():
        try:
            result["error"] = events.get_nowait()
        except queue.Empty:
            window.after(100, poll)
            return
        progress.stop()
        window.grab_release()
        window.destroy()

    window.after(100, poll)
    root.wait_window(window)
    if result["error"] is not None:
        raise result["error"]


def _configure_environment(root: tk.Tk) -> bool:
    app_dir = _app_data_dir()
    dependency_target = app_dir / "python-packages"
    _add_dependency_path(dependency_target)

    missing = _missing_dependencies()
    if missing:
        details = ", ".join(missing)
        if not messagebox.askyesno(
            "Нужны Python-зависимости",
            "Для работы не найдены модули:\n"
            f"{details}\n\n"
            "Установить пакеты в папку приложения? Будет запущена команда "
            "py -3 -m pip install --target … с фиксированным списком "
            "зависимостей; системные пакеты Python изменяться не будут.",
            parent=root,
        ):
            return False
        try:
            _run_with_progress(
                root,
                "Установка Python-зависимостей",
                lambda: _install_dependencies(dependency_target),
            )
        except Exception as exc:
            messagebox.showerror("Ошибка установки", str(exc), parent=root)
            return False

    ffmpeg_problem = _ffmpeg_problem()
    if ffmpeg_problem:
        install = messagebox.askyesno(
            "Не найден FFmpeg",
            "FFmpeg/ffprobe не найдены или не запускаются.\n\n"
            f"Диагностика: {ffmpeg_problem}\n\nСкачать portable FFmpeg Essentials "
            "с gyan.dev и установить в папку данных пользователя?\n\n"
            "Загрузка выполняется по HTTPS; архив проверяется на выход за "
            "папку распаковки и запускается из временной папки перед заменой.",
            parent=root,
        )
        if install:
            try:
                _run_with_progress(
                    root,
                    "Загрузка portable FFmpeg",
                    _download_ffmpeg,
                )
            except Exception as exc:
                messagebox.showerror(
                    "Ошибка установки FFmpeg",
                    f"{exc}\n\nМожно повторить попытку позже или вручную "
                    "установить FFmpeg и добавить папку bin с ffmpeg.exe и "
                    f"ffprobe.exe в PATH.\n\nСтраница загрузок: {FFMPEG_INFO_URL}",
                    parent=root,
                )
                webbrowser.open(FFMPEG_INFO_URL)
                return False
        else:
            webbrowser.open(FFMPEG_INFO_URL)
            if not messagebox.askyesno(
                "Установите FFmpeg",
                "Открыл страницу установки. Добавьте папку bin с ffmpeg.exe "
                "и ffprobe.exe в PATH, затем выберите «Да» для повторной "
                "проверки или «Нет» для выхода.",
                parent=root,
            ):
                return False
            ffmpeg_problem = _ffmpeg_problem()
            if ffmpeg_problem:
                messagebox.showerror(
                    "FFmpeg всё ещё не найден",
                    f"{ffmpeg_problem}\n\nПроверьте PATH и перезапустите приложение.",
                    parent=root,
                )
                return False

    if not _model_cache_exists(MODEL_NAME):
        download_now = messagebox.askyesno(
            "Модель Whisper не загружена",
            "Модель faster-whisper «small» не найдена в локальном кэше. "
            "Скачать её сейчас? Требуется интернет; размер модели может "
            "быть значительным. При отказе загрузка начнётся при первом "
            "распознавании видео.",
            parent=root,
        )
        if download_now:
            try:
                _run_with_progress(
                    root,
                    "Загрузка модели Whisper",
                    lambda: _download_model(MODEL_NAME),
                )
            except Exception as exc:
                messagebox.showerror(
                    "Не удалось загрузить модель",
                    f"{exc}\n\nМожно повторить загрузку при следующем запуске.",
                    parent=root,
                )
                return False
    return True


def launch_gui() -> None:
    """Проверяет зависимости и затем открывает основное окно."""
    root = tk.Tk()
    root.withdraw()
    try:
        ready = _configure_environment(root)
    except Exception as exc:
        messagebox.showerror("Ошибка запуска", str(exc), parent=root)
        ready = False
    if ready:
        root.deiconify()
        from gui import MainApp

        MainApp(root)
        root.mainloop()
    else:
        root.destroy()


if __name__ == "__main__":
    launch_gui()
