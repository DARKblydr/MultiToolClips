# PyInstaller builds a one-file Windows executable. FFmpeg and Whisper model
# are intentionally provisioned on first launch, not embedded in this EXE.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, copy_metadata

project = Path(SPECPATH)
datas = [
    (str(project / "README.md"), "."),
    (str(project / "requirements.txt"), "."),
]
binaries = []
hiddenimports = [
    "launcher",
    "gui",
    "main",
    "cutter",
    "downloader",
    "transcriber",
    "overlay",
    "background",
    "ctranslate2",
    "av",
]

for package in (
    "faster_whisper",
    "yt_dlp",
    "PIL",
    "numpy",
    "ctranslate2",
    "av",
    "huggingface_hub",
    "tokenizers",
):
    package_datas, package_binaries, package_hiddenimports = collect_all(package)
    datas.extend(package_datas)
    binaries.extend(package_binaries)
    hiddenimports.extend(package_hiddenimports)

for distribution in (
    "faster-whisper",
    "yt-dlp",
    "Pillow",
    "numpy",
    "ctranslate2",
    "av",
    "huggingface-hub",
    "tokenizers",
):
    datas.extend(copy_metadata(distribution, recursive=True))

analysis = Analysis(
    [str(project / "launcher.py")],
    pathex=[str(project)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter.test"],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="YTShortsClipMaker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
