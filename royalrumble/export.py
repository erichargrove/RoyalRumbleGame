"""History export: a JSON copy of everything and CSVs for spreadsheets.

All are built from the data on demand (scores worked out by ``scoring``,
never stored). The Rumbles CSV has one row per wrestler of every finished
Rumble; the ranking CSV one row per ranking entry, best first.
"""

import csv
import io
from datetime import datetime

from . import __version__, scoring
from .game import (NUMBERS_KEY, numbers_per_player, pool_rows,
                   ranking_rows)

CSV_COLUMNS = [
    "rumble_id", "event", "label", "date", "created_utc", "entrants", "player", "number", "wrestler",
    "non_roster", "eliminations", "opponent_eliminations", "final_four",
    "winner", "points", "player_total", "rumble_won_by", "numbers_per_player",
]

# A cell starting with one of these is a formula in spreadsheet apps
# (CSV injection); such text gets a leading apostrophe.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _cell(value):
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def local_date(created, tz=None):
    """The date of a stored UTC timestamp in this computer's time zone (or
    ``tz``), the date History shows: a Rumble at 9 pm Eastern is stored as
    the next day in UTC."""
    try:
        when = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return str(created)[:10]
    if when.tzinfo is None:
        return when.date().isoformat()
    return when.astimezone(tz).date().isoformat()


def finished(data):
    return sorted((r for r in data["rumbles"] if r["status"] == "finished"),
                  key=lambda r: r["id"])


def to_json(data):
    """Players, every finished Rumble with its scores, the per-event
    totals, the all-time totals, the ranking and the pool."""
    players = data["players"]
    rumbles = []
    for r in finished(data):
        scores = scoring.rumble_scores(r)
        lead = scoring.leader(scores)
        rumbles.append({
            **r,
            NUMBERS_KEY: numbers_per_player(r),
            "scores": scores,
            "won_by": None if lead is None else players[lead],
            "wrestlers": [{**w, "points": scoring.wrestler_points(w)}
                          for w in r["wrestlers"]],
        })
    return {"app": "royalrumble", "version": __version__,
            "players": list(players), "rumbles": rumbles,
            "events": scoring.event_totals(data["rumbles"]),
            "totals": scoring.all_time_totals(data["rumbles"]),
            "ranking": ranking_json(data),
            "pool": pool_rows(data)}


def ranking_json(data):
    """The ranking for the JSON export. Like the rest of the export, only
    finished Rumbles count: a reopened (live) one has no result yet, so its
    entry keeps the link but ``rumble`` is null."""
    rows = ranking_rows(data)
    for row in rows:
        if row["rumble"] is not None and row["rumble"]["status"] != "finished":
            row["rumble"] = None
    return rows


def to_csv(data, tz=None):
    """The finished Rumbles as CSV text, one row per wrestler. ``date`` is
    the local date; ``created_utc`` the full stored timestamp."""
    players = data["players"]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for r in finished(data):
        scores = scoring.rumble_scores(r)
        lead = scoring.leader(scores)
        won_by = "tie" if lead is None else players[lead]
        for w in r["wrestlers"]:
            writer.writerow([_cell(v) for v in (
                r["id"], r["event"], r["label"], local_date(r["created"], tz),
                r["created"], r["entrants"],
                players[w["player"]], w["number"], w["name"], w["non_roster"],
                w["eliminations"], w["opponent_eliminations"],
                w["final_four"], w["winner"], scoring.wrestler_points(w),
                scores[w["player"]], won_by, numbers_per_player(r))])
    return out.getvalue()


def ranking_csv(data):
    """The ranking as CSV text, best first. Winner and scores are filled
    in for entries linked to a finished Rumble; ``rumble_winner`` is the
    winning wrestler (blank when neither player had them)."""
    players = data["players"] or ["Player 1", "Player 2"]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow([_cell(v) for v in (
        "position", "event", "label", "played_in_app", "rumble_winner",
        "rumble_winner_player", f"{players[0]} points",
        f"{players[1]} points", "won_by")])
    for row in ranking_rows(data):
        r = row["rumble"]
        if r is None or r["status"] != "finished":
            result = ["", "", "", "", ""]
        else:
            win = r["winner"]
            result = [
                "" if win is None else
                f"#{win['number']} {r['winner_name']}".strip(),
                "" if win is None else players[win["player"]],
                r["scores"][0], r["scores"][1],
                "tie" if r["leader"] is None else players[r["leader"]]]
        writer.writerow([_cell(v) for v in (
            row["position"], row["event"], row["label"],
            row["rumble"] is not None, *result)])
    return out.getvalue()
