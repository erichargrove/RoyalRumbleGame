"""Start Royal Rumble Game: ``royalrumble`` (or ``python -m royalrumble``).

Starts the local server on 127.0.0.1 and opens the default browser.

Options:
  --port N        port to use (default 8766; if it is taken, a free one is used)
  --no-browser    do not open a browser (tests, headless runs)

Set ROYALRUMBLE_DATA_FILE to use a different data file.

Stop it with the page's Quit button or Ctrl+C; it also stops by itself a
minute after the last open page is closed. Starting it again while it
runs just opens the running copy in the browser. When there is no console
(for example started from a desktop shortcut with pythonw), output goes to
``royalrumble.log`` next to the data file; it is trimmed when it gets over
about 1 MB.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from . import presence as presence_mod
from .app import APP_ID, Session, create_app
from .history import open_game
from .presence import Presence
from .store import default_data_file

HOST = "127.0.0.1"
DEFAULT_PORT = 8766  # SaltyBet uses 8765, so both can run side by side.
LOG_FILE_NAME = "royalrumble.log"
URL_SUFFIX = ".url"  # <data file>.url: where the running copy listens
LOG_MAX_BYTES = 1_000_000
LOG_KEEP_BYTES = 200_000


def make_console_output_safe():
    """Never crash printing text the console can't show (e.g. emoji on a
    Windows code page): such characters are shown as "?" instead."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def _trim_log(path):
    """Keep only the newest LOG_KEEP_BYTES once the log is over LOG_MAX_BYTES."""
    try:
        if path.stat().st_size <= LOG_MAX_BYTES:
            return
        with open(path, "rb") as f:
            f.seek(-LOG_KEEP_BYTES, os.SEEK_END)
            tail = f.read()
        cut = tail.find(b"\n")
        tail = tail[cut + 1:] if cut != -1 else tail
        with open(path, "wb") as f:
            f.write(b"(older lines removed)\n" + tail)
    except OSError:
        pass


def log_to_file_if_no_console():
    """Send output to a log file when there is no console (stdout/stderr are
    None, e.g. under pythonw). Returns the log path, or None."""
    if sys.stdout is not None and sys.stderr is not None:
        return None
    path = Path(default_data_file()).with_name(LOG_FILE_NAME)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _trim_log(path)
        out = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        out, path = open(os.devnull, "w", encoding="utf-8"), None
    if sys.stdout is None:
        sys.stdout = out
    if sys.stderr is None:
        sys.stderr = out
    print(f"--- Royal Rumble Game started {time.strftime('%Y-%m-%d %H:%M:%S')} ---")
    return path


def _health(url):
    try:
        with urllib.request.urlopen(url + "api/health", timeout=1) as r:
            return json.load(r)
    except (OSError, ValueError):
        return None


def running_instance(port, data_file):
    """URL of a running copy using ``data_file``, or None.

    Looks where that copy said it listens (``<data file>.url``, in case it
    had to pick another port) and on ``port``. A URL only counts if the
    server there is this app with the same data file.
    """
    candidates = []
    try:
        saved = Path(data_file + URL_SUFFIX).read_text(encoding="utf-8").strip()
        if saved.startswith(f"http://{HOST}:"):
            candidates.append(saved.rstrip("/") + "/")
    except (OSError, UnicodeDecodeError):
        pass
    candidates.append(f"http://{HOST}:{port}/")
    for url in dict.fromkeys(candidates):
        info = _health(url)
        if info and info.get("app") == APP_ID and info.get("data_file") == data_file:
            return url
    return None


def _write_url(data_file, url):
    try:
        Path(data_file + URL_SUFFIX).write_text(url + "\n", encoding="utf-8")
    except OSError:
        pass  # Only a hint for a second launch.


def _remove_url(data_file, url):
    path = Path(data_file + URL_SUFFIX)
    try:
        if path.read_text(encoding="utf-8").strip() == url:
            path.unlink()
    except OSError:
        pass


def bind(port):
    """A listening socket on 127.0.0.1:``port``, or on a free port if taken."""
    for p in (port, 0):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":
            # Quick restarts while old connections linger in TIME_WAIT (on
            # Windows this option would allow port stealing).
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((HOST, p))
        except OSError:
            sock.close()
            if p == 0:
                raise
            print(f"Port {port} is in use; picking a free port instead.")
            continue
        sock.listen(128)
        return sock
    raise AssertionError("unreachable")


def port_number(text):
    """argparse type: a TCP port, 0 meaning any free port."""
    try:
        port = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError(
            f"{port} is not a port; use 1 to 65535 (or 0 for any free port)")
    return port


def main(argv=None) -> int:
    log_to_file_if_no_console()
    make_console_output_safe()
    parser = argparse.ArgumentParser(
        prog="royalrumble", description="Start Royal Rumble Game in your browser.")
    parser.add_argument("--port", type=port_number, default=DEFAULT_PORT,
                        help=f"port to listen on (default {DEFAULT_PORT})")
    parser.add_argument("--no-browser", action="store_true",
                        help="do not open the default browser")
    args = parser.parse_args(argv)

    session = Session(factory=open_game)
    print(f"Data file: {session.data_file}")
    if session.lock_error:
        # Most likely this app is already running: just show it.
        url = running_instance(args.port, session.data_file)
        if url:
            print(f"Royal Rumble Game is already running at {url}")
            if not args.no_browser:
                webbrowser.open(url)
            return 0
        print(session.lock_error)
        print("Starting anyway so the page can tell you; it can try again "
              "once the other copy is closed.")

    try:
        sock = bind(args.port)
    except OSError as e:
        print(f"Could not start the server: {e}", file=sys.stderr)
        session.close()
        return 1
    url = f"http://{HOST}:{sock.getsockname()[1]}/"

    def quit_server():
        server.should_exit = True

    # Stops the server a minute after the last open page closes; open
    # pages' streams also end when it stops some other way (Ctrl+C).
    presence = Presence(presence_mod.IDLE_SHUTDOWN_SECONDS, quit_server,
                        is_stopping=lambda: server.should_exit)
    config = uvicorn.Config(create_app(session=session, on_quit=quit_server,
                                       presence=presence),
                            log_level="warning",
                            # A backstop: don't wait forever for a page's
                            # stream to end when stopping.
                            timeout_graceful_shutdown=5)
    server = uvicorn.Server(config)

    # Note where this copy listens once it holds the data file, now or
    # after Try again on the page, so a second launch can find it.
    session.on_open = lambda: _write_url(session.data_file, url)

    def announce():
        while not server.started and not server.should_exit:
            time.sleep(0.05)
        if server.started:
            if session.game is not None:
                _write_url(session.data_file, url)
            print(f"Royal Rumble Game is running at {url}  "
                  f"(Quit button or Ctrl+C to stop)")
            if not args.no_browser:
                webbrowser.open(url)

    threading.Thread(target=announce, daemon=True).start()
    try:
        server.run(sockets=[sock])
    except KeyboardInterrupt:
        pass  # uvicorn re-raises Ctrl+C after shutting down cleanly
    finally:
        if session.game is not None:
            _remove_url(session.data_file, url)
        session.close()
    print("Royal Rumble Game stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
