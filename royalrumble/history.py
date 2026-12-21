"""The Rumbles that ship with the app (``data/history.json``).

``data/history.json`` has the same format as the data file. Each start adds
the bundled Rumbles the player's data file doesn't have yet, so a new
install, or an update, is caught up. For the ones it does have, only the
date is corrected (it can't be edited in the app).
"""

import copy
from pathlib import Path

from .game import Game, name_key, validate_data
from .store import parse_json, say

HISTORY_FILE = Path(__file__).resolve().parent / "data" / "history.json"


def load_bundled(path=HISTORY_FILE):
    """The bundled history, checked like any data file."""
    return validate_data(parse_json(Path(path).read_text(encoding="utf-8")))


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
    """Open the game with the bundled Rumbles added (what the app starts)."""
    game = Game(data_file)
    try:
        added = add_bundled(game, load_bundled())
        if added:
            say(f"Added {added} Rumble(s) that come with the app.")
    except Exception as e:  # noqa: BLE001 - the game works without them
        say(f"Could not add the Rumbles that come with the app: {e}")
    return game
