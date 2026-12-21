"""The JSON data file, with the same safety rules as SaltyBet.

- Saves are atomic: the JSON goes to a uniquely named temp file next to the
  data file, is fsynced, then moved over it with ``os.replace``. The
  previous file is kept as ``<file>.bak``.
- A data file that can't be read or fails validation is copied to
  ``<file>.corrupt-<timestamp>`` and saving is refused until the user
  chooses to start over, so a bad load never overwrites real data.
  Starting over is only offered once that copy exists.
- A symlinked data file is written through: the file it points to is
  replaced and the link is kept. An existing file keeps its permissions; a
  new one gets what the umask allows.
- ``<file>.lock`` is held (``flock`` / ``msvcrt.locking``) for as long as
  the store is open, so only one copy of the app uses a data file. The OS
  drops it when the process exits, even after a crash.
"""

import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

DATA_FILE_NAME = "royalrumble.json"
ENV_DATA_FILE = "ROYALRUMBLE_DATA_FILE"


class StoreError(Exception):
    """A storage problem; the message is meant for the user."""


class AlreadyRunningError(StoreError):
    """Another copy of the app holds the data file lock."""


class LockUnavailableError(StoreError):
    """The lock file could not be created, so it is not safe to run."""


class DataFileError(Exception):
    """The data file exists but could not be parsed or failed validation."""


def say(*args):
    """Print, replacing characters the console can't show (never raises)."""
    stream = sys.stdout
    if stream is None:
        return
    text = " ".join(map(str, args))
    encoding = getattr(stream, "encoding", None)
    if encoding:
        text = text.encode(encoding, "replace").decode(encoding, "replace")
    try:
        print(text)
    except (OSError, ValueError):
        pass


def default_data_file():
    """Where the data lives, unless ROYALRUMBLE_DATA_FILE overrides it.

    - Windows: %APPDATA%\\RoyalRumbleGame\\royalrumble.json
    - others:  $XDG_DATA_HOME/royalrumble/royalrumble.json
               (default ~/.local/share/royalrumble/royalrumble.json)
    """
    override = os.environ.get(ENV_DATA_FILE)
    if override:
        return str(Path(override).expanduser())
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        directory = base / "RoyalRumbleGame"
    else:
        base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
        directory = Path(base) / "royalrumble"
    return str(directory / DATA_FILE_NAME)


def current_umask():
    """The process umask (the mode bits new files don't get)."""
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                if line.startswith("Umask:"):
                    return int(line.split()[1], 8)
    except (OSError, ValueError):
        pass
    mask = os.umask(0o022)
    os.umask(mask)
    return mask


def fsync_dir(directory):
    """Persist a rename on POSIX; a no-op where directories can't be opened."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def make_temp_file(real_path):
    """A new, uniquely named temp file next to ``real_path``: ``(fd, Path)``."""
    fd, tmp = tempfile.mkstemp(dir=real_path.parent,
                               prefix=real_path.name + ".", suffix=".tmp")
    return fd, Path(tmp)


def temp_name_pattern(real_path):
    """Matches the temp file names make_temp_file creates for real_path."""
    return re.compile(re.escape(real_path.name) + r"\.[A-Za-z0-9_]+\.tmp")


def write_json_atomic(path, data, backup=True):
    """Write ``data`` as JSON to ``path`` atomically, or raise.

    Keeps the previous file as ``<path>.bak`` (best effort) unless
    ``backup`` is False. If ``path`` is a symlink, the file it points to is
    replaced and the link kept.
    """
    real = Path(os.path.realpath(path))
    tmp_path = None
    try:
        real.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = make_temp_file(real)
        with open(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        if real.exists():
            # Keep the file's permissions (mkstemp makes it 0600).
            shutil.copymode(real, tmp_path)
            if backup:
                try:
                    shutil.copy2(real, real.with_name(real.name + ".bak"))
                except OSError:
                    pass  # Best effort; the save still is atomic.
        else:
            os.chmod(tmp_path, 0o666 & ~current_umask())
        os.replace(tmp_path, real)
        fsync_dir(real.parent)
    except BaseException:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def backup_corrupt(path, kind="corrupt"):
    """Copy an unloadable file to ``<path>.<kind>-<timestamp>``.

    Returns the copy's path, or None if it could not be made.
    """
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = f"{path}.{kind}-{stamp}"
    n = 1
    while os.path.exists(backup):
        backup = f"{path}.{kind}-{stamp}-{n}"
        n += 1
    try:
        shutil.copy2(path, backup)
    except OSError as e:
        say(f"Could not back up {path}: {e}")
        return None
    return backup


def reject_duplicate_keys(pairs):
    """json object_pairs_hook: a repeated key makes the file invalid."""
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise DataFileError(f"Duplicate key {key!r}")
        obj[key] = value
    return obj


def parse_json(text):
    """Parse the data file text, raising DataFileError for anything wrong."""
    try:
        return json.loads(text, object_pairs_hook=reject_duplicate_keys)
    except (ValueError, RecursionError) as e:
        if isinstance(e, DataFileError):
            raise
        detail = e if isinstance(e, json.JSONDecodeError) \
            else f"{type(e).__name__}: {e}"
        raise DataFileError(f"Invalid JSON: {detail}") from e


def _open_lock_file(lock_path):
    """Open (creating if needed) the lock file, or raise LockUnavailableError.

    The lock file is never deleted and recreated: another copy may hold a
    lock on the existing file, and a new file would not conflict with it. A
    lock file without write permission gets it back with chmod; failing
    that, on POSIX a read-only handle is enough to lock it.
    """
    try:
        Path(lock_path).parent.mkdir(parents=True, exist_ok=True)
        return open(lock_path, "a+")
    except OSError as e:
        first_error = e
    if os.path.exists(lock_path):
        try:
            mode = stat.S_IMODE(os.stat(lock_path).st_mode)
            os.chmod(lock_path, mode | stat.S_IRUSR | stat.S_IWUSR)
            return open(lock_path, "a+")
        except OSError:
            pass
        if fcntl:
            try:
                return open(lock_path, "r")
            except OSError:
                pass
    raise LockUnavailableError(
        f"Could not create the lock file {lock_path}: {first_error}. It makes "
        f"sure only one copy of the app uses the data file at a time, so the "
        f"app won't run without it. Check that the folder and the lock file "
        f"can be written to, then try again.")


def _unlock(f):
    try:
        if fcntl:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        else:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    f.close()


class JsonStore:
    """One locked JSON data file.

    ``validate`` turns the parsed JSON into the data to use, or raises
    DataFileError; loading is all or nothing. ``empty`` makes the data for
    a file that does not exist yet (or after starting over).
    """

    def __init__(self, path, validate, empty, lock=True):
        self.path = str(path)
        self._validate = validate
        self._empty = empty
        self._lock = None
        self.data = None
        self.load_failed = False
        self.load_error = None
        self.corrupt_backup = None
        self.bak_backup = None  # Copy of .bak kept aside by start_over.
        self.keep_bak = False   # Don't refresh .bak on the next save.
        self.last_save_error = None
        try:
            if lock:
                self._acquire_lock()
                self._remove_stale_temp_files()
            self.load()
        except BaseException:
            self.close()
            raise

    # ------------------------------------------------------------- lock

    @property
    def lock_path(self):
        return f"{self.path}.lock"

    def _acquire_lock(self):
        f = _open_lock_file(self.lock_path)
        try:
            if fcntl:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            f.close()
            raise AlreadyRunningError(
                f"Royal Rumble Game is already running with the data file "
                f"{self.path}. Close the other copy first.") from None
        self._lock = f

    def close(self):
        """Release the lock. Safe to call more than once."""
        f, self._lock = self._lock, None
        if f is not None:
            _unlock(f)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _remove_stale_temp_files(self):
        """Delete temp files left by a killed save. Only under the lock:
        every writer holds it, so any temp file now belongs to nobody."""
        real = Path(os.path.realpath(self.path))
        pattern = temp_name_pattern(real)
        try:
            names = os.listdir(real.parent)
        except OSError:
            return
        for name in names:
            if pattern.fullmatch(name):
                try:
                    os.unlink(real.parent / name)
                except OSError:
                    pass

    # ------------------------------------------------------ load / save

    def load(self):
        """Load the file. Returns True if it loaded (or did not exist)."""
        if not os.path.exists(self.path):
            self.data = self._empty()
            return True
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                text = f.read()
            data = self._validate(parse_json(text))
        except (OSError, UnicodeDecodeError, DataFileError) as e:
            self.data = self._empty()
            self.load_failed = True
            self.load_error = str(e)
            self.corrupt_backup = backup_corrupt(self.path)
            say(f"Could not load {self.path}: {e}")
            return False
        self.data = data
        return True

    def save(self):
        """Save atomically. Returns True, or False with last_save_error set."""
        if self.load_failed:
            self.last_save_error = (
                "Saving is disabled because the data file could not be "
                "loaded. Start over first, or fix the file and restart.")
            return False
        try:
            write_json_atomic(self.path, self.data,
                              backup=not self.keep_bak)
        except Exception as e:  # noqa: BLE001 - reported to the user
            self.last_save_error = f"Could not save to {self.path}: {e}"
            say(self.last_save_error)
            return False
        self.last_save_error = None
        # The file now holds data we wrote, so it is fine to back it up.
        self.keep_bak = False
        return True

    def can_start_over(self):
        """Only after a failed load whose file was copied aside."""
        return self.load_failed and self.corrupt_backup is not None

    def start_over(self):
        """Drop the unloadable data and allow saves again, or raise."""
        if not self.load_failed:
            raise StoreError("The data file loaded fine; there is nothing to "
                             "start over from.")
        if self.corrupt_backup is None:
            raise StoreError(
                "A backup copy of the data file could NOT be made, so "
                "starting over is not allowed: it would destroy the only "
                "copy. Close the app, copy the data file somewhere safe (or "
                "fix it), move it out of the way, then restart.")
        # The .bak is often the last good copy. The next save must not
        # copy the unloadable file over it, and saves after that would
        # replace it with the new data, so keep a copy of it aside too.
        bak = self.path + ".bak"
        if os.path.exists(bak):
            self.bak_backup = backup_corrupt(bak, kind="before-start-over")
            if self.bak_backup is None:
                raise StoreError(
                    f"Could not copy {bak}, which may be the last good copy "
                    "of your data, so starting over is not allowed. Copy it "
                    "somewhere safe, then try again.")
        self.data = self._empty()
        self.load_failed = False
        self.load_error = None
        self.keep_bak = True
