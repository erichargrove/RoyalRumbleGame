"""Stop the server a while after the last open page goes away.

Each open page keeps one long-lived connection to ``/api/presence``. Closing
the tab or window drops it at once (unlike timer pings, which browsers slow
down in background tabs), so a page left open in the background is never
mistaken for a closed one. When the last page disconnects, a countdown
starts; a page connecting again (a reload, a second tab) cancels it. When it
runs out, ``on_idle`` is called, the same as the Quit button.

Nothing happens before the first page has connected, so a copy started with
``--no-browser`` waits for its page however long it takes.
"""

from __future__ import annotations

import threading

IDLE_SHUTDOWN_SECONDS = 60


class Presence:
    """Counts open pages and stops the server ``timeout`` seconds after the
    last one closed. ``on_idle`` runs on a timer thread."""

    def __init__(self, timeout: float, on_idle, is_stopping=lambda: False):
        self.timeout = timeout
        self.on_idle = on_idle
        self.is_stopping = is_stopping  # e.g. the server is shutting down
        self.lock = threading.Lock()
        self.pages = 0
        self.timer: threading.Timer | None = None
        self.stopping = threading.Event()  # set: open streams end now

    def connect(self):
        with self.lock:
            self.pages += 1
            self._cancel()

    def disconnect(self):
        with self.lock:
            self.pages = max(0, self.pages - 1)
            if self.pages == 0 and not self.should_stop():
                self._cancel()
                self.timer = threading.Timer(self.timeout, self._expire)
                self.timer.daemon = True
                self.timer.start()

    def stop(self):
        """The server is stopping: end open streams, cancel the countdown."""
        with self.lock:
            self.stopping.set()
            self._cancel()

    def should_stop(self):
        """Whether open streams should end (the server is stopping)."""
        return self.stopping.is_set() or self.is_stopping()

    def counting_down(self):
        with self.lock:
            return self.timer is not None

    def _cancel(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None

    def _expire(self):
        with self.lock:
            if self.pages or self.timer is None or self.stopping.is_set():
                return  # a page came back just in time, or already stopping
            self.timer = None
            self.stopping.set()
        print(f"No page open for {self.timeout:g} seconds: stopping.")
        self.on_idle()
