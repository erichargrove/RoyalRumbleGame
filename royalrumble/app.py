"""FastAPI service over the game, plus the static web UI.

All rules live in ``game`` and ``scoring``; the routes only translate HTTP
to ``Game`` calls and the data to JSON. One ``Session`` holds the single
``Game`` (and with it the data file lock) for as long as the server runs.

The server is for this computer only: it listens on 127.0.0.1 (see
``__main__``), refuses other Host names (DNS rebinding) and refuses writes
sent from other web pages, as SaltyBet does.
"""

from __future__ import annotations

import asyncio
import threading
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (FileResponse, JSONResponse, PlainTextResponse,
                               Response, StreamingResponse)
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr

from . import __version__, export, scoring
from . import game as rules
from .game import Game, GameError
from .presence import Presence
from .store import (AlreadyRunningError, LockUnavailableError, StoreError,
                    default_data_file, say)

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Content types are set here, not guessed: on Windows, mimetypes reads the
# registry, which can map .js or .css to text/plain, and with nosniff the
# browser then refuses to run the page's script.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".json": "application/json",
    ".woff2": "font/woff2",
}

# The sound of the Next Rumble picker is the players' own file, next to the
# data file. It is never part of the app or the repository.
SPIN_SOUND = Path("sounds") / "spin.mp3"
MAX_SPIN_SOUND = 10 * 1024 * 1024  # bytes; the page keeps it in memory


class AppStaticFiles(StaticFiles):
    """StaticFiles with fixed content types and no-cache.

    no-cache makes the browser check with the server before using its copy
    (a cheap 304 when nothing changed), so a stale app.js never runs after
    an upgrade.
    """

    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope,
                                         status_code)
        response.headers["Cache-Control"] = "no-cache"
        if response.status_code != 304:
            response.headers["Content-Type"] = CONTENT_TYPES.get(
                Path(full_path).suffix.lower(), "application/octet-stream")
        return response
APP_ID = "royalrumble"
LOCAL_HOSTS = ("127.0.0.1", "localhost")

# No other page may show the app in a frame (so it can't be tricked into
# clicks), and pages are never cached stale.
SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class NotReadyError(Exception):
    """The data file is not open (e.g. another copy holds the lock)."""


# ------------------------------------------------------------------ views

def rumble_view(r, players):
    """A Rumble as the UI shows it: the stored data plus worked-out points."""
    wrestlers = []
    for w in r["wrestlers"]:
        wrestlers.append({**w, "points": scoring.wrestler_breakdown(w)})
    scores = scoring.rumble_scores(r)
    return {**r, rules.NUMBERS_KEY: rules.numbers_per_player(r),
            # The most it can be, for the choice in Setup.
            "max_numbers": rules.max_numbers(r["entrants"]),
            "wrestlers": wrestlers, "scores": scores,
            "leader": scoring.leader(scores), "players": list(players)}


class Session:
    """Owns the one Game and what the UI must be told about opening it.

    If another copy holds the data file lock, the server still starts so
    the page can say so; ``open()`` tries again.
    """

    def __init__(self, data_file=None, factory=Game):
        self.lock = threading.RLock()
        self._data_file = data_file
        self._factory = factory
        self.game = None
        self.lock_error = None
        self.startup_error = None
        # Set by the launcher: stops the server (the page's Quit button).
        self.on_quit = None
        # Set by the launcher: called when open() succeeds after failing
        # (Try again once the other copy is closed).
        self.on_open = None
        self._sound_too_big_logged = False
        self.open()

    @property
    def data_file(self):
        if self.game is not None:
            return self.game.data_file
        return str(self._data_file or default_data_file())

    def open(self):
        """Open the data file. Returns True if the game is ready."""
        with self.lock:
            if self.game is not None:
                return True
            self.lock_error = self.startup_error = None
            try:
                self.game = self._factory(data_file=self._data_file)
            except AlreadyRunningError as e:
                self.lock_error = str(e)
            except LockUnavailableError as e:
                self.startup_error = str(e)
            except Exception as e:  # noqa: BLE001 - shown in the UI
                traceback.print_exc()
                self.startup_error = f"{type(e).__name__}: {e}"
            if self.game is not None and self.on_open is not None:
                try:
                    self.on_open()
                except Exception:  # noqa: BLE001 - only a launcher hint
                    traceback.print_exc()
            return self.game is not None

    def close(self):
        with self.lock:
            if self.game is not None:
                self.game.close()
                self.game = None

    def require_game(self):
        if self.game is None:
            raise NotReadyError(self.lock_error or self.startup_error
                                or "The data file is not open.")
        return self.game

    def spin_sound(self):
        """The players' own spin sound, or None: no file, one that can't be
        read, or one that is too big (said once in the log)."""
        path = Path(self.data_file).parent / SPIN_SOUND
        try:
            if not path.is_file():
                return None
            path.open("rb").close()  # there, but can it be read?
            size = path.stat().st_size
        except OSError:
            return None
        if size <= MAX_SPIN_SOUND:
            return path
        if not self._sound_too_big_logged:
            self._sound_too_big_logged = True
            say(f"The spin sound is not used: {path} is over "
                f"{MAX_SPIN_SOUND // (1024 * 1024)} MB.")
        return None

    def status(self):
        g = self.game
        store = g.store if g else None
        return {
            "ready": g is not None,
            "data_file": self.data_file,
            "lock_error": self.lock_error,
            "startup_error": self.startup_error,
            "load_failed": bool(store and store.load_failed),
            "load_error": store.load_error if store else None,
            "corrupt_backup": store.corrupt_backup if store else None,
            "can_start_over": bool(store and store.can_start_over()),
            "blocked": g.blocked() if g else None,
            "last_save_error": store.last_save_error if store else None,
            "can_quit": self.on_quit is not None,
        }

    def snapshot(self):
        g = self.game
        players, current, totals = [], None, None
        ranked = []
        if g is not None:
            players = g.players
            # So the result card shows "Rank this Rumble" or "View ranking".
            ranked = g.ranked_rumbles()
            r = g.current()
            current = rumble_view(r, players) if r else None
            totals = scoring.all_time_totals(g.rumbles())
        return {
            "app": APP_ID,
            "version": __version__,
            "status": self.status(),
            "players": players,
            "current": current,
            "totals": totals,
            "ranked_rumbles": ranked,
            # So the page only asks for the sound when there is one.
            "spin_sound": self.spin_sound() is not None,
            "limits": {
                "min_entrants": rules.MIN_ENTRANTS,
                "max_entrants": rules.MAX_ENTRANTS,
                "default_entrants": rules.DEFAULT_ENTRANTS,
                "min_numbers": rules.MIN_NUMBERS,
                "max_numbers": rules.MAX_NUMBERS,
                "default_numbers": rules.DEFAULT_NUMBERS,
                "max_player_name": rules.MAX_PLAYER_NAME,
                "max_wrestler_name": rules.MAX_WRESTLER_NAME,
                "max_label": rules.MAX_LABEL,
                "max_event": rules.MAX_EVENT,
                "final_four": rules.FINAL_FOUR_SIZE,
            },
            "points": {
                "elimination": scoring.ELIMINATION_POINTS,
                "opponent_bonus": scoring.OPPONENT_ELIMINATION_BONUS,
                "final_four": scoring.FINAL_FOUR_POINTS,
                "winner": scoring.WINNER_POINTS,
                "non_roster": scoring.NON_ROSTER_POINTS,
            },
        }


# --------------------------------------------------------------- requests

class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Players(Body):
    names: list[StrictStr]


class NewRumble(Body):
    event: StrictStr  # required, e.g. "Royal Rumble 1997"
    entrants: StrictInt = rules.DEFAULT_ENTRANTS
    label: StrictStr = ""


class RumbleChange(Body):
    event: StrictStr | None = None
    entrants: StrictInt | None = None
    numbers_per_player: StrictInt | None = None
    label: StrictStr | None = None


class WrestlerChange(Body):
    name: StrictStr | None = None
    non_roster: StrictBool | None = None
    final_four: StrictBool | None = None
    winner: StrictBool | None = None
    out: StrictBool | None = None  # eliminated from the match: display only


class Elimination(Body):
    kind: Literal["plain", "opponent"]
    delta: StrictInt  # +1 or -1; checked by the game


class NewRankingEntry(Body):
    event: StrictStr | None = None  # required unless rumble_id is given
    label: StrictStr | None = None
    position: StrictInt | None = None  # 1 is the best; default: last
    rumble_id: StrictInt | None = None


class RankingMove(Body):
    position: StrictInt | None = None
    direction: Literal["up", "down"] | None = None


class NewPoolEntry(Body):
    event: StrictStr
    label: StrictStr = ""
    entrants: StrictInt | None = None  # default: the usual count


class Confirm(Body):
    confirm: StrictBool = False


# -------------------------------------------------------------------- app

def create_app(session: Session | None = None, data_file=None,
               allowed_hosts=LOCAL_HOSTS, on_quit=None,
               presence: Presence | None = None) -> FastAPI:
    """Build the app. ``session`` defaults to a new Session on ``data_file``
    (None: the default location). ``on_quit`` is called when the page asks
    the server to stop; without it the Quit button is not offered.
    ``presence`` (from the launcher) stops the server once no page has been
    open for a while; without it, closing the page leaves it running."""
    owns_session = session is None
    if session is None:
        session = Session(data_file=data_file)
    if on_quit is not None:
        session.on_quit = on_quit

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            if owns_session:
                session.close()

    app = FastAPI(title="Royal Rumble Game", version=__version__,
                  lifespan=lifespan)
    app.state.session = session
    hosts = set(allowed_hosts)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        response = await local_checks(request, call_next)
        response.headers.update(SECURITY_HEADERS)
        return response

    async def local_checks(request: Request, call_next):
        # Other host names are refused (DNS rebinding), and so are writes
        # sent by other web pages: this server is only for this computer's
        # browser, on this app's own page.
        host = (request.headers.get("host") or "").rsplit(":", 1)[0]
        if host.strip("[]") not in hosts:
            return JSONResponse({"detail": "Unknown host."}, status_code=403)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Cross-site request refused."},
                                    status_code=403)
            if request.headers.get("sec-fetch-site") in ("cross-site",
                                                         "same-site"):
                return JSONResponse({"detail": "Cross-site request refused."},
                                    status_code=403)
        return await call_next(request)

    def locked_snapshot():
        with session.lock:
            return session.snapshot()

    # The handlers are async, so take the lock in a worker thread: a slow
    # save holding it must not stall the event loop and every request.
    @app.exception_handler(StoreError)
    async def _refused(_request, exc: StoreError):
        snap = await run_in_threadpool(locked_snapshot)
        return JSONResponse({"detail": str(exc), "state": snap},
                            status_code=getattr(exc, "status_code", 400))

    @app.exception_handler(RequestValidationError)
    async def _invalid(_request, exc: RequestValidationError):
        detail = "Invalid request: " + "; ".join(
            f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        return JSONResponse({"detail": detail}, status_code=400)

    @app.exception_handler(NotReadyError)
    async def _not_ready(_request, exc: NotReadyError):
        snap = await run_in_threadpool(locked_snapshot)
        return JSONResponse({"detail": str(exc), "state": snap},
                            status_code=503)

    @app.exception_handler(Exception)
    async def _unexpected(_request, exc: Exception):
        # Runs outside local_only, so the security headers are added here.
        traceback.print_exception(type(exc), exc, exc.__traceback__)
        return JSONResponse(
            {"detail": f"Something went wrong: {type(exc).__name__}: {exc}. "
                       "The details were printed in the terminal."},
            status_code=500, headers=SECURITY_HEADERS)

    def reply(saved=None, rumble=None):
        out = {"state": session.snapshot(), "saved": saved}
        if saved is False:
            out["save_error"] = session.game.store.last_save_error
        if rumble is not None:
            out["rumble"] = rumble_view(rumble, session.game.players)
        return out

    def change(rumble_id, call):
        """Run one Game change under the lock; reply with the new state
        and the changed Rumble (if it still exists)."""
        with session.lock:
            g = session.require_game()
            result, saved = call(g)
            rid = result["id"] if rumble_id is None else rumble_id
            r = next((r for r in g.rumbles() if r["id"] == rid), None)
            return reply(saved, r)

    # ---------------------------------------------------------- status

    @app.get("/api/health")
    def health():
        return {"app": APP_ID, "version": __version__,
                "data_file": session.data_file,
                "ready": session.game is not None}

    @app.get("/api/state")
    def state():
        with session.lock:
            return session.snapshot()

    @app.post("/api/session/retry")
    def retry():
        with session.lock:
            session.open()
            return reply()

    @app.post("/api/session/start-over")
    def start_over(body: Confirm):
        with session.lock:
            g = session.require_game()
            if not body.confirm:
                raise GameError("Confirm that you want to start over.")
            return reply(g.start_over())

    @app.post("/api/quit")
    def quit_app():
        if session.on_quit is None:
            return JSONResponse(
                {"detail": "This copy can't be stopped from the page. Stop "
                           "it where it was started (Ctrl+C)."},
                status_code=409)
        if presence is not None:
            presence.stop()  # open pages' streams end so the server can stop
        session.on_quit()
        return {"stopping": True}

    @app.get("/api/presence")
    async def page_presence(request: Request):
        """Held open by each page: the server notices when the last page
        closes (see ``presence``). Sends a comment line now and then; the
        page ignores it."""
        if presence is None:
            return Response(status_code=204)  # the page then stops asking

        async def stream():
            presence.connect()
            try:
                yield ": open\n\n"
                ticks = 0
                while not presence.should_stop():
                    await asyncio.sleep(0.5)
                    if await request.is_disconnected():
                        break
                    ticks += 1
                    if ticks % 30 == 0:  # every 15 s
                        yield ": ping\n\n"
            finally:
                presence.disconnect()

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    # --------------------------------------------------------- players

    @app.post("/api/players")
    def set_players(body: Players):
        with session.lock:
            _names, saved = session.require_game().set_players(body.names)
            return reply(saved)

    # --------------------------------------------------------- rumbles

    @app.post("/api/rumbles")
    def create_rumble(body: NewRumble):
        return change(None, lambda g: g.create_rumble(
            body.event, body.entrants, body.label))

    @app.get("/api/rumbles/{rumble_id}")
    def get_rumble(rumble_id: int):
        with session.lock:
            g = session.require_game()
            return rumble_view(g.rumble(rumble_id), g.players)

    @app.patch("/api/rumbles/{rumble_id}")
    def update_rumble(rumble_id: int, body: RumbleChange):
        return change(rumble_id, lambda g: g.update_rumble(
            rumble_id, entrants=body.entrants, label=body.label,
            event=body.event, numbers=body.numbers_per_player))

    @app.delete("/api/rumbles/{rumble_id}")
    def discard_rumble(rumble_id: int):
        return change(rumble_id, lambda g: g.discard_rumble(rumble_id))

    @app.post("/api/rumbles/{rumble_id}/redeal")
    def redeal(rumble_id: int):
        return change(rumble_id, lambda g: g.redeal(rumble_id))

    @app.post("/api/rumbles/{rumble_id}/start")
    def start(rumble_id: int):
        return change(rumble_id, lambda g: g.start(rumble_id))

    @app.post("/api/rumbles/{rumble_id}/finish")
    def finish(rumble_id: int):
        return change(rumble_id, lambda g: g.finish(rumble_id))

    @app.post("/api/rumbles/{rumble_id}/reopen")
    def reopen(rumble_id: int):
        return change(rumble_id, lambda g: g.reopen(rumble_id))

    # ------------------------------------------------------- wrestlers

    @app.patch("/api/rumbles/{rumble_id}/wrestlers/{player}/{number}")
    def update_wrestler(rumble_id: int, player: int, number: int,
                        body: WrestlerChange):
        fields = body.model_dump(exclude_none=True)
        return change(rumble_id, lambda g: g.update_wrestler(
            rumble_id, player, number, **fields))

    @app.post("/api/rumbles/{rumble_id}/wrestlers/{player}/{number}/eliminations")
    def eliminate(rumble_id: int, player: int, number: int, body: Elimination):
        return change(rumble_id, lambda g: g.eliminate(
            rumble_id, player, number, body.kind, body.delta))

    # --------------------------------------------------------- history

    @app.get("/api/history")
    def history():
        with session.lock:
            g = session.require_game()
            return {**g.history(), "players": g.players}

    @app.get("/api/export.json")
    def export_json():
        with session.lock:
            data = export.to_json(session.require_game().data)
        return JSONResponse(data, headers={
            "Content-Disposition": 'attachment; filename="royal-rumble-history.json"'})

    @app.get("/api/export.csv")
    def export_csv():
        with session.lock:
            text = export.to_csv(session.require_game().data)
        # A BOM so spreadsheet apps read names with accents or emoji right.
        return Response("\ufeff" + text, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition":
                                 'attachment; filename="royal-rumble-history.csv"'})

    # --------------------------------------------------------- ranking

    def ranking_reply(call):
        with session.lock:
            g = session.require_game()
            entry, saved = call(g)
            # Ranking a Rumble takes it out of the pool.
            return {**reply(saved), "ranking": g.ranking(), "entry": entry,
                    "pool": g.pool()}

    @app.get("/api/ranking")
    def ranking():
        with session.lock:
            g = session.require_game()
            return {"ranking": g.ranking(), "players": g.players}

    @app.post("/api/ranking")
    def add_ranking(body: NewRankingEntry):
        return ranking_reply(lambda g: g.add_ranking(
            event=body.event, label=body.label, position=body.position,
            rumble_id=body.rumble_id))

    @app.post("/api/ranking/{entry_id}/move")
    def move_ranking(entry_id: int, body: RankingMove):
        return ranking_reply(lambda g: g.move_ranking(
            entry_id, position=body.position, direction=body.direction))

    @app.delete("/api/ranking/{entry_id}")
    def remove_ranking(entry_id: int):
        return ranking_reply(lambda g: g.remove_ranking(entry_id))

    @app.get("/api/ranking.csv")
    def ranking_csv():
        with session.lock:
            text = export.ranking_csv(session.require_game().data)
        return Response("\ufeff" + text, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition":
                                 'attachment; filename="royal-rumble-ranking.csv"'})

    # ------------------------------------------------------------ pool

    def pool_reply(call):
        with session.lock:
            g = session.require_game()
            entry, saved = call(g)
            return {**reply(saved), "pool": g.pool(), "entry": entry}

    @app.get("/api/pool")
    def pool():
        with session.lock:
            return {"pool": session.require_game().pool()}

    @app.post("/api/pool")
    def add_pool(body: NewPoolEntry):
        return pool_reply(lambda g: g.add_pool(
            body.event, body.label, body.entrants))

    @app.delete("/api/pool/{entry_id}")
    def remove_pool(entry_id: int):
        return pool_reply(lambda g: g.remove_pool(entry_id))

    @app.post("/api/pool/spin")
    def spin_pool():
        """Pick the next Rumble; changes nothing. The pool it was drawn
        from comes along, so the page animates exactly that list."""
        with session.lock:
            g = session.require_game()
            return {"entry": g.spin_pool(), "pool": g.pool()}

    @app.get("/api/spin-sound")
    def spin_sound():
        """The players' own sound for a spin, if they added one. The path is
        fixed: nothing in the request has a say in it."""
        with session.lock:
            path = session.spin_sound()
        # Other sites can't use the reply (or tell it from the 404), so they
        # can't find out about the file. no-cache: a replaced file is heard
        # after a reload.
        headers = {"Cross-Origin-Resource-Policy": "same-origin",
                   "Cache-Control": "no-cache"}
        if path is None:
            return JSONResponse({"detail": "There is no spin sound."},
                                status_code=404, headers=headers)
        return FileResponse(path, media_type="audio/mpeg", headers=headers)

    # -------------------------------------------------------- frontend

    @app.get("/", include_in_schema=False)
    def index():
        page = STATIC_DIR / "index.html"
        if not page.exists():
            return PlainTextResponse("Royal Rumble Game: the web page is not "
                                     "built yet; the API is under /api.")
        return FileResponse(page, media_type=CONTENT_TYPES[".html"],
                            headers={"Cache-Control": "no-cache"})

    if STATIC_DIR.is_dir():
        app.mount("/static", AppStaticFiles(directory=STATIC_DIR),
                  name="static")
    return app
