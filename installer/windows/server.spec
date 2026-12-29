# PyInstaller recipe for publisher-pro-server.exe: the API server, which also does the
# Windows install steps (install-windows / uninstall-windows).
#   pyinstaller --noconfirm --distpath dist/windows installer/windows/server.spec
import sys

from PyInstaller.utils.hooks import collect_submodules

sys.path.insert(0, SPECPATH)  # noqa: F821
from common import ROOT, package_files  # noqa: E402

hidden = (collect_submodules("server") + collect_submodules("shared") + collect_submodules("uvicorn")
          + collect_submodules("alembic") + collect_submodules("psycopg") + collect_submodules("reportlab")
          + ["psycopg_binary", "sqlalchemy.dialects.postgresql.psycopg", "argon2", "pdfplumber", "openpyxl",
             "logging.config", "email.mime.multipart", "email.mime.text"])

a = Analysis([str(ROOT / "installer" / "windows" / "entry_server.py")], pathex=[str(ROOT)],
             datas=package_files("server", "shared"), hiddenimports=hidden,
             excludes=["PySide6", "tkinter", "pytest"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="publisher-pro-server", console=True,
          icon=str(ROOT / "installer" / "windows" / "publisher-pro.ico") if sys.platform == "win32" else None)
coll = COLLECT(exe, a.binaries, a.datas, name="server")
