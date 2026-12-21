"""The Rumbles bundled with the app, and adding them to a data file."""

import json
import os
import shutil
import tempfile
import unittest

from royalrumble import history, scoring
from royalrumble.game import Game


class HistoryTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="royalrumble_history_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "data.json")
        self.bundled = history.load_bundled()
        self.count = len(self.bundled["rumbles"])

    def prepare(self, names, event=None):
        with Game(self.path) as g:
            g.set_players(names)
            if event:
                g.create_rumble(event)

    def open(self):
        g = history.open_game(self.path)
        self.addCleanup(g.close)
        return g

    def test_1990_matches_the_spreadsheet(self):
        r = self.bundled["rumbles"][0]
        self.assertEqual(r["event"], "Royal Rumble 1990")
        self.assertEqual(self.bundled["players"], ["Eric", "Adam"])
        self.assertEqual(scoring.rumble_scores(r), [10, 10])
        self.assertEqual([scoring.wrestler_points(w) for w in r["wrestlers"]],
                         [0, 1, 2, 7, 0, 0, 2, 2, 0, 6])

    def test_new_install_is_caught_up_and_saved(self):
        g = self.open()
        self.assertEqual(g.players, self.bundled["players"])
        self.assertEqual(len(g.history()["rumbles"]), self.count)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), g.data)

    def test_added_only_once_even_after_edits(self):
        with history.open_game(self.path) as g:
            g.update_rumble(1, event="Renamed")
        g = self.open()
        self.assertEqual(len(g.rumbles()), self.count)
        self.assertEqual(g.rumble(1)["event"], "Renamed")

    def test_wrong_date_is_corrected(self):
        # 0.1.3 shipped the 1990 Rumble dated a day late.
        with history.open_game(self.path) as g:
            g.update_rumble(1, event="Renamed")
            g.data["rumbles"][0]["created"] = "2026-12-21T17:00:00Z"
            g.store.save()
        self.open()
        with open(self.path, encoding="utf-8") as f:
            rumbles = json.load(f)["rumbles"]
        self.assertEqual(len(rumbles), self.count)
        self.assertEqual(rumbles[0]["created"], "2026-12-20T17:00:00Z")
        self.assertEqual(rumbles[0]["event"], "Renamed")

    def test_existing_players_keep_their_rumbles(self):
        self.prepare(["eric", "Adam"], "Royal Rumble 1991")
        g = self.open()
        self.assertEqual(g.players, ["eric", "Adam"])
        self.assertEqual(g.current()["event"], "Royal Rumble 1991")
        self.assertEqual(g.current()["id"], 1)
        self.assertEqual(len(g.rumbles()), self.count + 1)

    def test_players_in_the_other_order(self):
        self.prepare(["Adam", "Eric"])
        with history.open_game(self.path) as g:
            owner = {w["name"]: g.players[w["player"]]
                     for w in g.rumble(1)["wrestlers"]}
        self.assertEqual(owner["Ultimate Warrior"], "Eric")
        self.assertEqual(owner["Hercules"], "Adam")
        self.assertEqual(len(self.open().rumbles()), self.count)

    def test_other_players_get_nothing(self):
        self.prepare(["Someone", "Else"])
        self.assertEqual(self.open().rumbles(), [])

    def test_unreadable_data_file_is_left_alone(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{broken")
        g = self.open()
        self.assertTrue(g.store.load_failed)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{broken")


if __name__ == "__main__":
    unittest.main()
