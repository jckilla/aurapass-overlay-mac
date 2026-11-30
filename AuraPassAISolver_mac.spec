# -*- mode: python ; coding: utf-8 -*-
import os

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter', 'unittest', 'pydoc',
        'PyQt6.QtNetwork', 'PyQt6.QtQml', 'PyQt6.QtQuick',
        'PyQt6.QtMultimedia', 'PyQt6.QtWebEngineCore', 'PyQt6.QtSql', 'PyQt6.QtTest'
    ],
    noarchive=False,
    optimize=0,
)

DROP_BINARIES = (
    'qtnetwork', 'qtpdf', 'qtsvg', 'qtopengl', 'qtdbus',
    'libqoffscreen', 'libqminimal', 'libqwebp', 'libqtiff',
    'libqicns', 'libqsvgicon', 'libqtuiotouchplugin',
    'libqpdf', 'libqsvg', 'libqtga', 'libqwbmp', 'libqgif',
    '_avif', '_webp'
)
a.binaries = [b for b in a.binaries if not any(d in b[0].lower() for d in DROP_BINARIES)]
a.datas = [d for d in a.datas if 'translations' not in d[0].lower()]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='AuraPassAISolver',
    debug=False,
    bootloader_ignore_signals=False,
    strip=True,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=True,
    upx=False,
    name='AuraPassAISolver',
)

icon_path = 'AuraPass.icns' if os.path.exists('AuraPass.icns') else None

app = BUNDLE(
    coll,
    name='AuraPass AI.app',
    icon=icon_path,
    bundle_identifier='com.aurapassoverlay.app',
    info_plist={
        'CFBundleDisplayName': 'AuraPass AI',
        'CFBundleName': 'AuraPass AI',
        'CFBundleShortVersionString': '1.1.0',
        'CFBundleVersion': '1.1.0',
        'NSHighResolutionCapable': True,
        'LSMinimumSystemVersion': '12.0',
        'NSScreenCaptureUsageDescription': 'AuraPass AI needs Screen Recording permission to read the exam question inside the frame.',
        'NSAppleEventsUsageDescription': 'AuraPass AI needs Accessibility permission for the Option + S global hotkey.',
    },
)
