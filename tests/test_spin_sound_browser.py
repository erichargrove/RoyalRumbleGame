"""The spin sound in a real (headless) browser, with a clip that is much
longer than a spin.

Skipped unless Playwright and its Chromium are installed (see "Development"
in the README). The clip is a minute of silence made here, on a data file in
a temporary directory; spins are shortened to keep this quick.
"""

import shutil
import tempfile
import threading
import time
import unittest
import warnings
from pathlib import Path

try:
    import uvicorn
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright

    with warnings.catch_warnings():
        warnings.filterwarnings("ignore")
        from royalrumble.app import Session, create_app
except ImportError:
    sync_playwright = None

APP_JS = (Path(__file__).resolve().parent.parent
          / "royalrumble" / "static" / "app.js")
# MPEG-1 Layer III, 32 kbit/s, 44.1 kHz: 104 bytes and 26 ms a frame.
LONG_CLIP = (bytes([0xFF, 0xFB, 0x10, 0x00]) + bytes(100)) * 2300
SPY = """
const play = HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play = function () { window.clip = this; return play.call(this); };
"""
PLAYING = "!!window.clip && !clip.paused && clip.currentTime > 0"


@unittest.skipIf(sync_playwright is None, "Playwright is not installed "
                 "(pip install -e '.[browser]')")
class SpinSoundBrowserTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        try:
            cls.browser = pw.chromium.launch()
        except BrowserError as e:
            raise unittest.SkipTest("no browser for Playwright") from e
        cls.addClassCleanup(cls.browser.close)

    def open(self, clip=LONG_CLIP):
        folder = Path(tempfile.mkdtemp(prefix="royalrumble_browser_test_"))
        self.addCleanup(shutil.rmtree, folder, True)
        if clip:
            (folder / "sounds").mkdir()
            (folder / "sounds" / "spin.mp3").write_bytes(clip)
        session = Session(data_file=str(folder / "data.json"))
        self.addCleanup(session.close)
        session.game.set_players(["One", "Two"])
        for year in (1998, 1999, 2000):
            session.game.add_pool(f"Royal Rumble {year}")
        server = uvicorn.Server(uvicorn.Config(
            create_app(session=session), host="127.0.0.1", port=0,
            log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(setattr, server, "should_exit", True)
        deadline = time.monotonic() + 20
        while not server.started:
            self.assertLess(time.monotonic(), deadline, "server didn't start")
            time.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]

        context = self.browser.new_context()
        self.addCleanup(context.close)
        context.add_init_script(SPY)
        js = APP_JS.read_text(encoding="utf-8")
        self.assertIn("SPIN_MS = 7000", js)
        js = js.replace("SPIN_MS = 7000", "SPIN_MS = 1500")
        context.route("**/static/app.js", lambda route: route.fulfill(
            body=js, content_type="text/javascript"))
        page = context.new_page()
        page.set_default_timeout(5000)
        self.problems, self.requests = [], []
        page.on("console", lambda m: m.type == "error"
                and self.problems.append(m.text))
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.on("request", lambda r: self.requests.append(r.url))
        page.goto(f"http://127.0.0.1:{port}/")
        page.wait_for_selector("[data-key=spin]")
        if clip:
            page.wait_for_selector("[data-key=mute]")
        return page

    def spun(self, page, key="spin"):
        """Spin; the clip goes on after the pick is shown."""
        page.click(f"[data-key={key}]")
        page.wait_for_function(PLAYING)
        page.wait_for_selector(".pick")
        self.assertTrue(page.evaluate(PLAYING))

    def test_starting_the_rumble_stops_it(self):
        page = self.open()
        self.spun(page)
        page.click("[data-key=pick-start]")
        page.wait_for_selector("#app[data-view=setup]")
        self.assertTrue(page.evaluate("clip.paused"))
        self.assertEqual(self.problems, [])

    def test_leaving_the_picker_stops_it(self):
        page = self.open()
        self.spun(page)
        for tab, key in (("history", "pick-again"), ("ranking", "pick-again")):
            page.click(f"[data-tab={tab}]")
            page.wait_for_selector(f"#app[data-view={tab}]")
            self.assertTrue(page.evaluate("clip.paused"), tab)
            page.click("[data-tab=rumble]")
            page.wait_for_selector(".pick")
            self.assertTrue(page.evaluate("clip.paused"), tab)
            self.spun(page, key)
        self.assertEqual(self.problems, [])

    def test_leaving_during_a_spin_stops_it(self):
        page = self.open()
        page.click("[data-key=spin]")
        page.wait_for_function(PLAYING)
        page.click("[data-tab=history]")
        page.wait_for_selector("#app[data-view=history]")
        self.assertTrue(page.evaluate("clip.paused"))

    def test_spin_again_starts_it_over(self):
        page = self.open()
        self.spun(page)
        before = page.evaluate("clip.currentTime")
        page.click("[data-key=pick-again]")
        page.wait_for_function(f"clip.currentTime < {before} && {PLAYING}")

    def test_without_a_clip_nothing_is_asked_or_logged(self):
        page = self.open(clip=None)
        page.wait_for_load_state("load")
        page.click("[data-key=spin]")
        page.wait_for_selector(".pick")
        self.assertEqual(page.locator("[data-key=mute]").count(), 0)
        self.assertEqual(self.problems, [])
        self.assertFalse([u for u in self.requests if "spin-sound" in u])


if __name__ == "__main__":
    unittest.main()
