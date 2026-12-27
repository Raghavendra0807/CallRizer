# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification file for Callrizer Backend standalone packaging (one-folder mode)."""

import os
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, collect_dynamic_libs

block_cipher = None

# Ensure the backend directory is in the sys.path
backend_dir = os.path.abspath(SPECPATH)
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

# 1. Collect package datas (e.g. Silero VAD assets inside faster_whisper)
datas = []
datas += collect_data_files("faster_whisper")
datas += collect_data_files("onnxruntime")

# 2. Collect native dynamic link libraries (DLLs)
binaries = []
binaries += collect_dynamic_libs("ctranslate2")
binaries += collect_dynamic_libs("onnxruntime")
binaries += collect_dynamic_libs("sherpa_onnx")

# 3. Collect hidden imports
hiddenimports = [
    "_cffi_backend",
    "cffi",
    "soundcard",
    "scipy",
    "scipy.signal",
    "numpy",
    "huggingface_hub",
    "websockets",
    "websockets.legacy",
    "websockets.legacy.server",
    "websockets.legacy.client",
]
hiddenimports += collect_submodules("uvicorn")
hiddenimports += collect_submodules("fastapi")
hiddenimports += collect_submodules("pydantic")
hiddenimports += collect_submodules("pydantic_settings")
hiddenimports += collect_submodules("faster_whisper")
hiddenimports += collect_submodules("ctranslate2")
hiddenimports += collect_submodules("onnxruntime")
hiddenimports += collect_submodules("soundcard")
hiddenimports += collect_submodules("app")

hiddenimports += collect_submodules("dotenv")

# 4. Exclude test frameworks, development tools, and GUI libraries
excludes = [
    "pytest",
    "pytest_asyncio",
    "tkinter",
    "matplotlib",
    "PIL",
    "IPython",
    "notebook",
]

a = Analysis(
    ["run.py"],
    pathex=[backend_dir],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="callrizer-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="callrizer-backend",
)
