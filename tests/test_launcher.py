"""The launcher (royalrumble / python -m royalrumble).

Every test uses a data file in a fresh temporary directory (through
ROYALRUMBLE_DATA_FILE), never the real one.
"""

import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from royalrumble.game import Game

try:
    from royalrumble import __main__ as launcher
except ImportError:  # dev dependencies not installed
    launcher = None


@unittest.skipIf(launcher is None, "web dependencies not installed")
class LauncherTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="royalrumble_launch_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "data.json")
        env = mock.patch.dict(os.environ, {"ROYALRUMBLE_DATA_FILE": self.path})
        env.start()
        self.addCleanup(env.stop)

    def start_server(self):
        """Run main() in a thread; return (url, thread, result, lines)."""
        lines, result = [], []
        printed = mock.patch("builtins.print", side_effect=lambda *a, **k:
                             lines.append(" ".join(map(str, a))))
        printed.start()
        self.addCleanup(printed.stop)
        t = threading.Thread(target=lambda: result.append(
            launcher.main(["--no-browser", "--port", "0"])), daemon=True)
        t.start()
        deadline = time.monotonic() + 10
        url = None
        while url is None and time.monotonic() < deadline and t.is_alive():
            url = next((ln.split()[6] for ln in lines
                        if ln.startswith("Royal Rumble Game is running at")), None)
            time.sleep(0.02)
        self.assertIsNotNone(url, lines)
        return url, t, result, lines

    def call(self, url, method="GET", body=None):
        data = None if method == "GET" else json.dumps(body or {}).encode()
        req = urllib.request.Request(url, method=method, data=data,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.load(r)

    def quit(self, url, t, result):
        self.assertEqual(self.call(url + "api/quit", "POST"), {"stopping": True})
        t.join(10)
        self.assertFalse(t.is_alive(), "server did not stop")
        self.assertEqual(result, [0])

    def test_serves_saves_and_quits(self):
        url, t, result, lines = self.start_server()
        self.assertTrue(url.startswith("http://127.0.0.1:"))
        self.assertIn(f"Data file: {self.path}", lines)
        state = self.call(url + "api/state")
        self.assertTrue(state["status"]["can_quit"])
        self.call(url + "api/players", "POST", {"names": ["Eric", "Sam"]})
        with urllib.request.urlopen(url, timeout=5) as r:
            self.assertIn("Royal Rumble", r.read().decode())
        # Where it listens is noted for a second launch.
        self.assertEqual(Path(self.path + ".url").read_text().strip(), url)
        self.quit(url, t, result)
        self.assertIn("Royal Rumble Game stopped.", lines)
        self.assertFalse(os.path.exists(self.path + ".url"))
        with self.assertRaises(OSError):
            urllib.request.urlopen(url + "api/health", timeout=2)
        # The lock is free and the data was saved.
        with Game(self.path) as g:
            self.assertEqual(g.players, ["Eric", "Sam"])

    def test_second_launch_opens_the_running_copy(self):
        url, t, result, _ = self.start_server()
        with mock.patch.object(launcher.webbrowser, "open") as wb, \
                mock.patch.object(launcher, "bind") as bind:
            # Its port was a random one, found through <data file>.url.
            self.assertEqual(launcher.main([]), 0)
            wb.assert_called_once_with(url)
            self.assertEqual(launcher.main(["--no-browser"]), 0)
            wb.assert_called_once()
        bind.assert_not_called()
        self.quit(url, t, result)

    def test_locked_by_something_else_still_serves_the_page(self):
        holder = Game(self.path)
        url, t, result, lines = self.start_server()
        self.assertTrue(any("already running" in ln for ln in lines), lines)
        state = self.call(url + "api/state")
        self.assertFalse(state["status"]["ready"])
        self.assertFalse(os.path.exists(self.path + ".url"))
        holder.close()
        self.assertTrue(self.call(url + "api/session/retry", "POST")
                        ["state"]["status"]["ready"])
        # Now it holds the data file, so a second launch must find it.
        self.assertEqual(Path(self.path + ".url").read_text().strip(), url)
        with mock.patch.object(launcher.webbrowser, "open") as wb:
            self.assertEqual(launcher.main([]), 0)
        wb.assert_called_once_with(url)
        self.quit(url, t, result)
        self.assertFalse(os.path.exists(self.path + ".url"))

    def test_stale_url_file_falls_back_to_the_port(self):
        url, t, result, _ = self.start_server()
        port = int(url.rstrip("/").rsplit(":", 1)[1])
        dead = socket.socket()
        dead.bind(("127.0.0.1", 0))
        dead_port = dead.getsockname()[1]
        dead.close()
        Path(self.path + ".url").write_text(f"http://127.0.0.1:{dead_port}/\n")
        self.assertEqual(launcher.running_instance(port, self.path), url)
        self.quit(url, t, result)

    def test_ctrl_c_stops_cleanly(self):
        lines = []

        def run(server, sockets):
            server.started = True
            deadline = time.monotonic() + 5
            while not os.path.exists(self.path + ".url"):
                self.assertLess(time.monotonic(), deadline, ".url not written")
                time.sleep(0.02)
            raise KeyboardInterrupt

        with mock.patch("builtins.print", side_effect=lambda *a, **k:
                        lines.append(" ".join(map(str, a)))), \
                mock.patch.object(launcher.uvicorn.Server, "run", run):
            self.assertEqual(launcher.main(["--no-browser", "--port", "0"]), 0)
        self.assertIn("Royal Rumble Game stopped.", lines)
        self.assertFalse(os.path.exists(self.path + ".url"))
        with Game(self.path) as g:  # the lock was released
            self.assertEqual(g.players, [])

    def test_invalid_port_refused(self):
        for port in ("70000", "65536", "-1", "abc", "1.5"):
            with self.subTest(port=port), \
                    mock.patch("sys.stderr", io.StringIO()) as err, \
                    mock.patch.object(launcher, "Session") as session:
                with self.assertRaises(SystemExit) as cm:
                    launcher.main(["--no-browser", "--port", port])
                self.assertEqual(cm.exception.code, 2)
                self.assertIn("--port", err.getvalue())
                session.assert_not_called()
        self.assertEqual(launcher.port_number("0"), 0)
        self.assertEqual(launcher.port_number("65535"), 65535)

    def test_running_instance_checks_app_and_data_file(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        self.assertIsNone(launcher.running_instance(port, self.path))
        Path(self.path + ".url").write_text(f"http://127.0.0.1:{port}/\n")
        self.assertIsNone(launcher.running_instance(port, self.path))
        # Only http://127.0.0.1 URLs are trusted from the file.
        Path(self.path + ".url").write_text("http://evil.example/\n")
        with mock.patch.object(launcher, "_health") as health:
            health.return_value = None
            launcher.running_instance(port, self.path)
        self.assertEqual([c.args[0] for c in health.call_args_list],
                         [f"http://127.0.0.1:{port}/"])

    def test_bind_falls_back_to_a_free_port(self):
        taken = launcher.bind(0)
        self.addCleanup(taken.close)
        port = taken.getsockname()[1]
        with mock.patch("builtins.print"):
            sock = launcher.bind(port)
        self.addCleanup(sock.close)
        self.assertNotEqual(sock.getsockname()[1], port)
        self.assertEqual(sock.getsockname()[0], "127.0.0.1")

    def test_log_file_without_console(self):
        with mock.patch.object(sys, "stdout", None), \
                mock.patch.object(sys, "stderr", None):
            path = launcher.log_to_file_if_no_console()
            out = sys.stdout
            self.addCleanup(out.close)
        self.assertEqual(path, Path(self.dir) / "royalrumble.log")
        out.flush()
        self.assertIn("Royal Rumble Game started", path.read_text())

    def test_no_log_file_with_console(self):
        with mock.patch.object(sys, "stdout", io.StringIO()), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            self.assertIsNone(launcher.log_to_file_if_no_console())

    def test_log_is_trimmed(self):
        log = Path(self.dir) / "royalrumble.log"
        log.write_bytes(b"x" * 100 + b"\n" + b"y" * (launcher.LOG_MAX_BYTES + 10))
        launcher._trim_log(log)
        data = log.read_bytes()
        self.assertTrue(data.startswith(b"(older lines removed)\n"))
        self.assertLess(len(data), launcher.LOG_KEEP_BYTES + 100)


if __name__ == "__main__":
    unittest.main()
