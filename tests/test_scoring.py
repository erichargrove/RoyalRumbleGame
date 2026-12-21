"""Scoring rules. Run with:  python -m unittest discover tests"""

import unittest

from royalrumble import scoring
from royalrumble.game import new_wrestler


def w(player, number, **kw):
    out = new_wrestler(player, number)
    out.update(kw)
    return out


def rumble(wrestlers, status="finished", winner=None, event="RR 1997",
           rid=1):
    return {"id": rid, "event": event, "label": "", "created": "",
            "entrants": 30,
            "status": status, "winner": winner, "wrestlers": wrestlers}


class WrestlerPointsTest(unittest.TestCase):

    def test_nothing_is_zero(self):
        self.assertEqual(scoring.wrestler_points(w(0, 1)), 0)

    def test_plain_elimination_is_one_point(self):
        self.assertEqual(scoring.wrestler_points(w(0, 1, eliminations=3)), 3)

    def test_opponent_elimination_is_two_points(self):
        a = w(0, 1, eliminations=1, opponent_eliminations=1)
        self.assertEqual(scoring.wrestler_points(a), 2)

    def test_final_four_winner_non_roster(self):
        self.assertEqual(scoring.wrestler_points(w(0, 1, final_four=True)), 5)
        self.assertEqual(scoring.wrestler_points(
            w(0, 1, final_four=True, winner=True)), 15)
        self.assertEqual(scoring.wrestler_points(w(0, 1, non_roster=True)), 2)

    def test_worked_example_from_plan(self):
        # 3 eliminations, one of the opponent's wrestler, final four: 9.
        a = w(0, 4, eliminations=3, opponent_eliminations=1, final_four=True)
        self.assertEqual(scoring.wrestler_points(a), 9)
        a["winner"] = True
        self.assertEqual(scoring.wrestler_points(a), 19)
        a["non_roster"] = True
        self.assertEqual(scoring.wrestler_points(a), 21)

    def test_breakdown_adds_up(self):
        a = w(0, 4, eliminations=3, opponent_eliminations=1, final_four=True,
              winner=True, non_roster=True)
        parts = scoring.wrestler_breakdown(a)
        self.assertEqual(parts, {"eliminations": 3, "opponent_bonus": 1,
                                 "final_four": 5, "winner": 10,
                                 "non_roster": 2, "total": 21})


class PlayerScoreTest(unittest.TestCase):

    def test_scores_are_per_player(self):
        r = rumble([w(0, 1, eliminations=2), w(0, 2, final_four=True),
                    w(1, 3, eliminations=1, opponent_eliminations=1),
                    w(1, 4, non_roster=True)])
        self.assertEqual(scoring.rumble_scores(r), [7, 4])

    def test_leader(self):
        self.assertEqual(scoring.leader([3, 1]), 0)
        self.assertEqual(scoring.leader([1, 3]), 1)
        self.assertIsNone(scoring.leader([2, 2]))


class AllTimeTotalsTest(unittest.TestCase):

    def test_empty(self):
        t = scoring.all_time_totals([])
        self.assertEqual(t["rumbles"], 0)
        self.assertEqual(t["ties"], 0)
        self.assertEqual([p["average"] for p in t["players"]], [0.0, 0.0])

    def test_totals_count_finished_only(self):
        won_by_0 = rumble([w(0, 1, final_four=True, winner=True),
                           w(1, 2, eliminations=1)],
                          winner={"player": 0, "number": 1})
        tie = rumble([w(0, 1, eliminations=2),
                      w(1, 2, final_four=True, winner=True,
                        eliminations=0)],
                     winner={"player": 1, "number": 2})
        tie["wrestlers"][0]["eliminations"] = 15
        live = rumble([w(0, 1, eliminations=9)], status="live")
        t = scoring.all_time_totals([won_by_0, tie, live])
        self.assertEqual(t["rumbles"], 2)
        self.assertEqual(t["ties"], 1)
        p0, p1 = t["players"]
        self.assertEqual(p0["games_won"], 1)
        self.assertEqual(p1["games_won"], 0)
        self.assertEqual(p0["rumble_winners"], 1)
        self.assertEqual(p1["rumble_winners"], 1)
        self.assertEqual(p0["total_points"], 30)
        self.assertEqual(p1["total_points"], 16)
        self.assertEqual(p0["average"], 15.0)
        self.assertEqual(p1["average"], 8.0)


class EventTotalsTest(unittest.TestCase):

    def test_grouped_by_event_newest_first(self):
        men = rumble([w(0, 1, eliminations=4), w(1, 2, eliminations=1)],
                     rid=1)
        women = rumble([w(0, 1, eliminations=1), w(1, 2, eliminations=3)],
                       event="rr 1997", rid=2)
        tie = rumble([w(0, 1, eliminations=2), w(1, 2, eliminations=2)],
                     event="RR 1998", rid=3)
        live = rumble([w(0, 1, eliminations=9)], status="live",
                      event="RR 1998", rid=4)
        out = scoring.event_totals([men, women, tie, live])
        self.assertEqual(out, [
            {"event": "RR 1998", "rumbles": [3], "points": [2, 2],
             "won": [0, 0], "ties": 1},
            {"event": "rr 1997", "rumbles": [2, 1], "points": [5, 4],
             "won": [1, 1], "ties": 0},
        ])


if __name__ == "__main__":
    unittest.main()
