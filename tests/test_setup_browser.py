"""Picking a Rumble by hand and choosing the numbers per player, in a real
(headless) browser.

Skipped unless Playwright and its Chromium are installed (see "Development"
in the README). Works on a data file in a temporary directory.
"""

import copy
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


@unittest.skipIf(sync_playwright is None, "Playwright is not installed "
                 "(pip install -e '.[browser]')")
class SetupBrowserTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        try:
            cls.browser = pw.chromium.launch()
        except BrowserError as e:
            raise unittest.SkipTest("no browser for Playwright") from e
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="royalrumble_browser_test_"))
        self.addCleanup(shutil.rmtree, folder, True)
        session = Session(data_file=str(folder / "data.json"))
        self.addCleanup(session.close)
        self.g = session.game
        self.g.set_players(["One", "Two"])
        for year in range(1998, 2008):
            self.g.add_pool(f"Royal Rumble {year}")
        self.entry, _ = self.g.add_pool("Greatest Royal Rumble", "Men's")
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
        context = self.browser.new_context(
            viewport={"width": 1024, "height": 600})
        self.addCleanup(context.close)
        self.page = context.new_page()
        self.page.set_default_timeout(5000)
        self.problems = []
        self.page.on("pageerror", lambda e: self.problems.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(self.problems, []))
        self.page.goto(f"http://127.0.0.1:{port}/")
        self.page.wait_for_selector("[data-key=spin]")

    def pick(self):
        self.page.click(".pool-card > summary")
        self.page.click(f"[data-key='pool-pick:{self.entry['id']}']")
        self.page.wait_for_selector(".pick")

    def test_pick_then_start(self):
        before = copy.deepcopy(self.g.data)
        self.pick()
        text = self.page.inner_text(".pick")
        for part in ("Greatest Royal Rumble", "Men's", "50 entrants"):
            self.assertIn(part, text)
        self.assertEqual(self.page.locator("[data-key=pick-again]").count(), 1)
        # It is on screen, though the list was scrolled down.
        self.assertTrue(self.page.evaluate(
            "(() => { const r = document.querySelector('[data-key=pick-start]')"
            ".getBoundingClientRect();"
            " return r.top >= 0 && r.bottom <= innerHeight; })()"))
        self.assertEqual(self.g.data, before)  # nothing changed yet

        self.page.click("[data-key=pick-start]")
        self.page.wait_for_selector("#app[data-view=setup]")
        r = self.g.current()
        self.assertEqual((r["event"], r["label"], r["entrants"]),
                         ("Greatest Royal Rumble", "Men's", 50))
        self.assertEqual(self.g.data["pool"], before["pool"])
        self.g.start(r["id"])
        self.g.finish(r["id"])
        self.assertNotIn("Greatest Royal Rumble",
                         [e["event"] for e in self.g.pool()])

    def test_no_pick_during_a_spin(self):
        self.page.click(".pool-card > summary")
        self.page.click("[data-key=spin]")
        self.assertTrue(self.page.locator(
            f"[data-key='pool-pick:{self.entry['id']}']").is_disabled())

    def test_choose_the_count(self):
        page = self.page
        self.pick()
        page.click("[data-key=pick-start]")
        page.wait_for_selector("[data-key='setup-numbers:5'].on")
        self.assertEqual(page.locator(".number-chip").count(), 10)
        for n in (1, 10):
            page.click(f"[data-key='setup-numbers:{n}']")
            page.wait_for_selector(f"[data-key='setup-numbers:{n}'].on")
            self.assertEqual(page.locator(".number-chip").count(), 2 * n)
        # Even with the most numbers, a small window shows them all and the
        # buttons below, without scrolling.
        self.assertEqual(page.evaluate("scrollY"), 0)
        self.assertTrue(page.evaluate(
            "document.querySelector('.actions-bar').getBoundingClientRect()"
            ".bottom <= innerHeight"))
        # Fewer entrants lower it, and only what fits can be chosen.
        page.fill("[data-key=setup-entrants]", "10")
        page.click("text=Apply and re-deal")
        page.wait_for_selector("[data-key='setup-numbers:5'].on")
        self.assertEqual(page.locator(".numbers-pick button:disabled").count(),
                         5)
        page.click("text=Start Rumble")
        page.wait_for_selector("#app[data-view=live]")
        self.assertEqual(page.locator(".numbers-pick").count(), 0)
        self.assertIn("10 entrants · 5 numbers each",
                      page.inner_text(".rumble-head"))


if __name__ == "__main__":
    unittest.main()
