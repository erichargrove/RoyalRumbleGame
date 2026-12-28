"""The players' own spin sound: serving it, the page's use of it, and
keeping it out of the repository and the builds.

Every test works on a data file in a fresh temporary directory; the "sound"
is a few made-up bytes.
"""

import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

try:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Using `httpx`")
        from fastapi.testclient import TestClient
    from royalrumble import app as app_module
    from royalrumble.app import Session, create_app
except ImportError:
    TestClient = None

ROOT = Path(__file__).resolve().parent.parent
CLIP = b"ID3 not really a sound" * 50
URL = "/api/spin-sound"


def build_module():
    """packaging/build.py (not a package, and "packaging" is also a library)."""
    spec = importlib.util.spec_from_file_location(
        "royalrumble_build", ROOT / "packaging" / "build.py")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, "path", list(sys.path)):
        spec.loader.exec_module(module)
    return module


def symlink(test, link, target):
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError):  # Windows without the privilege
        test.skipTest("can't make symlinks here")


@unittest.skipIf(TestClient is None, "web dependencies not installed "
                 "(pip install -e '.[dev]')")
class SpinSoundApiTest(unittest.TestCase):

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="royalrumble_sound_test_"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.sounds = self.dir / "sounds"
        session = Session(data_file=str(self.dir / "data.json"))
        self.addCleanup(session.close)
        self.c = TestClient(create_app(session=session),
                            base_url="http://127.0.0.1")
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)

    def add(self, name="spin.mp3", content=CLIP):
        self.sounds.mkdir(exist_ok=True)
        (self.sounds / name).write_bytes(content)

    def test_404_without_a_file(self):
        self.assertEqual(self.c.get(URL).status_code, 404)
        self.sounds.mkdir()
        self.assertEqual(self.c.get(URL).status_code, 404)

    def test_served_as_mpeg_once_added(self):
        self.assertEqual(self.c.get(URL).status_code, 404)
        self.add()  # no restart needed, only a reload of the page
        r = self.c.get(URL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "audio/mpeg")
        self.assertEqual(r.headers["cache-control"], "no-cache")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertEqual(r.content, CLIP)

    def test_other_names_are_ignored(self):
        self.add("my-sound.mp3")
        self.add("spin.wav")
        (self.dir / "spin.mp3").write_bytes(CLIP)  # not in sounds/
        self.assertEqual(self.c.get(URL).status_code, 404)

    def test_a_folder_with_that_name_is_not_a_sound(self):
        (self.sounds / "spin.mp3").mkdir(parents=True)
        self.assertEqual(self.c.get(URL).status_code, 404)

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", int)() == 0,
                     "needs file permissions that apply to this user")
    def test_an_unreadable_file_is_no_sound(self):
        self.add()
        (self.sounds / "spin.mp3").chmod(0)
        self.assertEqual(self.c.get(URL).status_code, 404)

    def test_the_client_cannot_choose_the_file(self):
        self.add()
        self.add("other.mp3", b"other")
        for query in ("?file=other.mp3", "?path=../data.json",
                      "?name=..%2fdata.json"):
            r = self.c.get(URL + query)
            self.assertEqual(r.status_code, 200, query)
            self.assertEqual(r.content, CLIP, query)
        for tail in ("/other.mp3", "/..%2f..%2fdata.json",
                     "/%2e%2e/data.json", "%2f..%2fdata.json"):
            self.assertEqual(self.c.get(URL + tail).status_code, 404, tail)

    def test_only_for_this_computer(self):
        self.add()
        r = self.c.get(URL, headers={"host": "evil.example"})
        self.assertEqual(r.status_code, 403)
        self.assertNotIn(CLIP, r.content)

    def test_other_sites_cannot_use_it(self):
        # A GET from another site gets past the Host and Origin checks (only
        # writes are refused by origin), so the browser must keep the reply
        # from it, and a missing file must look the same as one that's there.
        headers = {"origin": "http://evil.example",
                   "sec-fetch-site": "cross-site"}
        for status in (404, 200):
            r = self.c.get(URL, headers=headers)
            self.assertEqual(r.status_code, status)
            self.assertEqual(r.headers["cross-origin-resource-policy"],
                             "same-origin")
            self.assertNotIn("access-control-allow-origin", r.headers)
            self.add()
        # By another host name (DNS rebinding) it is refused.
        r = self.c.get(URL, headers={**headers, "host": "evil.example"})
        self.assertEqual(r.status_code, 403)

    def test_state_says_whether_there_is_one(self):
        self.assertIs(self.c.get("/api/state").json()["spin_sound"], False)
        self.add()
        self.assertIs(self.c.get("/api/state").json()["spin_sound"], True)

    def test_too_big_is_no_sound_and_logged_once(self):
        self.add()
        out = io.StringIO()
        with mock.patch.object(app_module, "MAX_SPIN_SOUND", len(CLIP)):
            self.assertEqual(self.c.get(URL).status_code, 200)
            self.add(content=CLIP + b"x")
            with contextlib.redirect_stdout(out):
                for _ in range(3):
                    self.assertEqual(self.c.get(URL).status_code, 404)
                    state = self.c.get("/api/state").json()
                    self.assertIs(state["spin_sound"], False)
        self.assertEqual(out.getvalue().count("The spin sound is not used"), 1)
        self.assertEqual(app_module.MAX_SPIN_SOUND, 10 * 1024 * 1024)

    def test_range_requests(self):
        self.add()
        r = self.c.get(URL, headers={"range": "bytes=4-9"})
        self.assertEqual(r.status_code, 206)
        self.assertEqual(r.content, CLIP[4:10])
        self.assertEqual(r.headers["content-range"], f"bytes 4-9/{len(CLIP)}")
        self.assertEqual(r.headers["content-type"], "audio/mpeg")
        self.assertEqual(r.headers["cross-origin-resource-policy"],
                         "same-origin")
        r = self.c.get(URL, headers={"range": f"bytes={len(CLIP)}-"})
        self.assertEqual(r.status_code, 416)

    def test_a_symlink_is_followed(self):
        self.sounds.mkdir()
        target = self.dir / "elsewhere.mp3"
        symlink(self, self.sounds / "spin.mp3", target)
        self.assertEqual(self.c.get(URL).status_code, 404)  # leads nowhere
        target.write_bytes(CLIP)
        r = self.c.get(URL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, CLIP)

    def test_read_only(self):
        for method in ("POST", "PUT", "DELETE"):
            self.assertEqual(self.c.request(method, URL).status_code, 405)


class SpinSoundPageTest(unittest.TestCase):
    """Static checks of the page's script."""

    @classmethod
    def setUpClass(cls):
        cls.js = (ROOT / "royalrumble" / "static" / "app.js").read_text(
            encoding="utf-8")

    def function(self, name):
        start = self.js.index(f"function {name}(")
        return self.js[start:self.js.index("\n}\n", start)]

    def test_mute_button_only_with_a_sound(self):
        self.assertIn('ui.sound ? h("button", { class: "icon-btn mute-btn"',
                      self.function("renderPicker"))
        load = self.function("loadSpinSound")
        self.assertLess(load.index("if (!res.ok) return;"),
                        load.index("ui.sound = sound"))

    def test_plays_from_the_start_and_not_with_reduced_motion(self):
        spin = self.function("spinPool")
        order = [spin.index(s) for s in (
            "stopSpinSound()", 'act("POST", "/api/pool/spin")',
            "if (reducedMotion())", "return;\n  }\n  ui.spin = s;",
            "startSpinSound()")]
        self.assertEqual(order, sorted(order))
        self.assertIn("currentTime = 0", self.function("startSpinSound"))

    def test_stops_when_the_picker_is_left(self):
        # test_spin_sound_browser.py tries this in a real browser.
        self.assertIn("if (!pickerShown()) stopSpinSound();",
                      self.function("render"))
        pick = self.function("renderPick")
        self.assertLess(pick.index("stopSpinSound()"),
                        pick.index('act("POST", "/api/rumbles"'))

    def test_only_fetched_when_there_is_one(self):
        self.assertIn("if (S.spin_sound) loadSpinSound();",
                      self.function("boot"))
        self.assertEqual(self.js.count("loadSpinSound();"), 1)

    def test_pauses_when_the_page_is_left(self):
        boot = self.function("boot")
        self.assertIn("if (document.hidden) stopSpinSound()", boot)
        self.assertIn('addEventListener("pagehide", stopSpinSound)', boot)


class NotShippedTest(unittest.TestCase):
    """User-supplied audio is never committed or bundled."""

    def test_sounds_folder_is_git_ignored(self):
        def ignored(path):
            # The repository's own rules only, not this user's.
            r = subprocess.run(["git", "-c", "core.excludesFile=",
                                "check-ignore", "-q", path], cwd=ROOT,
                               capture_output=True)
            if r.returncode not in (0, 1):
                self.skipTest("not a git checkout")
            return r.returncode == 0

        try:
            self.assertFalse(ignored("royalrumble/static/app.js"))
        except FileNotFoundError:
            self.skipTest("git is not installed")
        self.assertFalse(ignored("tests/test_spin_sound.py"))
        for path in ("spin.mp3", "SPIN.MP3", "royalrumble/static/spin.mp3",
                     "Sounds/spin.mp3", "Sounds/anything.bin",
                     "royalrumble/sounds", "a.ogg", "a.wav", "a.m4a",
                     "a.aac", "a.flac", "a.opus"):
            self.assertTrue(ignored(path), path)

    def test_not_in_the_packaging(self):
        for name in ("royalrumble.spec", "smoke_test.py"):
            text = (ROOT / "packaging" / name).read_text(encoding="utf-8")
            self.assertNotIn("sounds", text, name)
            self.assertNotIn(".mp3", text, name)

    def test_no_sound_in_the_app(self):
        found = [p for p in (ROOT / "royalrumble").rglob("*")
                 if p.suffix.lower() in build_module().AUDIO
                 or p.name.lower() == "sounds"]
        self.assertEqual(found, [])

    def test_the_build_stops_on_audio(self):
        check = build_module().check_no_sounds
        for name in ("spin.mp3", "SPIN.MP3", "a.ogg", "a.wav", "a.m4a",
                     "a.aac", "a.flac", "a.opus", "sounds/readme.txt",
                     "Sounds/readme.txt"):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                static = Path(tmp, "_internal", "static")
                static.mkdir(parents=True)
                (static / "app.js").write_text("")
                check(tmp)  # fine so far
                (static / name).parent.mkdir(exist_ok=True)
                (static / name).write_bytes(b"x")
                with self.assertRaises(SystemExit):
                    check(tmp)

    def test_the_build_stops_on_links_to_audio(self):
        check = build_module().check_no_sounds
        for link, target in (("Sounds", "stuff"), ("x.bin", "a.mp3"),
                             ("x", "sounds"), ("gone.mp3", "nothing")):
            with self.subTest(link), tempfile.TemporaryDirectory() as tmp:
                other, built = Path(tmp, "other"), Path(tmp, "built")
                built.mkdir()
                (other / "stuff").mkdir(parents=True)
                (other / "sounds").mkdir()
                (other / "a.mp3").write_bytes(b"x")
                symlink(self, built / link, other / target)
                with self.assertRaises(SystemExit):
                    check(built)


if __name__ == "__main__":
    unittest.main()
