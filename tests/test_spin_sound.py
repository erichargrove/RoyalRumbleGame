"""The players' own spin sound: serving it, the page's use of it, and
keeping it out of the repository and the builds.

Every test works on a data file in a fresh temporary directory; the "sound"
is a few made-up bytes.
"""

import os
import shutil
import tempfile
import unittest
import warnings
from pathlib import Path

try:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Using `httpx`")
        from fastapi.testclient import TestClient
    from royalrumble.app import Session, create_app
except ImportError:
    TestClient = None

ROOT = Path(__file__).resolve().parent.parent
CLIP = b"ID3 not really a sound" * 50
URL = "/api/spin-sound"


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

    def test_pauses_when_the_page_is_left(self):
        boot = self.function("boot")
        self.assertIn("if (document.hidden) stopSpinSound()", boot)
        self.assertIn('addEventListener("pagehide", stopSpinSound)', boot)


class NotShippedTest(unittest.TestCase):
    """The clip is copyrighted and the repository is public."""

    def test_sounds_folder_is_git_ignored(self):
        lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("sounds/", lines)

    def test_not_in_the_packaging(self):
        for name in ("royalrumble.spec", "smoke_test.py"):
            text = (ROOT / "packaging" / name).read_text(encoding="utf-8")
            self.assertNotIn("sounds", text, name)
            self.assertNotIn(".mp3", text, name)

    def test_no_sound_in_the_app(self):
        found = [p for p in (ROOT / "royalrumble").rglob("*")
                 if p.suffix.lower() == ".mp3" or p.name == "sounds"]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
