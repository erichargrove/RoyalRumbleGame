"""All scoring rules, in one place. Scores are never stored.

For one player in one Rumble (see PLAN.md, "Scoring"):

- +1 per elimination by one of their wrestlers
- +1 extra per elimination of the other player's wrestler
- +5 per wrestler in the final four
- +10 if their wrestler wins the Rumble
- +2 once per non-roster wrestler

Everything here works on the plain dicts of the data file, so a score is
always worked out from the current data and fixing a mistake never leaves
a stale total.
"""

import unicodedata

ELIMINATION_POINTS = 1
OPPONENT_ELIMINATION_BONUS = 1
FINAL_FOUR_POINTS = 5
WINNER_POINTS = 10
NON_ROSTER_POINTS = 2

PLAYERS = (0, 1)


def wrestler_breakdown(w):
    """Points of one wrestler, by reason: a dict of ints plus ``total``."""
    parts = {
        "eliminations": w["eliminations"] * ELIMINATION_POINTS,
        "opponent_bonus": w["opponent_eliminations"] * OPPONENT_ELIMINATION_BONUS,
        "final_four": FINAL_FOUR_POINTS if w["final_four"] else 0,
        "winner": WINNER_POINTS if w["winner"] else 0,
        "non_roster": NON_ROSTER_POINTS if w["non_roster"] else 0,
    }
    parts["total"] = sum(parts.values())
    return parts


def wrestler_points(w):
    """Total points one wrestler earns for its player."""
    return wrestler_breakdown(w)["total"]


def player_score(rumble, player):
    """Total points of ``player`` (0 or 1) in ``rumble``."""
    return sum(wrestler_points(w) for w in rumble["wrestlers"]
               if w["player"] == player)


def rumble_scores(rumble):
    """``[score of player 0, score of player 1]``."""
    return [player_score(rumble, p) for p in PLAYERS]


def leader(scores):
    """Index of the player with more points, or None for a tie."""
    if scores[0] == scores[1]:
        return None
    return 0 if scores[0] > scores[1] else 1


def all_time_totals(rumbles):
    """Totals over the finished Rumbles, one dict per player.

    ``games_won`` counts Rumbles where the player scored more points (ties
    count for neither, see ``ties``); ``rumble_winners`` counts Rumbles the
    player's own wrestler won. Rumbles still in setup or live are left out
    until they are finished.
    """
    finished = [r for r in rumbles if r["status"] == "finished"]
    totals = [{"player": p, "games_won": 0, "rumble_winners": 0,
               "total_points": 0, "average": 0.0} for p in PLAYERS]
    ties = 0
    for r in finished:
        scores = rumble_scores(r)
        for p in PLAYERS:
            totals[p]["total_points"] += scores[p]
        lead = leader(scores)
        if lead is None:
            ties += 1
        else:
            totals[lead]["games_won"] += 1
        if r.get("winner") is not None:
            totals[r["winner"]["player"]]["rumble_winners"] += 1
    for t in totals:
        if finished:
            t["average"] = round(t["total_points"] / len(finished), 1)
    return {"rumbles": len(finished), "ties": ties, "players": totals}


def event_key(event):
    """Event names that differ only in case or Unicode form are one event."""
    return unicodedata.normalize("NFC", event.casefold())


def event_totals(rumbles):
    """Finished Rumbles grouped by event name, newest event first.

    Each group: ``event`` (as written on its newest Rumble), ``rumbles``
    (ids, newest first; e.g. the men's and women's Rumble of one event),
    ``points`` per player summed over them, ``won`` per player (Rumbles
    where they scored more) and ``ties``.
    """
    groups = {}
    for r in sorted((r for r in rumbles if r["status"] == "finished"),
                    key=lambda r: r["id"], reverse=True):
        g = groups.setdefault(event_key(r["event"]), {
            "event": r["event"], "rumbles": [], "points": [0, 0],
            "won": [0, 0], "ties": 0})
        g["rumbles"].append(r["id"])
        scores = rumble_scores(r)
        for p in PLAYERS:
            g["points"][p] += scores[p]
        lead = leader(scores)
        if lead is None:
            g["ties"] += 1
        else:
            g["won"][lead] += 1
    return list(groups.values())
