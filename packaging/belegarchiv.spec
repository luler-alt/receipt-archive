# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: onedir build of Belegarchiv (GUI + console CLI) for Windows.

Build with ``packaging\\build.ps1`` (output goes to the dev folder, never into
the product folder)::

    python -m PyInstaller --noconfirm --clean --distpath <dev>\\dist --workpath <dev>\\build packaging\\belegarchiv.spec

Result ``<dist>\\Belegarchiv\\``:

* ``Belegarchiv.exe``      windowed desktop application (icon, version info)
* ``belegarchiv-cli.exe``  console program: the CLI and ``--selftest``
* ``_internal\\``          Python, Qt, libraries, icon asset, user manual (``docs\\``)
  and (Phase 6) the Prüfpaket scripts ``belegarchiv\\auditkit\\pruefen.ps1`` / ``pruefen.py``

Included explicitly: Windows OCR projections (``winrt.*``), pypdfium2 (pdfium.dll
via the contrib hook), pillow-heif (libheif), cryptography, opentimestamps,
tzdata, the Qt platform/style/image-format plugins and the German Qt
translation. Excluded to keep the size reasonable: QML/Quick, PDF, WebEngine,
3D, Multimedia, software OpenGL, TLS/network-information plugins (only a local
pipe is used for the single-instance hand-over), the Direct2D/minimal platform
plugins (``qwindows`` and ``qoffscreen`` for the self-test remain), Pillow's
AVIF codec and all other Qt translations.
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

PACKAGING = Path(SPECPATH)  # noqa: F821 - defined by PyInstaller
PRODUCT = PACKAGING.parent
SRC = PRODUCT / "src"
DOCS = PRODUCT / "docs"
sys.path.insert(0, str(SRC))
from belegarchiv import __version__  # noqa: E402

ICON = SRC / "belegarchiv" / "gui" / "assets" / "belegarchiv.ico"

hiddenimports = [
    # Imported inside a function in ocr.py; listed so they are never missed.
    "winrt.windows.globalization",
    "winrt.windows.graphics.imaging",
    "winrt.windows.media.ocr",
    "winrt.windows.storage.streams",
    "winrt.windows.foundation",
    "winrt.windows.foundation.collections",
    "pillow_heif",
]

datas = [
    (str(ICON), "belegarchiv/gui/assets"),
    (str(DOCS / "Benutzerhandbuch.md"), "docs"),
    (str(DOCS / "Pruefanleitung.md"), "docs"),
    (str(DOCS / "Architektur.md"), "docs"),
    # 1.0: the procedure documentation (template) and the validation record, linked from the manual
    (str(DOCS / "Verfahrensdokumentation.md"), "docs"),
    (str(DOCS / "Testprotokoll.md"), "docs"),
    (str(DOCS / "bilder"), "docs/bilder"),
    # Phase 6: stand-alone check scripts copied into every Prüfpaket (export.py).
    (str(SRC / "belegarchiv" / "auditkit" / "pruefen.ps1"), "belegarchiv/auditkit"),
    (str(SRC / "belegarchiv" / "auditkit" / "pruefen.py"), "belegarchiv/auditkit"),
]
datas += collect_data_files("tzdata")
binaries = collect_dynamic_libs("pillow_heif")

excludes = [
    "tkinter",
    "unittest",
    "pydoc",
    "pytest",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.Qt3DCore",
    "PySide6.QtMultimedia",
    "PySide6.QtCharts",
    "PySide6.QtDesigner",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtXml",
    "PySide6.QtConcurrent",
    "PySide6.QtDBus",
    # Pillow's AVIF codec (7.5 MB): receipts are never AVIF (not an accepted format).
    "PIL._avif",
    "PIL.AvifImagePlugin",
]

# Qt files that may still be pulled in by plugins/hooks but are never used.
_DROP = (
    "qt6qml", "qt6quick", "qt6pdf", "qt6virtualkeyboard", "qt6opengl", "opengl32sw", "qt6designer",
    "plugins\\qmltooling", "plugins/qmltooling", "plugins\\tls", "plugins/tls",
    "plugins\\networkinformation", "plugins/networkinformation", "qpdf.dll", "plugins\\platforminputcontexts",
    "plugins/platforminputcontexts", "plugins\\sqldrivers", "plugins/sqldrivers",
    "qdirect2d.dll", "qminimal.dll",
)  # fmt: skip


def _keep(entry) -> bool:
    name = entry[0].lower()
    if any(part in name for part in _DROP):
        return False
    if "translations" in name and name.endswith(".qm"):
        # Only Qt's own German texts (standard buttons, file dialog).
        return Path(name).name in ("qtbase_de.qm", "qt_de.qm")
    return True


a = Analysis(  # noqa: F821
    [str(PACKAGING / "belegarchiv_entry.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
a.binaries = [b for b in a.binaries if _keep(b)]
a.datas = [d for d in a.datas if _keep(d)]
pyz = PYZ(a.pure)  # noqa: F821

_numbers = tuple(int(p) for p in __version__.split(".")[:3]) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_numbers, prodvers=_numbers),
    kids=[
        StringFileInfo([
            StringTable("080704B0", [  # German (Switzerland), Unicode
                StringStruct("CompanyName", "Belegarchiv"),
                StringStruct("FileDescription", "Belegarchiv – GeBüV-konformes Belegarchiv"),
                StringStruct("FileVersion", __version__),
                StringStruct("InternalName", "Belegarchiv"),
                StringStruct("OriginalFilename", "Belegarchiv.exe"),
                StringStruct("ProductName", "Belegarchiv"),
                StringStruct("ProductVersion", __version__),
            ])
        ]),
        VarFileInfo([VarStruct("Translation", [0x0807, 1200])]),
    ],
)  # fmt: skip

gui_exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Belegarchiv",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ICON),
    version=version_info,
)
cli_exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="belegarchiv-cli",
    debug=False,
    strip=False,
    upx=False,
    console=True,
    icon=str(ICON),
    version=version_info,
)
coll = COLLECT(  # noqa: F821
    gui_exe,
    cli_exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Belegarchiv",
)
