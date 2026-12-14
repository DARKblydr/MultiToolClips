# -*- mode: python ; coding: utf-8 -*-
"""Сборка GUI-генератора фэнтезийного UI-кита в один EXE."""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("PIL")

a = Analysis(
    ["ui_kit_app.py"],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["numpy", "yt_dlp", "faster_whisper", "ctranslate2", "av",
              "onnxruntime", "torch", "scipy", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="FantasyUIKit",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    icon=None,
)
