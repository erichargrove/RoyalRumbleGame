"""The Rumbles, the ranking and the pool that ship with the app (``data/``).

``data/history.json`` has the same format as the data file. Each start adds
the bundled Rumbles the player's data file doesn't have yet, so a new
install, or an update, is caught up. For the ones it does have, only the
date is corrected (it can't be edited in the app).

``data/ranking.json`` is the shared ranking, best first. It is added only
to a data file that has never had a ranking (no ``ranking`` key), so a
ranking that was cleared stays empty and a later release never reorders or
changes the players' own list.

``data/pool.json`` is the pool the Next Rumble picker draws from, added the
same way: only to a data file without a ``pool`` key.
"""

import copy
from pathlib import Path

from .game import (Game, check_pool, check_ranking, empty_data, name_key,
                   validate_data)
from .store import DataFileError, parse_json, say

HISTORY_FILE = Path(__file__).resolve().parent / "data" / "history.json"
RANKING_FILE = Path(__file__).resolve().parent / "data" / "ranking.json"
POOL_FILE = Path(__file__).resolve().parent / "data" / "pool.json"


def load_bundled(path=HISTORY_FILE):
    """The bundled history, checked like any data file."""
    return validate_data(parse_json(Path(path).read_text(encoding="utf-8")))


def load_bundled_ranking(path=RANKING_FILE):
    """The bundled ranking: a list of ``{"event", "label"}``, best first,
    checked like the ranking of a data file."""
    data = parse_json(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.keys() != {"ranking"} \
            or not isinstance(data["ranking"], list):
        raise DataFileError("ranking.json must be {\"ranking\": [...]}")
    entries = data["ranking"]
    for e in entries:
        if not isinstance(e, dict) or e.keys() != {"event", "label"}:
            raise DataFileError("Each bundled ranking entry needs exactly "
                                "an event and a label")
    check_ranking({**empty_data(), "ranking": [
        {"id": i + 1, **e, "rumble_id": None} for i, e in enumerate(entries)]})
    return [{"event": e["event"], "label": e["label"]} for e in entries]


def load_bundled_pool(path=POOL_FILE):
    """The bundled pool: a list of ``{"event", "label", "entrants"}``,
    checked like the pool of a data file."""
    data = parse_json(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.keys() != {"pool"} \
            or not isinstance(data["pool"], list):
        raise DataFileError("pool.json must be {\"pool\": [...]}")
    entries = data["pool"]
    for e in entries:
        if not isinstance(e, dict) \
                or e.keys() != {"event", "label", "entrants"}:
            raise DataFileError("Each bundled pool entry needs exactly an "
                                "event, a label and entrants")
    check_pool({"pool": [{"id": i + 1, **e} for i, e in enumerate(entries)]})
    return entries


def _deal_key(rumble):
    """Identifies a Rumble by its dealt numbers, which never change once it
    has started (its names, results and event name can still be edited)."""
    return (rumble["entrants"],
            frozenset((w["player"], w["number"]) for w in rumble["wrestlers"]))


def _swap_players(rumble):
    for w in rumble["wrestlers"]:
        w["player"] = 1 - w["player"]
    if rumble["winner"] is not None:
        rumble["winner"]["player"] = 1 - rumble["winner"]["player"]


def add_bundled(game, bundled):
    """Add the finished Rumbles of ``bundled`` that ``game`` doesn't have.

    A data file without players gets the bundled ones. The same two players
    in the other order are matched by name; with any other names nothing is
    added, as the Rumbles aren't theirs. Rumbles already there only get the
    bundled date. Returns how many were added.
    """
    if game.blocked() or not bundled["players"]:
        return 0
    rumbles = [copy.deepcopy(r) for r in bundled["rumbles"]
               if r["status"] == "finished"]
    theirs = [name_key(n) for n in bundled["players"]]
    ours = [name_key(n) for n in game.players]
    if ours and ours == theirs[::-1]:
        for r in rumbles:
            _swap_players(r)
    elif ours and ours != theirs:
        return 0
    have = {_deal_key(r): r for r in game.rumbles()}
    missing = [r for r in rumbles if _deal_key(r) not in have]
    dates = {have[key]["id"]: r["created"] for r in rumbles
             if (key := _deal_key(r)) in have
             and have[key]["created"] != r["created"]}
    if not missing and not dates:
        return 0

    def apply(data):
        if not data["players"]:
            data["players"] = list(bundled["players"])
        for r in data["rumbles"]:
            r["created"] = dates.get(r["id"], r["created"])
        next_id = max((r["id"] for r in data["rumbles"]), default=0) + 1
        for i, r in enumerate(sorted(missing, key=lambda r: r["id"])):
            r["id"] = next_id + i
            data["rumbles"].append(r)
        return len(missing)
    return game._change(apply)[0]


def open_game(data_file=None):
    """Open the game with the bundled Rumbles and, for a data file that
    never had them, the bundled ranking and pool added (what the app
    starts). The Rumbles come first, so the ranking links the bundled ones;
    the pool comes last, so it leaves out what is already in either."""
    game = Game(data_file)
    try:
        added = add_bundled(game, load_bundled())
        if added:
            say(f"Added {added} Rumble(s) that come with the app.")
    except Exception as e:  # noqa: BLE001 - the game works without them
        say(f"Could not add the Rumbles that come with the app: {e}")
    try:
        if game.seed_ranking(load_bundled_ranking()):
            say("Added the ranking that comes with the app.")
    except Exception as e:  # noqa: BLE001 - the game works without it
        say(f"Could not add the ranking that comes with the app: {e}")
    _add_bundled_pool(game)
    # The pool is the only way to start a Rumble, so a file that was started
    # over gets it straight away, not at the next launch.
    game.on_start_over = lambda: _add_bundled_pool(game)
    return game


def _add_bundled_pool(game):
    """Seed the pool; returns whether anything was changed (and saved)."""
    try:
        added = game.seed_pool(load_bundled_pool())
    except Exception as e:  # noqa: BLE001 - the game works without it
        say(f"Could not add the pool that comes with the app: {e}")
        return False
    if added:
        say(f"Added the pool of {added} Rumble(s) that comes with the app.")
    return bool(added)
