"""History export: a JSON copy of everything and a CSV for spreadsheets.

Both are built from the data on demand (scores worked out by ``scoring``,
never stored). The CSV has one row per wrestler of every finished Rumble.
"""

import csv
import io

from . import __version__, scoring

CSV_COLUMNS = [
    "rumble_id", "event", "label", "date", "entrants", "player", "number", "wrestler",
    "non_roster", "eliminations", "opponent_eliminations", "final_four",
    "winner", "points", "player_total", "rumble_won_by",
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


def finished(data):
    return sorted((r for r in data["rumbles"] if r["status"] == "finished"),
                  key=lambda r: r["id"])


def to_json(data):
    """Players, every finished Rumble with its scores, the per-event
    totals and the all-time totals."""
    players = data["players"]
    rumbles = []
    for r in finished(data):
        scores = scoring.rumble_scores(r)
        lead = scoring.leader(scores)
        rumbles.append({
            **r,
            "scores": scores,
            "won_by": None if lead is None else players[lead],
            "wrestlers": [{**w, "points": scoring.wrestler_points(w)}
                          for w in r["wrestlers"]],
        })
    return {"app": "royalrumble", "version": __version__,
            "players": list(players), "rumbles": rumbles,
            "events": scoring.event_totals(data["rumbles"]),
            "totals": scoring.all_time_totals(data["rumbles"])}


def to_csv(data):
    """The finished Rumbles as CSV text, one row per wrestler."""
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
                r["id"], r["event"], r["label"], r["created"][:10],
                r["entrants"],
                players[w["player"]], w["number"], w["name"], w["non_roster"],
                w["eliminations"], w["opponent_eliminations"],
                w["final_four"], w["winner"], scoring.wrestler_points(w),
                scores[w["player"]], won_by)])
    return out.getvalue()
