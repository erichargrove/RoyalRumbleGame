"""Build Royal Rumble Game for this computer's OS and pack it for download.

    python packaging/build.py            # build, smoke test, archive
    python packaging/build.py --no-test  # skip the smoke test

Needs PyInstaller (pip install -e ".[package]"). PyInstaller can't build for
another OS, so run this on Windows and on Linux (CI does both:
.github/workflows/build.yml). Output: dist/RoyalRumble/ and an archive named
RoyalRumble-<version>-<os>-<arch>.zip (Windows) or .tar.gz (Linux) in dist/.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT))

from royalrumble import __version__  # noqa: E402

AUDIO = {".mp3", ".ogg", ".wav", ".m4a", ".aac", ".flac", ".opus"}


def os_name():
    return "windows" if sys.platform == "win32" else "linux"


def arch():
    m = platform.machine().lower()
    return {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(m, m)


def executable():
    """The built program to run."""
    return DIST / "RoyalRumble" / ("RoyalRumble.exe" if sys.platform == "win32"
                                   else "RoyalRumble")


def archive():
    name = f"RoyalRumble-{__version__}-{os_name()}-{arch()}"
    if sys.platform == "win32":
        return Path(shutil.make_archive(str(DIST / name), "zip", DIST, "RoyalRumble"))
    # tar.gz keeps the executable bit (zip may not).
    out = DIST / f"{name}.tar.gz"
    with tarfile.open(out, "w:gz") as tar:
        tar.add(DIST / "RoyalRumble", arcname="RoyalRumble")
    return out


def check_no_sounds(root=None):
    """User-supplied audio is never bundled: stop if there is an audio file,
    or anything named "sounds", in the built program. A link counts by its
    own name and by the name of what it points to."""
    found = []
    for folder, dirs, files in os.walk(root or DIST / "RoyalRumble"):
        for name in dirs + files:
            path = Path(folder, name)
            names = [path]
            if path.is_symlink():
                names.append(Path(os.path.realpath(path)))
            if any(p.suffix.lower() in AUDIO or p.name.lower() == "sounds"
                   for p in names):
                found.append(str(path))
    if found:
        raise SystemExit(f"The build contains user-supplied audio: {found}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-test", action="store_true",
                        help="don't run the smoke test on the build")
    args = parser.parse_args(argv)
    if sys.platform not in ("win32", "linux"):
        parser.error("only Windows and Linux builds are supported")

    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm",
                    "--clean", "--distpath", str(DIST),
                    "--workpath", str(ROOT / "build" / "pyinstaller"),
                    str(ROOT / "packaging" / "royalrumble.spec")],
                   check=True, cwd=ROOT)
    check_no_sounds()
    if not args.no_test:
        subprocess.run([sys.executable, str(ROOT / "packaging" / "smoke_test.py"),
                        str(executable())], check=True)
    out = archive()
    print(f"Built {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
