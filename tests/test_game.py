"""Game rules: dealing, Rumble lifecycle, wrestler edits, data validation.

Every test works in a fresh temporary directory, never on a real data file.
"""

import copy
import json
import os
import random
import shutil
import tempfile
import unittest

from royalrumble import game as G
from royalrumble.game import Game, GameError, NotFoundError

EVENT = "Royal Rumble 1997"


class DealTest(unittest.TestCase):

    def test_five_unique_each_no_overlap_in_range(self):
        rng = random.Random(1)
        for entrants in (10, 20, 30, 40, 50, 60):
            for _ in range(200):
                a, b = G.deal(entrants, rng)
                self.assertEqual(len(a), 5)
                self.assertEqual(len(b), 5)
                self.assertEqual(len(set(a) | set(b)), 10)
                self.assertTrue(all(1 <= n <= entrants for n in a + b))
                self.assertEqual(a, sorted(a))
                self.assertEqual(b, sorted(b))

    def test_seeded_rng_is_reproducible(self):
        self.assertEqual(G.deal(30, random.Random(42)),
                         G.deal(30, random.Random(42)))

    def test_ten_entrants_uses_every_number(self):
        a, b = G.deal(10, random.Random(3))
        self.assertEqual(sorted(a + b), list(range(1, 11)))

    def test_other_counts(self):
        rng = random.Random(4)
        for entrants, numbers in ((10, 1), (10, 5), (20, 10), (60, 10)):
            a, b = G.deal(entrants, rng, numbers)
            self.assertEqual((len(a), len(b)), (numbers, numbers))
            self.assertEqual(len(set(a) | set(b)), 2 * numbers)
            self.assertTrue(all(1 <= n <= entrants for n in a + b))

    def test_count_bounds(self):
        for entrants, bad in ((30, 0), (30, 11), (30, -1), (10, 6), (13, 7),
                              (30, 5.0), (30, True), (30, "5"), (30, None)):
            with self.assertRaises(GameError, msg=(entrants, bad)):
                G.deal(entrants, random.Random(), bad)

    def test_entrant_bounds(self):
        for bad in (9, 61, 0, -1, 30.0, "30", True, None):
            with self.assertRaises(GameError, msg=repr(bad)):
                G.deal(bad, random.Random())


class GameTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="royalrumble_game_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "data.json")
        self.g = self.new_game()

    def new_game(self, seed=7):
        g = Game(self.path, rng=random.Random(seed))
        self.addCleanup(g.close)
        return g

    def reload(self):
        self.g.close()
        self.g = self.new_game()
        return self.g

    def disk(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def live(self, entrants=30, label=""):
        self.g.set_players(["Eric", "Friend"])
        r, saved = self.g.create_rumble(EVENT, entrants, label)
        self.assertTrue(saved)
        self.g.start(r["id"])
        return self.g.rumble(r["id"])

    def numbers(self, r, player):
        return [w["number"] for w in r["wrestlers"] if w["player"] == player]

    def wrestler(self, r, player, i=0):
        return self.numbers(self.g.rumble(r["id"]), player)[i]


class PlayersTest(GameTest):

    def test_set_and_rename(self):
        names, saved = self.g.set_players(["  Eric ", "Friend"])
        self.assertEqual(names, ["Eric", "Friend"])
        self.assertTrue(saved)
        self.g.set_players(["Eric", "Sam"])
        self.assertEqual(self.reload().players, ["Eric", "Sam"])

    def test_bad_names(self):
        for names in (["Eric"], ["A", "B", "C"], ["Eric", ""], ["Eric", "  "],
                      ["Eric", "eric"], ["Eric", "x" * 31], ["A\nB", "C"],
                      ["A\u200bB", "C"], [1, "B"], "AB"):
            with self.assertRaises(GameError, msg=repr(names)):
                self.g.set_players(names)
        self.assertEqual(self.g.players, [])

    def test_emoji_names_allowed(self):
        self.g.set_players(["Zoë 🥊", "👨\u200d👩\u200d👧"])
        self.assertEqual(self.reload().players[0], "Zoë 🥊")

    def test_rumble_needs_players(self):
        with self.assertRaises(GameError):
            self.g.create_rumble(EVENT)


class LifecycleTest(GameTest):

    def setUp(self):
        super().setUp()
        self.g.set_players(["Eric", "Friend"])

    def test_create_deals_numbers(self):
        r, _ = self.g.create_rumble(EVENT, 20, "Women's")
        self.assertEqual(r["status"], "setup")
        self.assertEqual(r["entrants"], 20)
        self.assertEqual(r["label"], "Women's")
        self.assertEqual(r["id"], 1)
        self.assertEqual(len(r["wrestlers"]), 10)
        self.assertTrue(all(1 <= w["number"] <= 20 for w in r["wrestlers"]))
        self.assertTrue(r["created"].endswith("Z"))
        self.assertEqual(self.disk()["rumbles"][0], r)

    def test_default_entrants_is_30(self):
        r, _ = self.g.create_rumble(EVENT)
        self.assertEqual(r["entrants"], 30)

    def test_bad_create(self):
        for entrants, label in ((9, ""), (61, ""), ("30", ""), (30, "x" * 41),
                                (30, "a\x00b"), (30, None)):
            with self.assertRaises(GameError):
                self.g.create_rumble(EVENT, entrants, label)
        self.assertEqual(self.g.rumbles(), [])

    def test_only_one_unfinished(self):
        self.g.create_rumble(EVENT)
        with self.assertRaises(GameError):
            self.g.create_rumble(EVENT)

    def test_redeal_only_in_setup(self):
        r, _ = self.g.create_rumble(EVENT)
        before = self.numbers(r, 0) + self.numbers(r, 1)
        r2, _ = self.g.redeal(r["id"])
        self.assertNotEqual(before, self.numbers(r2, 0) + self.numbers(r2, 1))
        self.g.start(r["id"])
        with self.assertRaises(GameError):
            self.g.redeal(r["id"])

    def test_change_entrants_only_in_setup(self):
        r, _ = self.g.create_rumble(EVENT, 30)
        r, _ = self.g.update_rumble(r["id"], entrants=10)
        self.assertEqual(r["entrants"], 10)
        self.assertTrue(all(w["number"] <= 10 for w in r["wrestlers"]))
        with self.assertRaises(GameError):
            self.g.update_rumble(r["id"], entrants=70)
        self.g.start(r["id"])
        with self.assertRaises(GameError):
            self.g.update_rumble(r["id"], entrants=20)
        # Same count as now is not a change.
        self.g.update_rumble(r["id"], entrants=10)

    def test_event_and_label_editable_any_time(self):
        r = self.live_rumble()
        self.g.update_rumble(r["id"], label=" Men's ")
        self.assertEqual(self.g.rumble(r["id"])["label"], "Men's")
        self.win(r)
        self.g.finish(r["id"])
        # Even when finished: they don't change any score.
        self.g.update_rumble(r["id"], label="", event=" Royal Rumble 1998 ")
        self.assertEqual(self.g.rumble(r["id"])["label"], "")
        self.assertEqual(self.reload().rumble(r["id"])["event"],
                         "Royal Rumble 1998")

    def test_event_is_required_and_cleaned(self):
        r, _ = self.g.create_rumble("  Royal Rumble 1997 ", 30, "Men's")
        self.assertEqual(r["event"], "Royal Rumble 1997")
        self.assertEqual(self.disk()["rumbles"][0]["event"], "Royal Rumble 1997")
        decomposed = "Re\u0301union"  # e + combining accent
        self.g.update_rumble(r["id"], event=decomposed)
        self.assertEqual(self.g.rumble(r["id"])["event"], "R\u00e9union")
        for bad in ("", "   ", 1997, "x" * 61, "Rumble\n97",
                    "Rumble\u200b97", "\ud800"):
            with self.assertRaises(GameError, msg=repr(bad)):
                self.g.update_rumble(r["id"], event=bad)
        self.g.discard_rumble(r["id"])
        for bad in ("", "  ", None, 1997, "x" * 61, "a\x00b"):
            with self.assertRaises(GameError, msg=repr(bad)):
                self.g.create_rumble(bad)
        self.assertEqual(self.g.rumbles(), [])
        self.g.create_rumble("x" * 60)  # the cap itself is fine

    def test_discard_only_in_setup(self):
        r, _ = self.g.create_rumble(EVENT)
        self.g.discard_rumble(r["id"])
        self.assertEqual(self.g.rumbles(), [])
        r = self.live_rumble()
        with self.assertRaises(GameError):
            self.g.discard_rumble(r["id"])

    def test_start_twice_refused(self):
        r = self.live_rumble()
        with self.assertRaises(GameError):
            self.g.start(r["id"])

    def test_finish_needs_live(self):
        r, _ = self.g.create_rumble(EVENT)
        with self.assertRaises(GameError):
            self.g.finish(r["id"])
        self.g.start(r["id"])
        self.win(r)
        r, _ = self.g.finish(r["id"])
        self.assertEqual(r["status"], "finished")
        self.assertIsNone(self.g.current())

    def test_finish_without_winner(self):
        # The Rumble may be won by a wrestler neither player holds.
        r = self.live_rumble()
        r, _ = self.g.finish(r["id"])
        self.assertEqual(r["status"], "finished")
        self.assertIsNone(r["winner"])
        self.assertIsNone(self.g.current())

    def test_finished_is_read_only_until_reopened(self):
        r = self.live_rumble()
        n = self.win(r)
        self.g.finish(r["id"])
        with self.assertRaises(GameError):
            self.g.eliminate(r["id"], 0, n, "plain", 1)
        with self.assertRaises(GameError):
            self.g.update_wrestler(r["id"], 0, n, name="X")
        self.g.reopen(r["id"])
        self.g.eliminate(r["id"], 0, n, "plain", 1)
        self.g.finish(r["id"])

    def test_reopen_refused_while_another_is_unfinished(self):
        r = self.live_rumble()
        self.win(r)
        self.g.finish(r["id"])
        self.g.create_rumble(EVENT)
        with self.assertRaises(GameError):
            self.g.reopen(r["id"])

    def test_reopen_only_finished(self):
        r = self.live_rumble()
        with self.assertRaises(GameError):
            self.g.reopen(r["id"])

    def test_history_by_event(self):
        # Men's and women's Rumbles of one event stay separate Rumbles but
        # are grouped under the event; case differences are one event.
        played = [("Royal Rumble 1997", "Men's", 0),
                  ("royal rumble 1997", "Women's", 1),
                  ("Royal Rumble 1998", "", 0)]
        for event, label, winner in played:
            r, _ = self.g.create_rumble(event, 30, label)
            self.g.start(r["id"])
            self.win(self.g.rumble(r["id"]), player=winner)
            self.g.finish(r["id"])
        h = self.g.history()
        self.assertEqual([(x["event"], x["label"]) for x in h["rumbles"]],
                         [("Royal Rumble 1998", ""),
                          ("royal rumble 1997", "Women's"),
                          ("Royal Rumble 1997", "Men's")])
        events = h["events"]
        self.assertEqual([e["event"] for e in events],
                         ["Royal Rumble 1998", "royal rumble 1997"])
        self.assertEqual(events[0]["rumbles"], [3])
        self.assertEqual(events[1]["rumbles"], [2, 1])
        self.assertEqual(events[1]["points"], [15, 15])
        self.assertEqual(events[1]["won"], [1, 1])
        self.assertEqual(events[0]["won"], [1, 0])

    def test_ids_keep_counting(self):
        r1 = self.live_rumble()
        self.win(r1)
        self.g.finish(r1["id"])
        r2, _ = self.g.create_rumble(EVENT)
        self.assertEqual(r2["id"], 2)

    def test_unknown_rumble(self):
        with self.assertRaises(NotFoundError):
            self.g.start(99)

    def live_rumble(self):
        r, _ = self.g.create_rumble(EVENT)
        self.g.start(r["id"])
        return self.g.rumble(r["id"])

    def win(self, r, player=0):
        n = self.wrestler(r, player)
        self.g.update_wrestler(r["id"], player, n, winner=True)
        return n


class WrestlerTest(GameTest):

    def setUp(self):
        super().setUp()
        self.r = self.live()
        self.id = self.r["id"]
        self.a = self.wrestler(self.r, 0, 0)
        self.b = self.wrestler(self.r, 0, 1)
        self.c = self.wrestler(self.r, 1, 0)

    def w(self, player, number):
        return self.g._wrestler(self.g.rumble(self.id), player, number)

    def test_eliminated_mark_never_changes_points(self):
        from royalrumble import scoring
        self.g.eliminate(self.id, 0, self.a, "plain", 1)
        self.g.update_wrestler(self.id, 0, self.a, final_four=True)
        before = scoring.rumble_scores(self.g.rumble(self.id))
        w, saved = self.g.update_wrestler(self.id, 0, self.a, out=True)
        self.assertTrue(w["out"])
        self.assertTrue(saved)
        self.assertEqual(scoring.rumble_scores(self.g.rumble(self.id)), before)
        self.assertFalse(self.w(0, self.b)["out"])  # only that wrestler
        # Kept on disk, and it can be undone.
        self.assertTrue(self.reload()._wrestler(self.g.rumble(self.id), 0, self.a)["out"])
        self.g.update_wrestler(self.id, 0, self.a, out=False)
        self.assertFalse(self.w(0, self.a)["out"])
        self.assertEqual(scoring.rumble_scores(self.g.rumble(self.id)), before)

    def test_eliminated_wrestler_can_still_be_corrected(self):
        self.g.update_wrestler(self.id, 1, self.c, out=True)
        self.g.eliminate(self.id, 1, self.c, "plain", 1)
        self.g.update_wrestler(self.id, 1, self.c, name="Fixed")
        self.assertEqual(self.w(1, self.c)["eliminations"], 1)

    def test_eliminated_mark_must_be_true_or_false(self):
        with self.assertRaises(GameError):
            self.g.update_wrestler(self.id, 0, self.a, out=1)

    def test_eliminated_mark_only_while_live(self):
        n = self.a
        self.g.update_wrestler(self.id, 0, n, winner=True)
        self.g.finish(self.id)
        with self.assertRaises(GameError):
            self.g.update_wrestler(self.id, 0, n, out=True)

    def test_edits_refused_in_setup(self):
        self.g.update_wrestler(self.id, 0, self.a, winner=True)
        self.g.finish(self.id)
        r, _ = self.g.create_rumble(EVENT)
        n = self.numbers(r, 0)[0]
        with self.assertRaises(GameError):
            self.g.update_wrestler(r["id"], 0, n, name="X")
        with self.assertRaises(GameError):
            self.g.eliminate(r["id"], 0, n, "plain", 1)

    def test_name_and_non_roster(self):
        self.g.update_wrestler(self.id, 0, self.a, name="  Big Star ",
                               non_roster=True)
        w = self.reload()._wrestler(self.g.rumble(self.id), 0, self.a)
        self.assertEqual(w["name"], "Big Star")
        self.assertTrue(w["non_roster"])
        self.g.update_wrestler(self.id, 0, self.a, name="")
        self.assertEqual(self.w(0, self.a)["name"], "")

    def test_bad_wrestler_edits(self):
        with self.assertRaises(GameError):
            self.g.update_wrestler(self.id, 0, self.a, name="x" * 61)
        with self.assertRaises(GameError):
            self.g.update_wrestler(self.id, 0, self.a, non_roster="yes")
        with self.assertRaises(NotFoundError):
            self.g.update_wrestler(self.id, 1, self.a, name="x")  # not theirs
        with self.assertRaises(NotFoundError):
            self.g.update_wrestler(self.id, 2, self.a, name="x")

    def test_winner_ticks_final_four(self):
        w, _ = self.g.update_wrestler(self.id, 0, self.a, winner=True)
        self.assertTrue(w["final_four"])
        self.assertEqual(self.g.rumble(self.id)["winner"],
                         {"player": 0, "number": self.a})

    def test_final_four_cannot_be_cleared_while_winner(self):
        self.g.update_wrestler(self.id, 0, self.a, winner=True)
        with self.assertRaises(GameError):
            self.g.update_wrestler(self.id, 0, self.a, final_four=False)
        with self.assertRaises(GameError):
            self.g.update_wrestler(self.id, 0, self.b, winner=True,
                                   final_four=False)
        # Both at once, winner first: fine.
        self.g.update_wrestler(self.id, 0, self.a, winner=False,
                               final_four=False)
        w = self.w(0, self.a)
        self.assertFalse(w["winner"] or w["final_four"])
        self.assertIsNone(self.g.rumble(self.id)["winner"])

    def test_one_winner(self):
        self.g.update_wrestler(self.id, 0, self.a, winner=True)
        with self.assertRaises(GameError):
            self.g.update_wrestler(self.id, 1, self.c, winner=True)
        self.g.update_wrestler(self.id, 0, self.a, winner=False)
        self.g.update_wrestler(self.id, 1, self.c, winner=True)
        self.assertEqual(self.g.rumble(self.id)["winner"],
                         {"player": 1, "number": self.c})
        # Clearing winner keeps final four.
        self.assertTrue(self.w(0, self.a)["final_four"])

    def test_at_most_four_in_final_four(self):
        r = self.g.rumble(self.id)
        all_w = [(w["player"], w["number"]) for w in r["wrestlers"]]
        for p, n in all_w[:4]:
            self.g.update_wrestler(self.id, p, n, final_four=True)
        p, n = all_w[4]
        with self.assertRaises(GameError):
            self.g.update_wrestler(self.id, p, n, final_four=True)
        with self.assertRaises(GameError):
            self.g.update_wrestler(self.id, p, n, winner=True)
        # One of the four can still win.
        self.g.update_wrestler(self.id, *all_w[0], winner=True)

    def test_eliminations_and_undo(self):
        e = self.g.eliminate
        e(self.id, 0, self.a, "plain", 1)
        e(self.id, 0, self.a, "opponent", 1)
        w = self.w(0, self.a)
        self.assertEqual((w["eliminations"], w["opponent_eliminations"]), (2, 1))
        e(self.id, 0, self.a, "opponent", -1)
        w = self.w(0, self.a)
        self.assertEqual((w["eliminations"], w["opponent_eliminations"]), (1, 0))
        e(self.id, 0, self.a, "plain", -1)
        with self.assertRaises(GameError):
            e(self.id, 0, self.a, "plain", -1)
        with self.assertRaises(GameError):
            e(self.id, 0, self.a, "opponent", -1)
        w = self.w(0, self.a)
        self.assertEqual((w["eliminations"], w["opponent_eliminations"]), (0, 0))

    def test_plain_minus_cannot_go_below_opponent_count(self):
        self.g.eliminate(self.id, 0, self.a, "opponent", 1)
        with self.assertRaises(GameError):
            self.g.eliminate(self.id, 0, self.a, "plain", -1)
        w = self.w(0, self.a)
        self.assertEqual((w["eliminations"], w["opponent_eliminations"]), (1, 1))

    def test_elimination_cap(self):
        for _ in range(29):
            self.g.eliminate(self.id, 0, self.a, "plain", 1)
        with self.assertRaises(GameError):
            self.g.eliminate(self.id, 0, self.a, "plain", 1)
        with self.assertRaises(GameError):
            self.g.eliminate(self.id, 0, self.a, "opponent", 1)

    def test_opponent_elimination_cap(self):
        # The other player owns only as many wrestlers as its numbers.
        for _ in range(G.DEFAULT_NUMBERS):
            self.g.eliminate(self.id, 0, self.a, "opponent", 1)
        with self.assertRaises(GameError):
            self.g.eliminate(self.id, 0, self.a, "opponent", 1)
        self.g.eliminate(self.id, 0, self.a, "plain", 1)
        w = self.w(0, self.a)
        self.assertEqual((w["eliminations"], w["opponent_eliminations"]),
                         (G.DEFAULT_NUMBERS + 1, G.DEFAULT_NUMBERS))

    def test_bad_elimination_args(self):
        for kind, delta in (("other", 1), ("plain", 2), ("plain", 0),
                            ("plain", True), ("plain", 1.0)):
            with self.assertRaises(GameError, msg=(kind, delta)):
                self.g.eliminate(self.id, 0, self.a, kind, delta)

    def test_refused_change_leaves_data_and_file(self):
        self.g.eliminate(self.id, 0, self.a, "plain", 1)
        before = copy.deepcopy(self.g.data)
        disk = self.disk()
        with self.assertRaises(GameError):
            self.g.update_wrestler(self.id, 0, self.a, name="ok",
                                   final_four=False, winner=True)
        self.assertEqual(self.g.data, before)
        self.assertEqual(self.disk(), disk)

    def test_scores_and_history(self):
        e = self.g.eliminate
        e(self.id, 0, self.a, "plain", 1)
        e(self.id, 0, self.a, "opponent", 1)
        self.g.update_wrestler(self.id, 0, self.a, winner=True)
        self.g.update_wrestler(self.id, 1, self.c, non_roster=True,
                               final_four=True)
        self.assertEqual(G.scoring.rumble_scores(self.g.rumble(self.id)),
                         [3 + 5 + 10, 2 + 5])
        self.assertEqual(self.g.history()["rumbles"], [])
        self.g.finish(self.id)
        h = self.g.history()
        self.assertEqual(h["rumbles"][0]["scores"], [18, 7])
        self.assertEqual(h["rumbles"][0]["leader"], 0)
        self.assertEqual(h["totals"]["players"][0]["games_won"], 1)

    def test_save_failure_keeps_change_in_memory(self):
        from unittest import mock
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            _, saved = self.g.eliminate(self.id, 0, self.a, "plain", 1)
        self.assertFalse(saved)
        self.assertIn("disk full", self.g.store.last_save_error)
        self.assertEqual(self.w(0, self.a)["eliminations"], 1)
        _, saved = self.g.eliminate(self.id, 0, self.a, "plain", 1)
        self.assertTrue(saved)
        self.assertEqual(self.reload()._wrestler(
            self.g.rumble(self.id), 0, self.a)["eliminations"], 2)


class ValidationTest(unittest.TestCase):
    """validate_data refuses anything the game itself could never write."""

    def good(self):
        rng = random.Random(5)
        r = {"id": 1, "event": "Royal Rumble 1997", "label": "",
             "created": "2026-01-31T01:00:00Z",
             "entrants": 30, "status": "live", "winner": None,
             "wrestlers": G.dealt_wrestlers(30, rng)}
        return {"version": 1, "players": ["A", "B"], "rumbles": [r]}

    def bad(self, change):
        data = self.good()
        change(data)
        with self.assertRaises(G.DataFileError):
            G.validate_data(data)

    def test_good_passes(self):
        G.validate_data(self.good())
        G.validate_data(G.empty_data())

    def test_files_from_before_the_eliminated_mark_load(self):
        # Data saved by 0.1.x has no "out" on its wrestlers.
        data = self.good()
        for w in data["rumbles"][0]["wrestlers"]:
            del w["out"]
        G.validate_data(data)
        self.assertTrue(all(w["out"] is False
                            for w in data["rumbles"][0]["wrestlers"]))

    def test_old_data_file_is_upgraded_on_disk(self):
        d = tempfile.mkdtemp(prefix="royalrumble_upgrade_test_")
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "data.json")
        data = self.good()
        for w in data["rumbles"][0]["wrestlers"]:
            del w["out"]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        with Game(path) as g:
            self.assertFalse(g.store.load_failed, g.store.load_error)
            n = g.rumbles()[0]["wrestlers"][0]["number"]
            g.update_wrestler(1, 0, n, out=True)
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)["rumbles"][0]["wrestlers"]
        self.assertTrue(saved[0]["out"])
        self.assertTrue(all(w["out"] is False for w in saved[1:]))

    def test_bad_files(self):
        def w0(d):
            return d["rumbles"][0]["wrestlers"][0]

        def r0(d):
            return d["rumbles"][0]
        cases = [
            lambda d: d.update(version=2),
            lambda d: d.update(extra=1),
            lambda d: d.pop("rumbles"),
            lambda d: d.update(players=["A"]),
            lambda d: d.update(players=["A", "a"]),
            lambda d: d.update(players=[]),  # rumbles without players
            lambda d: r0(d).update(entrants=5),
            lambda d: r0(d).update(event=""),
            lambda d: r0(d).update(event="  "),
            lambda d: r0(d).update(event=None),
            lambda d: r0(d).update(event="x" * 61),
            lambda d: r0(d).pop("event"),
            lambda d: r0(d).update(status="paused"),
            lambda d: r0(d).update(id=True),
            lambda d: r0(d)["wrestlers"].pop(),
            lambda d: w0(d).update(number=r0(d)["wrestlers"][1]["number"]),
            lambda d: w0(d).update(number=31),
            lambda d: w0(d).update(player=1),
            lambda d: w0(d).update(eliminations=-1),
            lambda d: w0(d).update(eliminations=1.5),
            lambda d: w0(d).update(opponent_eliminations=1),
            lambda d: w0(d).update(eliminations=6, opponent_eliminations=6),
            lambda d: w0(d).update(winner=True, final_four=True),  # no r.winner
            lambda d: w0(d).update(winner=True),
            lambda d: w0(d).update(final_four=1),
            lambda d: w0(d).update(out=1),
            lambda d: w0(d).update(out=None),
            lambda d: w0(d).update(name="x\x00"),
            lambda d: w0(d).pop("name"),
            lambda d: r0(d).update(winner={"player": 0, "number": 1}),
            lambda d: d["rumbles"].append(copy.deepcopy(r0(d))),
            lambda d: [w.update(final_four=True) for w in r0(d)["wrestlers"][:5]],
            lambda d: r0(d).update(status="setup") or w0(d).update(name="x"),
        ]
        for i, change in enumerate(cases):
            with self.subTest(i=i):
                self.bad(change)

    def test_count_of_numbers(self):
        for numbers in (1, 5, 10):
            data = self.with_count(numbers)
            r = G.validate_data(copy.deepcopy(data))["rumbles"][0]
            self.assertEqual(G.numbers_per_player(r), numbers)
        # The default typed into the file by hand is fine, but not kept.
        r = G.validate_data(self.with_count(5))["rumbles"][0]
        self.assertNotIn(G.NUMBERS_KEY, r)

    def test_no_count_means_five(self):
        data = self.with_count(5)
        del data["rumbles"][0][G.NUMBERS_KEY]
        r = G.validate_data(data)["rumbles"][0]
        self.assertEqual(G.numbers_per_player(r), 5)

    def test_bad_counts(self):
        for bad in (0, 11, -1, 5.0, 8.0, True, None, "5", [5]):
            data = self.with_count(5)
            data["rumbles"][0][G.NUMBERS_KEY] = bad
            with self.assertRaises(G.DataFileError, msg=repr(bad)):
                G.validate_data(data)
        # More than half the entrants, though the wrestlers match the count.
        data = self.with_count(6)
        for i, w in enumerate(data["rumbles"][0]["wrestlers"]):
            w["number"] = i + 1
        data["rumbles"][0]["entrants"] = 12
        G.validate_data(copy.deepcopy(data))
        data["rumbles"][0]["entrants"] = 11
        with self.assertRaises(G.DataFileError):
            G.validate_data(data)
        # The count doesn't match the wrestlers, or is missing.
        for change in (lambda r: r.update({G.NUMBERS_KEY: 7}),
                       lambda r: r.pop(G.NUMBERS_KEY)):
            data = self.with_count(8)
            change(data["rumbles"][0])
            with self.assertRaises(G.DataFileError):
                G.validate_data(data)

    def test_opponent_eliminations_follow_the_count(self):
        for numbers in (1, 10):
            data = self.with_count(numbers)
            w = data["rumbles"][0]["wrestlers"][0]
            w.update(eliminations=numbers, opponent_eliminations=numbers)
            G.validate_data(copy.deepcopy(data))
            w.update(eliminations=numbers + 1,
                     opponent_eliminations=numbers + 1)
            with self.assertRaises(G.DataFileError):
                G.validate_data(data)

    @staticmethod
    def with_count(numbers):
        """A data file with one live Rumble that states its count."""
        return {"version": 1, "players": ["A", "B"], "rumbles": [{
            "id": 1, "event": EVENT, "label": "", "created": "2026-01-01",
            "entrants": 30, "status": "live", "winner": None,
            G.NUMBERS_KEY: numbers,
            "wrestlers": G.dealt_wrestlers(30, random.Random(1), numbers)}]}

    def test_two_unfinished_refused(self):
        data = self.good()
        second = copy.deepcopy(data["rumbles"][0])
        second["id"] = 2
        data["rumbles"].append(second)
        with self.assertRaises(G.DataFileError):
            G.validate_data(data)


class NumbersPerPlayerTest(GameTest):
    """The count chosen in Setup."""

    # Every key version 0.3.1 accepts: it refuses a file with any other.
    OLD_TOP = {"version", "players", "rumbles", "ranking", "ranking_next_id",
               "pool", "pool_next_id"}
    OLD_RUMBLE = {"id", "event", "label", "created", "entrants", "status",
                  "winner", "wrestlers"}
    OLD_WRESTLER = {"player", "number", "name", "non_roster", "eliminations",
                    "opponent_eliminations", "final_four", "winner", "out"}

    def setUp(self):
        super().setUp()
        self.g.set_players(["Eric", "Friend"])
        self.id = self.g.create_rumble(EVENT)[0]["id"]

    def on_disk(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def new_keys(self):
        """The keys in the saved file that 0.3.1 doesn't know."""
        data = self.on_disk()
        found = data.keys() - self.OLD_TOP
        for r in data["rumbles"]:
            found |= r.keys() - self.OLD_RUMBLE
            for w in r["wrestlers"]:
                found |= w.keys() - self.OLD_WRESTLER
        return found

    def hands(self):
        r = self.g.rumble(self.id)
        return [[w["number"] for w in r["wrestlers"] if w["player"] == p]
                for p in (0, 1)]

    def play(self):
        self.g.start(self.id)
        self.g.finish(self.id)

    def test_default_adds_no_key_at_any_step(self):
        self.assertEqual(self.new_keys(), set())
        self.g.update_rumble(self.id, numbers=5)
        self.g.redeal(self.id)
        self.g.update_rumble(self.id, entrants=40)
        self.assertEqual(self.new_keys(), set())
        self.play()
        self.g.add_ranking(rumble_id=self.id, position=1)
        self.g.add_pool("Royal Rumble 1998")
        self.g.reopen(self.id)
        self.assertEqual(self.new_keys(), set())

    def test_key_goes_when_back_to_five(self):
        self.g.update_rumble(self.id, numbers=8)
        self.assertEqual(self.new_keys(), {G.NUMBERS_KEY})
        self.g.update_rumble(self.id, numbers=5)
        self.assertEqual(self.new_keys(), set())
        self.g.update_rumble(self.id, numbers=8)
        self.g.update_rumble(self.id, entrants=10)  # lowered to 5
        self.assertEqual(self.new_keys(), set())
        self.g.update_rumble(self.id, numbers=3)
        self.g.discard_rumble(self.id)
        self.assertEqual(self.new_keys(), set())

    def test_counts_deal_save_and_load(self):
        for numbers in (1, 5, 10):
            with self.subTest(numbers=numbers):
                self.g.update_rumble(self.id, numbers=numbers)
                a, b = self.hands()
                self.assertEqual((len(a), len(b)), (numbers, numbers))
                self.assertEqual(len(set(a + b)), 2 * numbers)
                self.play()
                before = copy.deepcopy(self.g.data)
                self.g.close()
                self.g = self.new_game()
                self.assertFalse(self.g.store.load_failed)
                self.assertEqual(self.g.data, before)
                row = self.g.history()["rumbles"][0]
                self.assertEqual(row[G.NUMBERS_KEY], numbers)
                # The next one starts at 5 again.
                r, _ = self.g.create_rumble(EVENT)
                self.assertEqual(G.numbers_per_player(r), 5)
                self.assertNotIn(G.NUMBERS_KEY, r)
                self.id = r["id"]

    def test_refused_counts(self):
        before = copy.deepcopy(self.g.data)
        for bad in (0, 11, -1, 5.0, True, "5"):
            with self.assertRaises(GameError, msg=repr(bad)):
                self.g.update_rumble(self.id, numbers=bad)
        with self.assertRaises(GameError):
            self.g.update_rumble(self.id, entrants=10, numbers=6)
        self.assertEqual(self.g.data, before)

    def test_redeal_keeps_the_count(self):
        self.g.update_rumble(self.id, numbers=7)
        before = self.hands()
        self.g.redeal(self.id)
        self.assertNotEqual(self.hands(), before)
        self.assertEqual([len(x) for x in self.hands()], [7, 7])

    def test_same_count_does_not_deal_again(self):
        before = self.hands()
        self.g.update_rumble(self.id, numbers=5, entrants=30)
        self.assertEqual(self.hands(), before)

    def test_entrants_lower_the_count_only_when_needed(self):
        self.g.update_rumble(self.id, numbers=8)
        self.g.update_rumble(self.id, entrants=20)
        self.assertEqual([len(x) for x in self.hands()], [8, 8])
        self.g.update_rumble(self.id, entrants=13)
        self.assertEqual([len(x) for x in self.hands()], [6, 6])
        self.g.update_rumble(self.id, entrants=30)
        self.assertEqual([len(x) for x in self.hands()], [6, 6])

    def test_locked_once_started(self):
        self.g.start(self.id)
        with self.assertRaises(GameError):
            self.g.update_rumble(self.id, numbers=6)
        self.g.finish(self.id)
        with self.assertRaises(GameError):
            self.g.update_rumble(self.id, numbers=6)
        self.g.update_rumble(self.id, label="Men's")

    def test_elimination_cap_follows_the_count(self):
        for numbers in (1, 10):
            with self.subTest(numbers=numbers):
                self.g.update_rumble(self.id, numbers=numbers)
                self.g.start(self.id)
                n = self.hands()[0][0]
                for _ in range(numbers):
                    self.g.eliminate(self.id, 0, n, "opponent", 1)
                with self.assertRaisesRegex(
                        GameError, r"only has (1 wrestler|10 wrestlers),"):
                    self.g.eliminate(self.id, 0, n, "opponent", 1)
                self.g.eliminate(self.id, 0, n, "plain", 1)
                self.g.finish(self.id)
                self.id = self.g.create_rumble(EVENT)[0]["id"]


if __name__ == "__main__":
    unittest.main()
