"""Stopping the server a while after the last open page closes."""

import threading
import time
import unittest

from royalrumble.presence import Presence

SHORT = 0.2  # seconds; the real countdown is a minute


class PresenceTest(unittest.TestCase):

    def setUp(self):
        self.stopped = threading.Event()
        self.p = Presence(SHORT, self.stopped.set)
        self.addCleanup(self.p.stop)

    def test_nothing_happens_before_a_page_opens(self):
        self.assertFalse(self.p.counting_down())
        self.assertFalse(self.stopped.wait(SHORT * 3))

    def test_stops_after_the_last_page_closes(self):
        self.p.connect()
        self.assertFalse(self.stopped.wait(SHORT * 2), "stopped with a page open")
        self.p.disconnect()
        self.assertTrue(self.p.counting_down())
        self.assertTrue(self.stopped.wait(SHORT * 10))
        self.assertTrue(self.p.should_stop())  # open streams end too

    def test_a_page_coming_back_cancels_the_countdown(self):
        # A reload: the old page disconnects, the new one connects.
        self.p.connect()
        self.p.disconnect()
        self.p.connect()
        self.assertFalse(self.p.counting_down())
        self.assertFalse(self.stopped.wait(SHORT * 3))

    def test_waits_for_every_page(self):
        self.p.connect()
        self.p.connect()
        self.p.disconnect()
        self.assertFalse(self.p.counting_down())
        self.assertFalse(self.stopped.wait(SHORT * 3))
        self.p.disconnect()
        self.assertTrue(self.stopped.wait(SHORT * 10))

    def test_quit_cancels_the_countdown(self):
        self.p.connect()
        self.p.disconnect()
        self.p.stop()
        self.assertTrue(self.p.should_stop())
        self.assertFalse(self.stopped.wait(SHORT * 3))

    def test_no_countdown_while_the_server_is_stopping(self):
        p = Presence(SHORT, self.stopped.set, is_stopping=lambda: True)
        self.assertTrue(p.should_stop())
        p.connect()
        p.disconnect()
        self.assertFalse(p.counting_down())

    def test_stops_only_once(self):
        calls = []
        p = Presence(SHORT, lambda: calls.append(1))
        p.connect()
        p.disconnect()
        time.sleep(SHORT * 4)
        p.connect()
        p.disconnect()  # streams ending as the server stops
        time.sleep(SHORT * 4)
        self.assertEqual(calls, [1])


if __name__ == "__main__":
    unittest.main()
