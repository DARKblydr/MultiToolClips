# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, copy_metadata

project = Path(SPECPATH)
datas = [
    (str(project / "README.md"), "."),
    (str(project / "requirements.txt"), "."),
    (str(project / "brand"), "brand"),
]
binaries = []
hiddenimports = [
    "launcher", "gui", "main", "cutter", "downloader", "transcriber",
    "overlay", "background", "ui_kit_app", "ui_kit_gen",
    "brand.theme", "brand.licensing", "brand.pubkey",
    "brand.activation", "brand.guard",
    "ctranslate2", "av", "cryptography",
]

for package in ("faster_whisper", "yt_dlp", "PIL", "numpy", "ctranslate2",
                "av", "huggingface_hub", "tokenizers", "cryptography"):
    d, b, h = collect_all(package)
    datas.extend(d); binaries.extend(b); hiddenimports.extend(h)

for distribution in ("faster-whisper", "yt-dlp", "Pillow", "numpy",
                     "ctranslate2", "av", "huggingface-hub", "tokenizers"):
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
    excludes=["pytest", "tkinter.test", "PIL.ImageQt", "PIL.ImageShow",
              "numpy.f2py", "numpy.tests", "huggingface_hub.commands"],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="MultiToolClips",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(project / "brand" / "brut-icon.ico"),
)
