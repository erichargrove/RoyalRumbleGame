# PyInstaller spec for Royal Rumble Game. Build with:  python packaging/build.py
#
# One folder (not one file): starts faster and trips antivirus less often.
# The Windows build has no console window (stop it with the Quit button on
# the page; output goes to royalrumble.log next to the data file). The Linux
# build keeps its console, so starting it from a terminal shows where it is
# running.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent

a = Analysis(
    [str(ROOT / "packaging" / "run_royalrumble.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "royalrumble" / "static"), "royalrumble/static"),
           (str(ROOT / "royalrumble" / "data" / "history.json"),
            "royalrumble/data"),
           (str(ROOT / "royalrumble" / "data" / "ranking.json"),
            "royalrumble/data"),
           (str(ROOT / "royalrumble" / "data" / "pool.json"),
            "royalrumble/data")],
    # uvicorn picks its event loop, protocols and lifespan by name at runtime.
    hiddenimports=collect_submodules("uvicorn"),
    excludes=["tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RoyalRumble",
    console=sys.platform != "win32",
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="RoyalRumble", upx=False)
