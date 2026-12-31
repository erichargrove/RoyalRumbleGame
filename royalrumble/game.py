"""The game: players, Rumbles, dealing and every rule about changing them.

The data model is the plain JSON of the data file (see PLAN.md, "Data
model"); scores are never stored, they come from ``scoring``. Every change
goes through ``Game``, which checks it, applies it and saves. A change that
breaks a rule raises ``GameError`` (its message is meant for the players)
and leaves the data untouched.
"""

import copy
import random
import unicodedata
from datetime import datetime, timezone

from . import scoring
from .store import DataFileError, JsonStore, StoreError, default_data_file

DATA_VERSION = 1

MIN_ENTRANTS = 10
MAX_ENTRANTS = 60
DEFAULT_ENTRANTS = 30
# How many entry numbers each player gets; chosen per Rumble in Setup.
MIN_NUMBERS = 1
MAX_NUMBERS = 10
DEFAULT_NUMBERS = 5
FINAL_FOUR_SIZE = 4
# The events (as name_key) that didn't have the default number of entrants.
EVENT_ENTRANTS = {"royal rumble 1988": 20, "royal rumble 2011": 40,
                  "greatest royal rumble": 50}

MAX_PLAYER_NAME = 30
MAX_WRESTLER_NAME = 60
MAX_LABEL = 40
MAX_EVENT = 60

STATUSES = ("setup", "live", "finished")
ELIMINATION_KINDS = ("plain", "opponent")

WRESTLER_KEYS = {"player", "number", "name", "non_roster", "eliminations",
                 "opponent_eliminations", "final_four", "winner", "out"}
RUMBLE_KEYS = {"id", "event", "label", "created", "entrants", "status", "winner",
               "wrestlers"}
# Optional, and only there when it isn't DEFAULT_NUMBERS (see set_numbers):
# versions before it refuse a file with keys they don't know, so they can
# open the file as long as every Rumble has the default count.
NUMBERS_KEY = "numbers_per_player"
TOP_KEYS = {"version", "players", "rumbles"}
# Optional top-level keys. A data file without "ranking" has never had a
# ranking, so the bundled one is added (see history.seed_ranking); an empty
# list is a ranking that was cleared and stays empty. "pool" (the Rumbles the
# picker draws from) works the same way.
OPTIONAL_TOP_KEYS = {"ranking", "ranking_next_id", "pool", "pool_next_id"}
RANKING_KEYS = {"id", "event", "label", "rumble_id"}
POOL_KEYS = {"id", "event", "label", "entrants"}
MOVE_DIRECTIONS = ("up", "down")


class GameError(StoreError):
    """A change was refused; the message is meant for the players."""

    status_code = 400


class NotFoundError(GameError):
    """No such Rumble or wrestler."""

    status_code = 404


class EmptyPoolError(GameError):
    """There is nothing to spin for."""

    status_code = 409


# -------------------------------------------------------------------- names

# Control characters, invisible format characters (zero-width spaces, bidi
# overrides), lone surrogates and line/paragraph separators.
_FORBIDDEN_CATEGORIES = {"Cc", "Cf", "Cs", "Zl", "Zp"}
_ZWJ = "\u200d"  # Allowed only between two non-ASCII characters (emoji).


def text_problem(text):
    """Why ``text`` can't be used as a name or label, or None if it can."""
    if not isinstance(text, str):
        return "Names must be text."
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return "Names can't contain broken (unpaired surrogate) characters."
    for i, ch in enumerate(text):
        if ch == _ZWJ:
            before = text[i - 1] if i > 0 else ""
            after = text[i + 1] if i + 1 < len(text) else ""
            if before > "\x7f" and after > "\x7f" and before != _ZWJ:
                continue
        if unicodedata.category(ch) in _FORBIDDEN_CATEGORIES:
            return ("Names can't contain control characters, line breaks or "
                    "invisible formatting characters.")
    return None


def clean_text(text, what, max_length, allow_empty=True):
    """NFC-normalize and strip typed text, or raise GameError."""
    problem = text_problem(text)
    if problem:
        raise GameError(problem)
    text = unicodedata.normalize("NFC", text).strip()
    problem = text_problem(text)
    if problem:
        raise GameError(problem)
    if not text and not allow_empty:
        raise GameError(f"Please enter a {what.lower()}.")
    if len(text) > max_length:
        raise GameError(f"{what}s can be at most {max_length} characters.")
    return text


def clean_event(event):
    """The event name (required), cleaned like other names."""
    if not isinstance(event, str):
        raise GameError("Please enter the event name, e.g. Royal Rumble 1997.")
    event = clean_text(event, "Event name", MAX_EVENT)
    if not event:
        raise GameError("Please enter the event name, e.g. Royal Rumble 1997.")
    return event


def name_key(name):
    return unicodedata.normalize("NFC", name.casefold())


def rank_key(event, label):
    """Event+label pairs that differ only in case are one ranking entry
    (and one pool entry)."""
    return (name_key(event), name_key(label))


def usual_entrants(event):
    """How many entrants an event had: 30, but for a few."""
    return EVENT_ENTRANTS.get(name_key(event), DEFAULT_ENTRANTS)


def full_name(e):
    """An entry's event and label, for messages."""
    return f"{e['event']} ({e['label']})" if e["label"] else e["event"]


# ------------------------------------------------------------------ dealing

def check_entrants(entrants):
    if not _is_int(entrants) or not MIN_ENTRANTS <= entrants <= MAX_ENTRANTS:
        raise GameError(f"The number of entrants must be a whole number from "
                        f"{MIN_ENTRANTS} to {MAX_ENTRANTS}.")
    return entrants


def max_numbers(entrants):
    """The most numbers each player can get: the two never share one."""
    return min(MAX_NUMBERS, entrants // 2)


def check_numbers(numbers, entrants):
    most = max_numbers(entrants)
    if not _is_int(numbers) or not MIN_NUMBERS <= numbers <= most:
        raise GameError(f"With {entrants} entrants, the numbers per player "
                        f"must be a whole number from {MIN_NUMBERS} to "
                        f"{most}.")
    return numbers


def numbers_per_player(r):
    """How many entry numbers each player has in Rumble ``r``."""
    return r.get(NUMBERS_KEY, DEFAULT_NUMBERS)


def set_numbers(r, numbers):
    """Store the count, or nothing when it is the default."""
    if numbers == DEFAULT_NUMBERS:
        r.pop(NUMBERS_KEY, None)
    else:
        r[NUMBERS_KEY] = numbers


def deal(entrants, rng, numbers=DEFAULT_NUMBERS):
    """Deal ``numbers`` different numbers from 1..entrants to each player,
    no overlap.

    Returns ``[numbers of player 0, numbers of player 1]``, each sorted.
    The same ``rng`` state always gives the same deal.
    """
    check_entrants(entrants)
    check_numbers(numbers, entrants)
    drawn = rng.sample(range(1, entrants + 1), 2 * numbers)
    return [sorted(drawn[:numbers]), sorted(drawn[numbers:])]


def new_wrestler(player, number):
    return {"player": player, "number": number, "name": "",
            "non_roster": False, "eliminations": 0,
            "opponent_eliminations": 0, "final_four": False, "winner": False,
            "out": False}


def dealt_wrestlers(entrants, rng, numbers=DEFAULT_NUMBERS):
    hands = deal(entrants, rng, numbers)
    return [new_wrestler(p, n) for p in scoring.PLAYERS for n in hands[p]]


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------- validation

def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _require(cond, message):
    if not cond:
        raise DataFileError(message)


def _check_keys(obj, keys, what):
    _require(isinstance(obj, dict), f"{what} must be an object")
    missing = keys - obj.keys()
    extra = obj.keys() - keys
    _require(not missing, f"{what} is missing {sorted(missing)}")
    _require(not extra, f"{what} has unknown keys {sorted(extra)}")


def _check_text(value, max_length, what, allow_empty=True):
    _require(isinstance(value, str), f"{what} must be text")
    _require(text_problem(value) is None, f"{what} has invalid characters")
    _require(len(value) <= max_length, f"{what} is too long")
    _require(allow_empty or value.strip(), f"{what} is empty")


def _check_wrestler(w, entrants, numbers, what):
    _check_keys(w, WRESTLER_KEYS, what)
    _require(w["player"] in scoring.PLAYERS and _is_int(w["player"]),
             f"{what}: player must be 0 or 1")
    _require(_is_int(w["number"]) and 1 <= w["number"] <= entrants,
             f"{what}: number must be from 1 to {entrants}")
    _check_text(w["name"], MAX_WRESTLER_NAME, f"{what}: name")
    for key in ("non_roster", "final_four", "winner", "out"):
        _require(isinstance(w[key], bool), f"{what}: {key} must be true/false")
    for key in ("eliminations", "opponent_eliminations"):
        _require(_is_int(w[key]) and 0 <= w[key] <= entrants - 1,
                 f"{what}: {key} must be from 0 to {entrants - 1}")
    _require(w["opponent_eliminations"] <= numbers,
             f"{what}: opponent_eliminations must be at most {numbers}")
    _require(w["opponent_eliminations"] <= w["eliminations"],
             f"{what}: opponent_eliminations is more than eliminations")
    _require(not w["winner"] or w["final_four"],
             f"{what}: a winner must be in the final four")


def check_rumble(r, what="rumble"):
    """Raise DataFileError unless ``r`` is a valid Rumble."""
    _check_keys({k: v for k, v in r.items() if k != NUMBERS_KEY}
                if isinstance(r, dict) else r, RUMBLE_KEYS, what)
    _require(_is_int(r["id"]) and r["id"] >= 1, f"{what}: bad id")
    what = f"rumble {r['id']}"
    _check_text(r["event"], MAX_EVENT, f"{what}: event", allow_empty=False)
    _check_text(r["label"], MAX_LABEL, f"{what}: label")
    _require(isinstance(r["created"], str) and len(r["created"]) <= 40,
             f"{what}: created must be text")
    _require(_is_int(r["entrants"])
             and MIN_ENTRANTS <= r["entrants"] <= MAX_ENTRANTS,
             f"{what}: entrants must be from {MIN_ENTRANTS} to {MAX_ENTRANTS}")
    numbers, most = numbers_per_player(r), max_numbers(r["entrants"])
    _require(_is_int(numbers) and MIN_NUMBERS <= numbers <= most,
             f"{what}: {NUMBERS_KEY} must be from {MIN_NUMBERS} to {most}")
    _require(r["status"] in STATUSES, f"{what}: unknown status")
    wrestlers = r["wrestlers"]
    _require(isinstance(wrestlers, list)
             and len(wrestlers) == 2 * numbers,
             f"{what}: must have {2 * numbers} wrestlers")
    for i, w in enumerate(wrestlers):
        _check_wrestler(w, r["entrants"], numbers, f"{what} wrestler {i + 1}")
    dealt = [w["number"] for w in wrestlers]
    _require(len(set(dealt)) == len(dealt),
             f"{what}: an entry number is dealt twice")
    for p in scoring.PLAYERS:
        _require(sum(w["player"] == p for w in wrestlers) == numbers,
                 f"{what}: each player must have {numbers} numbers")
    _require(sum(w["final_four"] for w in wrestlers) <= FINAL_FOUR_SIZE,
             f"{what}: more than {FINAL_FOUR_SIZE} in the final four")
    winners = [w for w in wrestlers if w["winner"]]
    _require(len(winners) <= 1, f"{what}: more than one winner")
    winner = r["winner"]
    if winners:
        _require(winner == {"player": winners[0]["player"],
                            "number": winners[0]["number"]},
                 f"{what}: winner does not match the winning wrestler")
    else:
        _require(winner is None, f"{what}: winner set but no wrestler won")
    if r["status"] == "setup":
        _require(all(w == new_wrestler(w["player"], w["number"])
                     for w in wrestlers),
                 f"{what}: still in setup but already has results")


def upgrade_data(data):
    """Bring data from an older version of the app up to date, in place.

    0.2.0 added each wrestler's ``out`` mark (eliminated from the match; a
    reminder on the page only, never scored): older files don't have it.
    A default count of numbers per player (only there if typed into the
    file by hand) is dropped, as it is never stored.
    Anything that isn't shaped as expected is left for validation to
    reject.
    """
    rumbles = data.get("rumbles") if isinstance(data, dict) else None
    for r in rumbles if isinstance(rumbles, list) else ():
        if not isinstance(r, dict):
            continue
        if _is_int(r.get(NUMBERS_KEY)):
            set_numbers(r, r[NUMBERS_KEY])
        wrestlers = r.get("wrestlers")
        for w in wrestlers if isinstance(wrestlers, list) else ():
            if isinstance(w, dict):
                w.setdefault("out", False)
    return data


def check_ranking(data):
    """Raise DataFileError unless the optional ranking section is valid."""
    if "ranking_next_id" in data:
        _require("ranking" in data, "ranking_next_id is set but no ranking")
    if "ranking" not in data:
        return
    ranking = data["ranking"]
    _require(isinstance(ranking, list), "ranking must be a list")
    rumbles = {r["id"]: r for r in data["rumbles"]}
    ids, keys, linked = set(), set(), set()
    for i, e in enumerate(ranking):
        what = f"ranking entry #{i + 1}"
        _check_keys(e, RANKING_KEYS, what)
        _require(_is_int(e["id"]) and e["id"] >= 1, f"{what}: bad id")
        _require(e["id"] not in ids, f"ranking id {e['id']} is used twice")
        ids.add(e["id"])
        _check_text(e["event"], MAX_EVENT, f"{what}: event", allow_empty=False)
        _check_text(e["label"], MAX_LABEL, f"{what}: label")
        _require(e["event"] == e["event"].strip()
                 and e["label"] == e["label"].strip(),
                 f"{what}: event and label must be trimmed")
        key = rank_key(e["event"], e["label"])
        _require(key not in keys,
                 f"{what}: {e['event']!r} {e['label']!r} is ranked twice")
        keys.add(key)
        rid = e["rumble_id"]
        if rid is not None:
            _require(_is_int(rid) and rid in rumbles,
                     f"{what}: rumble_id {rid!r} is not a saved Rumble")
            _require(rid not in linked, f"{what}: Rumble {rid} is ranked twice")
            linked.add(rid)
            r = rumbles[rid]
            _require(e["event"] == r["event"] and e["label"] == r["label"],
                     f"{what}: event and label differ from Rumble {rid}")
    if "ranking_next_id" in data:
        next_id = data["ranking_next_id"]
        _require(_is_int(next_id) and next_id > max(ids, default=0),
                 "ranking_next_id must be more than every ranking id")


def check_pool(data):
    """Raise DataFileError unless the optional pool section is valid."""
    if "pool_next_id" in data:
        _require("pool" in data, "pool_next_id is set but no pool")
    if "pool" not in data:
        return
    pool = data["pool"]
    _require(isinstance(pool, list), "pool must be a list")
    ids, keys = set(), set()
    for i, e in enumerate(pool):
        what = f"pool entry #{i + 1}"
        _check_keys(e, POOL_KEYS, what)
        _require(_is_int(e["id"]) and e["id"] >= 1, f"{what}: bad id")
        _require(e["id"] not in ids, f"pool id {e['id']} is used twice")
        ids.add(e["id"])
        _check_text(e["event"], MAX_EVENT, f"{what}: event", allow_empty=False)
        _check_text(e["label"], MAX_LABEL, f"{what}: label")
        _require(e["event"] == e["event"].strip()
                 and e["label"] == e["label"].strip(),
                 f"{what}: event and label must be trimmed")
        key = rank_key(e["event"], e["label"])
        _require(key not in keys,
                 f"{what}: {e['event']!r} {e['label']!r} is in the pool twice")
        keys.add(key)
        _require(e["entrants"] is None or (
            _is_int(e["entrants"])
            and MIN_ENTRANTS <= e["entrants"] <= MAX_ENTRANTS),
            f"{what}: entrants must be null or from {MIN_ENTRANTS} to "
            f"{MAX_ENTRANTS}")
    if "pool_next_id" in data:
        next_id = data["pool_next_id"]
        _require(_is_int(next_id) and next_id > max(ids, default=0),
                 "pool_next_id must be more than every pool id")


def pool_rows(data):
    """The pool as shown and exported: every entry with its entrant count
    (stored as null when it is the event's usual one)."""
    return [{**e, "entrants": e["entrants"] or usual_entrants(e["event"])}
            for e in data.get("pool", [])]


def validate_data(data):
    """The loaded JSON if it is a valid data file, else DataFileError.
    Data from an older version is upgraded first (``upgrade_data``)."""
    _require(isinstance(data, dict), "The data file must be an object")
    upgrade_data(data)
    _check_keys({k: v for k, v in data.items() if k not in OPTIONAL_TOP_KEYS},
                TOP_KEYS, "The data file")
    _require(data["version"] == DATA_VERSION and _is_int(data["version"]),
             f"Unknown data file version {data['version']!r}")
    players = data["players"]
    _require(isinstance(players, list) and len(players) in (0, 2),
             "players must be a list of two names (or empty)")
    for i, name in enumerate(players):
        _check_text(name, MAX_PLAYER_NAME, f"player {i + 1}",
                    allow_empty=False)
    if players:
        _require(name_key(players[0]) != name_key(players[1]),
                 "The two players have the same name")
    rumbles = data["rumbles"]
    _require(isinstance(rumbles, list), "rumbles must be a list")
    ids = set()
    for i, r in enumerate(rumbles):
        check_rumble(r, f"rumble #{i + 1}")
        _require(r["id"] not in ids, f"rumble id {r['id']} is used twice")
        ids.add(r["id"])
    _require(sum(r["status"] != "finished" for r in rumbles) <= 1,
             "More than one Rumble is unfinished")
    _require(players or not rumbles, "Rumbles exist but no players are set")
    check_ranking(data)
    check_pool(data)
    return data


def relink_ranking(data):
    """Keep the ranking in step with the Rumbles (run on every change).

    - An entry whose Rumble no longer exists (discarded) keeps its event
      and label and loses the link.
    - A linked entry takes its Rumble's event and label, so a renamed
      Rumble is renamed in the ranking too (the link is by id).
    - An entry without a link is linked to the finished Rumble with the
      same event and label (case-insensitive) that no other entry has;
      if several match, the most recent one (highest id).
    """
    ranking = data.get("ranking")
    if not ranking:
        return
    rumbles = {r["id"]: r for r in data["rumbles"]}
    for e in ranking:
        r = rumbles.get(e["rumble_id"])
        if r is None:
            e["rumble_id"] = None
        else:
            e["event"], e["label"] = r["event"], r["label"]
    linked = {e["rumble_id"] for e in ranking if e["rumble_id"] is not None}
    for e in ranking:
        if e["rumble_id"] is not None:
            continue
        key = rank_key(e["event"], e["label"])
        # "not in linked" can't exclude anything today: a linked entry has
        # its Rumble's name, and names are unique in the ranking. It keeps
        # one Rumble from ever getting two entries if that changes.
        match = max((r for r in data["rumbles"]
                     if r["status"] == "finished" and r["id"] not in linked
                     and rank_key(r["event"], r["label"]) == key),
                    key=lambda r: r["id"], default=None)
        if match is not None:
            e["rumble_id"] = match["id"]
            e["event"], e["label"] = match["event"], match["label"]
            linked.add(match["id"])


def drop_from_pool(data, keys):
    """Remove the pool entries with these ``rank_key``s: they have been
    watched. No id is ever used again, even when it was the highest."""
    pool = data.get("pool")
    if not pool:
        return
    data.setdefault("pool_next_id", max(e["id"] for e in pool) + 1)
    data["pool"] = [e for e in pool
                    if rank_key(e["event"], e["label"]) not in keys]


def newly_ranked(before, after):
    """The ``rank_key``s a change ranked: entries added or renamed, and
    entries that got linked to another Rumble."""
    old = {rank_key(e["event"], e["label"]): e["rumble_id"]
           for e in before.get("ranking", [])}
    keys = set()
    for e in after.get("ranking", []):
        key = rank_key(e["event"], e["label"])
        if key not in old or e["rumble_id"] not in (None, old[key]):
            keys.add(key)
    return keys


def ranking_rows(data):
    """The ranking as shown and exported, best first: each entry with its
    ``position`` and, for a linked Rumble, what is read from it (status,
    scores, leader, winner), never copied, so it can't go stale."""
    rumbles = {r["id"]: r for r in data["rumbles"]}
    rows = []
    for i, e in enumerate(data.get("ranking", [])):
        row = {"position": i + 1, **e, "rumble": None}
        r = rumbles.get(e["rumble_id"])
        if r is not None:
            scores = scoring.rumble_scores(r)
            won = next((w for w in r["wrestlers"] if w["winner"]), None)
            row["rumble"] = {
                "status": r["status"], "scores": scores,
                "leader": scoring.leader(scores), "winner": r["winner"],
                "winner_name": won["name"] if won else ""}
        rows.append(row)
    return rows


def empty_data():
    return {"version": DATA_VERSION, "players": [], "rumbles": []}


# --------------------------------------------------------------------- game

class Game:
    """Players and Rumbles in one locked data file."""

    def __init__(self, data_file=None, rng=None, lock=True):
        self.rng = rng or random.Random()
        self.store = JsonStore(data_file or default_data_file(),
                               validate_data, empty_data, lock=lock)
        # Called after starting over, before the first save; returns whether
        # it changed (and so saved) anything. See history.open_game.
        self.on_start_over = None

    # ---------------------------------------------------------- plumbing

    @property
    def data(self):
        return self.store.data

    @property
    def data_file(self):
        return self.store.path

    def close(self):
        self.store.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def blocked(self):
        """Why nothing may be changed right now, or None."""
        if not self.store.load_failed:
            return None
        reason = ("The data file could not be loaded and saving is "
                  "disabled, so nothing can be changed.")
        if self.store.can_start_over():
            return (f"{reason} Start over (a copy of the file was kept), or "
                    f"close the app, fix the file and restart.")
        return (f"{reason} Close the app, fix the data file or move it out "
                f"of the way, then restart.")

    def _change(self, fn):
        """Run ``fn`` on a copy of the data; keep and save it if it worked.

        Returns ``(fn's result, saved)``. If the save fails the change is
        still kept in memory (and saved with the next change), so a tap is
        never lost; ``saved`` is False and ``store.last_save_error`` says
        why.
        """
        reason = self.blocked()
        if reason:
            raise GameError(reason)
        work = copy.deepcopy(self.store.data)
        result = fn(work)
        relink_ranking(work)
        # However it got ranked, a Rumble leaves the pool. Only what this
        # change ranked: one put back in the pool by hand later stays there.
        drop_from_pool(work, newly_ranked(self.store.data, work))
        validate_data(work)  # Never keep data the loader would refuse.
        self.store.data = work
        return result, self.store.save()

    def start_over(self):
        """After a failed load: drop it and start with an empty file."""
        self.store.start_over()
        if self.on_start_over is not None and self.on_start_over():
            return self.store.last_save_error is None
        return self.store.save()

    # ------------------------------------------------------------ reads

    @property
    def players(self):
        return list(self.data["players"])

    def rumbles(self):
        return self.data["rumbles"]

    def current(self):
        """The Rumble in setup or live, or None."""
        for r in self.data["rumbles"]:
            if r["status"] != "finished":
                return r
        return None

    @staticmethod
    def _find(data, rumble_id):
        for r in data["rumbles"]:
            if r["id"] == rumble_id:
                return r
        raise NotFoundError(f"There is no Rumble {rumble_id}.")

    def rumble(self, rumble_id):
        return self._find(self.data, rumble_id)

    @staticmethod
    def _wrestler(r, player, number):
        for w in r["wrestlers"]:
            if w["player"] == player and w["number"] == number:
                return w
        raise NotFoundError(f"That player has no number {number} in this "
                            f"Rumble.")

    def history(self):
        """Finished Rumbles (newest first) with scores, the same grouped by
        event name, and all-time totals."""
        finished = [r for r in self.data["rumbles"] if r["status"] == "finished"]
        rows = []
        for r in sorted(finished, key=lambda r: r["id"], reverse=True):
            scores = scoring.rumble_scores(r)
            won = next((w for w in r["wrestlers"] if w["winner"]), None)
            rows.append({"id": r["id"], "event": r["event"], "label": r["label"],
                         "created": r["created"], "entrants": r["entrants"],
                         NUMBERS_KEY: numbers_per_player(r),
                         "scores": scores, "leader": scoring.leader(scores),
                         "winner": r["winner"],
                         "winner_name": won["name"] if won else ""})
        return {"rumbles": rows,
                "events": scoring.event_totals(self.data["rumbles"]),
                "totals": scoring.all_time_totals(self.data["rumbles"])}

    # ---------------------------------------------------------- players

    def set_players(self, names):
        """Set (or rename) the two players. Returns ``(names, saved)``."""
        if not isinstance(names, (list, tuple)) or len(names) != 2:
            raise GameError("Enter exactly two player names.")
        cleaned = [clean_text(n, "Player name", MAX_PLAYER_NAME,
                              allow_empty=False) for n in names]
        if name_key(cleaned[0]) == name_key(cleaned[1]):
            raise GameError("The two players need different names.")

        def apply(data):
            data["players"] = cleaned
            return cleaned
        return self._change(apply)

    # ---------------------------------------------------------- rumbles

    def create_rumble(self, event, entrants=DEFAULT_ENTRANTS, label=""):
        """Create a Rumble in setup with freshly dealt numbers, always
        ``DEFAULT_NUMBERS`` each at first (see ``update_rumble``).

        ``event`` (required) is the Royal Rumble being watched, e.g. "Royal
        Rumble 1997"; history and stats are organized by it. ``label``
        (optional, e.g. "Men's") tells apart Rumbles of the same event.
        """
        event = clean_event(event)
        check_entrants(entrants)
        label = clean_text(label, "Label", MAX_LABEL)

        def apply(data):
            if not data["players"]:
                raise GameError("Enter the two player names first.")
            if any(r["status"] != "finished" for r in data["rumbles"]):
                raise GameError("Finish (or discard) the current Rumble "
                                "before starting a new one.")
            new_id = max((r["id"] for r in data["rumbles"]), default=0) + 1
            r = {"id": new_id, "event": event, "label": label,
                 "created": now_iso(),
                 "entrants": entrants, "status": "setup", "winner": None,
                 "wrestlers": dealt_wrestlers(entrants, self.rng)}
            data["rumbles"].append(r)
            return r
        return self._change(apply)

    def _in_status(self, r, *statuses, action):
        if r["status"] not in statuses:
            raise GameError(f"Can't {action}: this Rumble is {r['status']}.")

    def update_rumble(self, rumble_id, entrants=None, label=None, event=None,
                      numbers=None):
        """Change the event name or label (any time, even when finished:
        they don't change scores), or the entrant count or the ``numbers``
        per player (setup only; the numbers are dealt again). With too few
        entrants for the numbers per player, those are lowered to fit."""
        if entrants is not None:
            check_entrants(entrants)
        if label is not None:
            label = clean_text(label, "Label", MAX_LABEL)
        if event is not None:
            event = clean_event(event)

        def apply(data):
            r = self._find(data, rumble_id)
            if event is not None:
                r["event"] = event
            if label is not None:
                r["label"] = label
            self._check_rename_in_ranking(data, r)
            old = r["entrants"], numbers_per_player(r)
            total = old[0] if entrants is None else entrants
            each = (min(old[1], max_numbers(total)) if numbers is None
                    else check_numbers(numbers, total))
            if total != old[0]:
                self._in_status(r, "setup",
                                action="change the number of entrants")
            if each != old[1]:
                self._in_status(r, "setup",
                                action="change the numbers per player")
            if (total, each) != old:
                r["entrants"] = total
                set_numbers(r, each)
                r["wrestlers"] = dealt_wrestlers(total, self.rng, each)
            return r
        return self._change(apply)

    def discard_rumble(self, rumble_id):
        """Delete a Rumble that has not started yet."""
        def apply(data):
            r = self._find(data, rumble_id)
            self._in_status(r, "setup", action="discard it")
            data["rumbles"].remove(r)
            return r
        return self._change(apply)

    def redeal(self, rumble_id):
        def apply(data):
            r = self._find(data, rumble_id)
            self._in_status(r, "setup", action="re-deal the numbers")
            r["wrestlers"] = dealt_wrestlers(r["entrants"], self.rng,
                                             numbers_per_player(r))
            return r
        return self._change(apply)

    def start(self, rumble_id):
        def apply(data):
            r = self._find(data, rumble_id)
            self._in_status(r, "setup", action="start it")
            r["status"] = "live"
            return r
        return self._change(apply)

    def finish(self, rumble_id):
        """Finish a live Rumble. It has been watched now, so its entry (same
        event and label) leaves the pool in the same save; reopening it
        doesn't put the entry back."""
        def apply(data):
            r = self._find(data, rumble_id)
            self._in_status(r, "live", action="finish it")
            r["status"] = "finished"
            drop_from_pool(data, {rank_key(r["event"], r["label"])})
            return r
        return self._change(apply)

    def reopen(self, rumble_id):
        def apply(data):
            r = self._find(data, rumble_id)
            self._in_status(r, "finished", action="reopen it")
            if any(o["status"] != "finished" for o in data["rumbles"]):
                raise GameError("Finish (or discard) the current Rumble "
                                "before reopening another one.")
            r["status"] = "live"
            return r
        return self._change(apply)

    # -------------------------------------------------------- wrestlers

    def update_wrestler(self, rumble_id, player, number, name=None,
                        non_roster=None, final_four=None, winner=None,
                        out=None):
        """Change a wrestler's name and checkboxes (live Rumbles only).

        Ticking winner also ticks final four, and final four can't be
        cleared while winner is ticked. Only one winner per Rumble, and at
        most four wrestlers in the final four. ``out`` (eliminated from the
        match) only greys the wrestler out on the page: it never changes
        any points.
        """
        if name is not None:
            name = clean_text(name, "Wrestler name", MAX_WRESTLER_NAME)
        for key, value in (("non_roster", non_roster),
                           ("final_four", final_four), ("winner", winner),
                           ("out", out)):
            if value is not None and not isinstance(value, bool):
                raise GameError(f"{key} must be true or false.")
        if winner is True and final_four is False:
            raise GameError("The winner is always in the final four.")

        def apply(data):
            r = self._find(data, rumble_id)
            w = self._wrestler(r, player, number)
            self._in_status(r, "live", action="change wrestlers")
            if name is not None:
                w["name"] = name
            if non_roster is not None:
                w["non_roster"] = non_roster
            if out is not None:
                w["out"] = out
            if winner is not None and winner != w["winner"]:
                if winner:
                    current = r["winner"]
                    if current is not None:
                        raise GameError(
                            f"#{current['number']} is already the winner. "
                            f"Untick that one first.")
                    if not w["final_four"]:
                        self._check_final_four_room(r)
                    w["winner"] = w["final_four"] = True
                    r["winner"] = {"player": player, "number": number}
                else:
                    w["winner"] = False
                    r["winner"] = None
            if final_four is not None and final_four != w["final_four"]:
                if final_four:
                    self._check_final_four_room(r)
                elif w["winner"]:
                    raise GameError("The winner is always in the final four. "
                                    "Untick winner first.")
                w["final_four"] = final_four
            return w
        return self._change(apply)

    @staticmethod
    def _check_final_four_room(r):
        if sum(w["final_four"] for w in r["wrestlers"]) >= FINAL_FOUR_SIZE:
            raise GameError(f"The final four already has {FINAL_FOUR_SIZE} "
                            f"wrestlers. Untick one first.")

    def eliminate(self, rumble_id, player, number, kind, delta):
        """Add (+1) or take back (-1) one elimination.

        ``kind`` "plain" is an elimination of anyone (1 point); "opponent"
        is an elimination of the other player's wrestler, which counts as
        an elimination too (2 points). Counts never go below zero, the
        opponent count never exceeds the elimination count or the
        wrestlers the other player owns (the Rumble's numbers per player),
        and nobody can eliminate more than ``entrants - 1`` wrestlers.
        """
        if kind not in ELIMINATION_KINDS:
            raise GameError('kind must be "plain" or "opponent".')
        if not _is_int(delta) or delta not in (1, -1):
            raise GameError("delta must be +1 or -1.")

        def apply(data):
            r = self._find(data, rumble_id)
            w = self._wrestler(r, player, number)
            self._in_status(r, "live", action="change eliminations")
            elims, opp = w["eliminations"], w["opponent_eliminations"]
            if kind == "opponent":
                opp += delta
                elims += delta
                if opp < 0:
                    raise GameError("There is no elimination of the "
                                    "opponent's wrestler to take back.")
            else:
                elims += delta
                if delta < 0 and elims < opp:
                    if elims < 0:
                        raise GameError("There is no elimination to take back.")
                    raise GameError(
                        "All remaining eliminations are of the opponent's "
                        "wrestlers. Use the minus on that counter instead.")
            numbers = numbers_per_player(r)
            if opp > numbers:
                raise GameError(
                    f"The other player only has {numbers} "
                    f"wrestler{'' if numbers == 1 else 's'}, so nobody can "
                    f"eliminate more of them.")
            if elims > r["entrants"] - 1:
                raise GameError(f"A wrestler can't eliminate more than "
                                f"{r['entrants'] - 1} others.")
            w["eliminations"], w["opponent_eliminations"] = elims, opp
            return w
        return self._change(apply)

    # ---------------------------------------------------------- ranking

    def ranking(self):
        """The shared ranking, best first (see ``ranking_rows``)."""
        return ranking_rows(self.data)

    def ranked_rumbles(self):
        """Ids of the Rumbles that have a ranking entry."""
        return sorted(e["rumble_id"] for e in self.data.get("ranking", [])
                      if e["rumble_id"] is not None)

    @staticmethod
    def _check_rename_in_ranking(data, r):
        """A ranked Rumble can't be renamed to another entry's event and
        label: each pair is ranked only once."""
        key = rank_key(r["event"], r["label"])
        ranking = data.get("ranking", [])
        if not any(e["rumble_id"] == r["id"] for e in ranking):
            return
        for e in ranking:
            if e["rumble_id"] != r["id"] and rank_key(e["event"],
                                                      e["label"]) == key:
                raise GameError(
                    f"The ranking already has {full_name(e)} at #"
                    f"{ranking.index(e) + 1}, and this Rumble is ranked "
                    f"too. Remove one of them from the ranking first.")

    @staticmethod
    def _ranking_entry(data, entry_id):
        for i, e in enumerate(data.get("ranking", [])):
            if e["id"] == entry_id:
                return i, e
        raise NotFoundError(f"There is no ranking entry {entry_id}.")

    @staticmethod
    def _check_position(position, last):
        if not _is_int(position) or not 1 <= position <= last:
            raise GameError(f"The position must be a whole number from 1 "
                            f"to {last}.")

    def add_ranking(self, event=None, label=None, position=None,
                    rumble_id=None):
        """Add an entry at ``position`` (1 is the best; default: last), the
        rest move down. With ``rumble_id`` it is that finished Rumble (its
        event and label are used); without, a typed event and optional
        label, linked to a finished Rumble of that name if there is one.
        Returns ``(entry, saved)``."""
        if rumble_id is not None and not _is_int(rumble_id):
            raise GameError("rumble_id must be a whole number.")
        if event is not None:
            event = clean_event(event)
        elif rumble_id is None:
            clean_event(event)  # raises: the event name is required
        if label is not None:
            label = clean_text(label, "Label", MAX_LABEL)

        def apply(data):
            ranking = data.setdefault("ranking", [])
            if rumble_id is not None:
                r = self._find(data, rumble_id)
                if r["status"] != "finished":
                    raise GameError("Only a finished Rumble can be ranked.")
                # The duplicate-name check below would refuse it too; this
                # comes first for the clearer message.
                if any(e["rumble_id"] == rumble_id for e in ranking):
                    raise GameError("This Rumble is already in the ranking.")
                if (event is not None and name_key(event)
                        != name_key(r["event"])) or (
                        label is not None and name_key(label)
                        != name_key(r["label"])):
                    raise GameError("The event and label must be the "
                                    "Rumble's own.")
                new_event, new_label = r["event"], r["label"]
            else:
                new_event, new_label = event, label or ""
            key = rank_key(new_event, new_label)
            for i, e in enumerate(ranking):
                if rank_key(e["event"], e["label"]) == key:
                    raise GameError(f"{full_name(e)} is already ranked, at "
                                    f"#{i + 1}.")
            pos = len(ranking) + 1 if position is None else position
            self._check_position(pos, len(ranking) + 1)
            next_id = data.get("ranking_next_id",
                               max((e["id"] for e in ranking), default=0) + 1)
            entry = {"id": next_id, "event": new_event, "label": new_label,
                     "rumble_id": rumble_id}
            ranking.insert(pos - 1, entry)
            data["ranking_next_id"] = next_id + 1
            return entry
        return self._change(apply)

    def move_ranking(self, entry_id, position=None, direction=None):
        """Move an entry to ``position``, or one place ``up`` (better) or
        ``down``. Returns ``(entry, saved)``."""
        if (position is None) == (direction is None):
            raise GameError("Give either a position or a direction.")
        if direction is not None and direction not in MOVE_DIRECTIONS:
            raise GameError('direction must be "up" or "down".')

        def apply(data):
            i, e = self._ranking_entry(data, entry_id)
            ranking = data["ranking"]
            if direction == "up":
                if i == 0:
                    raise GameError("That one is already at the top.")
                pos = i
            elif direction == "down":
                if i == len(ranking) - 1:
                    raise GameError("That one is already at the bottom.")
                pos = i + 2
            else:
                self._check_position(position, len(ranking))
                pos = position
            ranking.pop(i)
            ranking.insert(pos - 1, e)
            return e
        return self._change(apply)

    def remove_ranking(self, entry_id):
        """Take an entry out of the ranking; the ones below move up. Its
        Rumble (if any) stays in History. Returns ``(entry, saved)``."""
        def apply(data):
            i, e = self._ranking_entry(data, entry_id)
            # The id is never used again, even when it was the highest.
            data.setdefault("ranking_next_id", max(
                x["id"] for x in data["ranking"]) + 1)
            data["ranking"].pop(i)
            return e
        return self._change(apply)

    def seed_ranking(self, entries):
        """Give a data file that never had a ranking (no ``ranking`` key)
        the bundled one: ``entries`` is a list of ``{"event", "label"}``,
        best first. A ranking that exists, even an empty one, is never
        touched. Returns how many entries were added."""
        if self.blocked() or "ranking" in self.data:
            return 0

        def apply(data):
            data["ranking"] = [
                {"id": i + 1, "event": e["event"], "label": e["label"],
                 "rumble_id": None} for i, e in enumerate(entries)]
            data["ranking_next_id"] = len(entries) + 1
            return len(entries)
        return self._change(apply)[0]

    # ------------------------------------------------------------- pool

    def pool(self):
        """The Rumbles still to watch, which the picker draws from."""
        return pool_rows(self.data)

    @staticmethod
    def _keep_next_pool_id(data):
        """Before removing entries: an id is never used again, even when it
        was the highest."""
        data.setdefault("pool_next_id", max(
            (e["id"] for e in data["pool"]), default=0) + 1)

    def spin_pool(self):
        """One entry of the pool, each equally likely. Changes nothing."""
        pool = self.pool()
        if not pool:
            raise EmptyPoolError("The pool is empty. Add a Rumble to it "
                                 "first.")
        return self.rng.choice(pool)

    def add_pool(self, event, label="", entrants=None):
        """Add a Rumble to the pool. ``entrants`` None means the
        event's usual count. Returns ``(entry, saved)``."""
        event = clean_event(event)
        label = clean_text(label, "Label", MAX_LABEL)
        if entrants is None:
            entrants = usual_entrants(event)
        else:
            check_entrants(entrants)

        def apply(data):
            pool = data.setdefault("pool", [])
            key = rank_key(event, label)
            for e in pool:
                if rank_key(e["event"], e["label"]) == key:
                    raise GameError(f"{full_name(e)} is already in the pool.")
            self._keep_next_pool_id(data)
            entry = {"id": data["pool_next_id"], "event": event,
                     "label": label, "entrants": entrants}
            pool.append(entry)
            data["pool_next_id"] += 1
            return entry
        return self._change(apply)

    def remove_pool(self, entry_id):
        """Take an entry out of the pool. Returns ``(entry, saved)``."""
        def apply(data):
            for i, e in enumerate(data.get("pool", [])):
                if e["id"] == entry_id:
                    self._keep_next_pool_id(data)
                    return data["pool"].pop(i)
            raise NotFoundError(f"There is no pool entry {entry_id}.")
        return self._change(apply)

    def seed_pool(self, entries):
        """Give a data file that never had a pool (no ``pool`` key) the
        bundled one: a list of ``{"event", "label", "entrants"}``. Rumbles
        the players already finished or ranked are left out: they have been
        watched. A pool that exists, even an empty one, is never touched.
        Returns how many entries were added."""
        if self.blocked() or "pool" in self.data:
            return 0

        def apply(data):
            seen = {rank_key(r["event"], r["label"]) for r in data["rumbles"]
                    if r["status"] == "finished"}
            seen |= {rank_key(e["event"], e["label"])
                     for e in data.get("ranking", [])}
            data["pool"] = [
                {"id": i + 1, "event": e["event"], "label": e["label"],
                 "entrants": e["entrants"]} for i, e in enumerate(entries)
                if rank_key(e["event"], e["label"]) not in seen]
            data["pool_next_id"] = len(entries) + 1
            return len(data["pool"])
        return self._change(apply)[0]
