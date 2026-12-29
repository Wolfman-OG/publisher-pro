# PyInstaller recipe for PublisherPro.exe: the desktop app.
#   pyinstaller --noconfirm --distpath dist/windows installer/windows/client.spec
import sys

from PyInstaller.utils.hooks import collect_submodules

sys.path.insert(0, SPECPATH)  # noqa: F821
from common import ROOT, package_files  # noqa: E402

hidden = collect_submodules("client") + collect_submodules("shared") + [
                                                                       "PySide6.QtPrintSupport", "PySide6.QtSvg",
                                                                       "server.licensing.ed25519", "server.licensing.keys"]
if sys.platform == "win32":  # QuickBooks Desktop connection (Stage 5)
    hidden += ["win32com", "win32com.client", "pythoncom", "pywintypes"]

a = Analysis([str(ROOT / "installer" / "windows" / "entry_client.py")], pathex=[str(ROOT)],
             datas=package_files("client", "shared") + [(str(ROOT / "server" / "__init__.py"), "server")],
             hiddenimports=hidden,
             excludes=["tkinter", "pytest", "uvicorn", "sqlalchemy", "alembic", "psycopg", "fastapi"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PublisherPro", console=False,
          icon=str(ROOT / "installer" / "windows" / "publisher-pro.ico") if sys.platform == "win32" else None)
coll = COLLECT(exe, a.binaries, a.datas, name="client")
