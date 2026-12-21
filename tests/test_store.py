"""Data file safety: atomic saves, backups, corrupt files, links, modes, lock.

Every test works in a fresh temporary directory, never on a real data file.
"""

import json
import os
import random
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from royalrumble import store
from royalrumble.game import Game, dealt_wrestlers, empty_data
from royalrumble.store import (AlreadyRunningError, JsonStore,
                               LockUnavailableError, StoreError)

POSIX = os.name == "posix"


def identity(data):
    if not isinstance(data, dict):
        raise store.DataFileError("not an object")
    return data


class TempDirTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="royalrumble_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "data.json")

    def open(self, path=None, **kw):
        s = JsonStore(path or self.path, identity, lambda: {"n": 0}, **kw)
        self.addCleanup(s.close)
        return s

    def write(self, text, path=None):
        with open(path or self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, path=None):
        with open(path or self.path, encoding="utf-8") as f:
            return json.load(f)

    def files(self):
        return sorted(os.listdir(self.dir))


class SaveTest(TempDirTest):

    def test_missing_file_starts_empty_and_saves(self):
        s = self.open()
        self.assertEqual(s.data, {"n": 0})
        self.assertFalse(os.path.exists(self.path))
        s.data["n"] = 1
        self.assertTrue(s.save())
        self.assertEqual(self.read(), {"n": 1})

    def test_second_save_keeps_a_backup(self):
        s = self.open()
        s.data["n"] = 1
        s.save()
        s.data["n"] = 2
        s.save()
        self.assertEqual(self.read(), {"n": 2})
        self.assertEqual(self.read(self.path + ".bak"), {"n": 1})

    def test_creates_missing_folder(self):
        path = os.path.join(self.dir, "a", "b", "data.json")
        s = self.open(path)
        self.assertTrue(s.save())
        self.assertTrue(os.path.exists(path))

    def test_failed_save_leaves_file_and_no_temp(self):
        s = self.open()
        s.data["n"] = 1
        s.save()
        s.data["n"] = 2
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            self.assertFalse(s.save())
        self.assertIn("disk full", s.last_save_error)
        self.assertEqual(self.read(), {"n": 1})
        self.assertFalse([f for f in self.files() if f.endswith(".tmp")])
        self.assertTrue(s.save())  # works again later
        self.assertIsNone(s.last_save_error)

    def test_unicode_is_kept(self):
        s = self.open()
        s.data["name"] = "Zoë 🥊"
        s.save()
        self.assertEqual(self.read()["name"], "Zoë 🥊")

    @unittest.skipUnless(POSIX, "POSIX permissions")
    def test_existing_file_keeps_its_mode(self):
        self.write('{"n": 0}')
        os.chmod(self.path, 0o600)
        s = self.open()
        s.save()
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    @unittest.skipUnless(POSIX, "POSIX permissions")
    def test_new_file_follows_umask(self):
        old = os.umask(0o027)
        try:
            s = self.open()
            s.save()
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o640)

    @unittest.skipUnless(POSIX, "symlinks")
    def test_symlink_is_written_through(self):
        real_dir = os.path.join(self.dir, "real")
        os.mkdir(real_dir)
        target = os.path.join(real_dir, "target.json")
        self.write('{"n": 5}', target)
        os.symlink(target, self.path)
        s = self.open()
        self.assertEqual(s.data, {"n": 5})
        s.data["n"] = 6
        s.save()
        self.assertTrue(os.path.islink(self.path))
        self.assertEqual(self.read(target), {"n": 6})
        self.assertTrue(os.path.exists(target + ".bak"))


class CorruptFileTest(TempDirTest):

    def check_corrupt(self, text):
        self.write(text)
        s = self.open()
        self.assertTrue(s.load_failed)
        self.assertEqual(s.data, {"n": 0})
        self.assertIsNotNone(s.corrupt_backup)
        with open(s.corrupt_backup, "rb") as f:
            self.assertEqual(f.read(), text.encode("utf-8"))
        return s

    def test_invalid_json(self):
        self.check_corrupt("{not json")

    def test_duplicate_keys(self):
        s = self.check_corrupt('{"n": 1, "n": 2}')
        self.assertIn("Duplicate key", s.load_error)

    def test_validation_failure(self):
        self.check_corrupt("[1, 2]")

    def test_deep_nesting(self):
        self.check_corrupt("[" * 100000)

    def test_invalid_utf8(self):
        with open(self.path, "wb") as f:
            f.write(b'{"n": "\xff"}')
        s = self.open()
        self.assertTrue(s.load_failed)
        self.assertTrue(os.path.exists(s.corrupt_backup))

    def test_saving_refused_until_start_over(self):
        s = self.check_corrupt("{oops")
        self.assertFalse(s.save())
        self.assertIn("disabled", s.last_save_error)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{oops")
        self.assertTrue(s.can_start_over())
        s.start_over()
        self.assertTrue(s.save())
        self.assertEqual(self.read(), {"n": 0})

    def test_no_start_over_without_backup(self):
        self.write("{oops")
        with mock.patch.object(store.shutil, "copy2",
                               side_effect=OSError("no space")):
            s = self.open()
        self.assertTrue(s.load_failed)
        self.assertIsNone(s.corrupt_backup)
        self.assertFalse(s.can_start_over())
        with self.assertRaises(StoreError):
            s.start_over()

    def test_start_over_keeps_previous_good_bak(self):
        # A good save, then another: .bak holds the earlier good data.
        s = self.open()
        s.data = {"n": 1}
        self.assertTrue(s.save())
        s.data = {"n": 2}
        self.assertTrue(s.save())
        s.close()
        bak = self.path + ".bak"
        with open(bak, encoding="utf-8") as f:
            good = f.read()
        s = self.check_corrupt("{oops")
        s.start_over()
        self.assertTrue(os.path.exists(s.bak_backup))
        with open(s.bak_backup, encoding="utf-8") as f:
            self.assertEqual(f.read(), good)
        # The first save after Start over leaves .bak alone...
        self.assertTrue(s.save())
        with open(bak, encoding="utf-8") as f:
            self.assertEqual(f.read(), good)
        # ...later saves back up the new data as usual, and the copy
        # kept aside still holds the old good data.
        s.data = {"n": 5}
        self.assertTrue(s.save())
        self.assertEqual(json.loads(open(bak, encoding="utf-8").read()),
                         {"n": 0})
        with open(s.bak_backup, encoding="utf-8") as f:
            self.assertEqual(f.read(), good)

    def test_start_over_refused_if_bak_cannot_be_kept(self):
        with open(self.path + ".bak", "w", encoding="utf-8") as f:
            f.write('{"n": 3}')
        s = self.check_corrupt("{oops")
        with mock.patch.object(store.shutil, "copy2",
                               side_effect=OSError("no space")):
            with self.assertRaises(StoreError):
                s.start_over()
        self.assertTrue(s.load_failed)
        self.assertFalse(s.save())

    def test_start_over_refused_when_loaded_fine(self):
        s = self.open()
        with self.assertRaises(StoreError):
            s.start_over()

    def test_backup_names_do_not_collide(self):
        self.write("{oops")
        first = store.backup_corrupt(self.path)
        second = store.backup_corrupt(self.path)
        self.assertNotEqual(first, second)
        self.assertTrue(os.path.exists(first) and os.path.exists(second))


class LockTest(TempDirTest):

    def test_second_copy_is_refused(self):
        self.open()
        with self.assertRaises(AlreadyRunningError):
            JsonStore(self.path, identity, dict)

    def test_lock_released_on_close(self):
        s = self.open()
        s.close()
        s.close()  # twice is fine
        self.open()

    def test_no_lock_when_asked(self):
        self.open()
        self.open(lock=False)

    def test_unusable_lock_file_refuses_to_run(self):
        with mock.patch("builtins.open", side_effect=OSError("denied")):
            with self.assertRaises(LockUnavailableError):
                JsonStore(self.path, identity, dict)

    @unittest.skipUnless(POSIX and os.geteuid() != 0, "POSIX, not root")
    def test_read_only_lock_file_is_repaired(self):
        self.write("")
        os.rename(self.path, self.path + ".lock")
        os.chmod(self.path + ".lock", 0o400)
        s = self.open()
        self.assertTrue(s.save())

    def test_stale_temp_files_removed(self):
        stale = os.path.join(self.dir, "data.json.abc123.tmp")
        other = os.path.join(self.dir, "other.json.abc123.tmp")
        self.write("", stale)
        self.write("", other)
        self.open()
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(other))


class DefaultLocationTest(unittest.TestCase):

    def test_env_override(self):
        with mock.patch.dict(os.environ, {"ROYALRUMBLE_DATA_FILE": "~/x.json"}):
            self.assertEqual(store.default_data_file(),
                             str(Path("~/x.json").expanduser()))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux paths")
    def test_xdg(self):
        env = {"XDG_DATA_HOME": "/tmp/xdg-test"}
        with mock.patch.dict(os.environ, env):
            os.environ.pop("ROYALRUMBLE_DATA_FILE", None)
            self.assertEqual(store.default_data_file(),
                             "/tmp/xdg-test/royalrumble/royalrumble.json")


class GameFileTest(TempDirTest):
    """The Game on top of the store: what reaches the disk."""

    def test_game_saves_valid_file_and_reloads(self):
        with Game(self.path) as g:
            g.set_players(["Eric", "Friend"])
            g.create_rumble("Royal Rumble 1997", 30, "Men's")
        data = self.read()
        self.assertEqual(data["players"], ["Eric", "Friend"])
        self.assertEqual(len(data["rumbles"]), 1)
        with Game(self.path) as g:
            self.assertFalse(g.store.load_failed)
            self.assertEqual(g.current()["label"], "Men's")

    def test_finished_rumble_without_winner_loads(self):
        # The Rumble may be won by a wrestler neither player holds, so a
        # finished Rumble with no winner ticked is a valid data file.
        data = empty_data()
        data["players"] = ["Eric", "Friend"]
        data["rumbles"] = [{
            "id": 1, "event": "Royal Rumble 1997", "label": "Men's",
            "created": "2026-01-31T01:00:00Z", "entrants": 30,
            "status": "finished", "winner": None,
            "wrestlers": dealt_wrestlers(30, random.Random(5))}]
        self.write(json.dumps(data))
        with Game(self.path) as g:
            self.assertFalse(g.store.load_failed, g.store.load_error)
            self.assertIsNone(g.blocked())
            self.assertIsNone(g.current())
            r = g.rumble(1)
            self.assertEqual(r["status"], "finished")
            self.assertIsNone(r["winner"])
            hist = g.history()
            self.assertEqual(len(hist["rumbles"]), 1)
            self.assertIsNone(hist["rumbles"][0]["winner"])
            self.assertEqual(hist["totals"]["rumbles"], 1)

    def test_invalid_game_file_blocks_changes(self):
        bad = empty_data()
        bad["players"] = ["Same", "same"]
        self.write(json.dumps(bad))
        with Game(self.path) as g:
            self.assertTrue(g.store.load_failed)
            self.assertIn("Start over", g.blocked())
            with self.assertRaises(StoreError):
                g.set_players(["A", "B"])
            self.assertTrue(g.start_over())
            g.set_players(["A", "B"])
        self.assertEqual(self.read()["players"], ["A", "B"])


if __name__ == "__main__":
    unittest.main()
