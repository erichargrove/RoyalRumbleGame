"""The shared Rumble ranking: rules, the bundled ranking, linking, export
and the API.

Every test works on a data file in a fresh temporary directory.
"""

import copy
import csv
import io
import json
import os
import random
import shutil
import tempfile
import unittest
import warnings

from royalrumble import export, history
from royalrumble.game import Game, GameError, NotFoundError, validate_data
from royalrumble.store import DataFileError

try:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Using `httpx`")
        from fastapi.testclient import TestClient
    from royalrumble.app import Session, create_app
except ImportError:
    TestClient = None

BUNDLED = [("Royal Rumble 2025", "Men's"), ("Royal Rumble 1992", ""),
           ("Royal Rumble 2004", ""), ("Royal Rumble 1997", ""),
           ("Royal Rumble 1990", ""), ("Royal Rumble 2024", "Women's")]


def names(game_or_rows):
    rows = game_or_rows.ranking() if isinstance(game_or_rows, Game) \
        else game_or_rows
    return [(e["event"], e["label"]) for e in rows]


class TempDir(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="royalrumble_ranking_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "data.json")

    def disk(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def write(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)


class RankingTest(TempDir):
    """The rules, on a Game with two players and no bundled data."""

    def setUp(self):
        super().setUp()
        self.g = Game(self.path, rng=random.Random(5))
        self.addCleanup(self.g.close)
        self.g.set_players(["Eric", "Adam"])

    def play(self, event, label="", finish=True, winner=True):
        """A Rumble of ``event``; Eric's first wrestler wins it."""
        r, _ = self.g.create_rumble(event, 30, label)
        self.g.start(r["id"])
        n = min(w["number"] for w in r["wrestlers"] if w["player"] == 0)
        self.g.update_wrestler(r["id"], 0, n, name="Yokozuna",
                               winner=winner)
        self.g.eliminate(r["id"], 0, n, "opponent", 1)
        if finish:
            self.g.finish(r["id"])
        return r["id"], n

    def add(self, event, label="", **kw):
        return self.g.add_ranking(event=event, label=label, **kw)[0]

    def test_add_at_end_and_at_a_position(self):
        self.add("Royal Rumble 1992")
        self.add("Royal Rumble 2004")
        self.add("Royal Rumble 1997", position=1)
        self.add("Royal Rumble 2025", "Men's", position=3)
        self.assertEqual(names(self.g), [
            ("Royal Rumble 1997", ""), ("Royal Rumble 1992", ""),
            ("Royal Rumble 2025", "Men's"), ("Royal Rumble 2004", "")])
        self.assertEqual([e["position"] for e in self.g.ranking()],
                         [1, 2, 3, 4])
        self.assertEqual(self.disk()["ranking"], self.g.data["ranking"])

    def test_names_are_cleaned(self):
        e = self.add("  Royal Rumble 1992 ", " Men's ")
        self.assertEqual((e["event"], e["label"]),
                         ("Royal Rumble 1992", "Men's"))
        for bad in ("", "   ", "a" * 61, "Royal\u200bRumble", "Royal\nRumble"):
            with self.assertRaises(GameError):
                self.add(bad)
        with self.assertRaises(GameError):
            self.add("Royal Rumble 1993", "x" * 41)
        with self.assertRaises(GameError):
            self.g.add_ranking(label="Men's")  # no event

    def test_duplicates_are_refused(self):
        self.add("Royal Rumble 1992")
        self.add("Royal Rumble 2025", "Men's")
        for event, label in (("royal rumble 1992", ""),
                             ("ROYAL RUMBLE 2025", "men's")):
            with self.assertRaises(GameError) as cm:
                self.add(event, label)
            self.assertIn("already ranked", str(cm.exception))
        # The same event with another label is another entry.
        self.add("Royal Rumble 2025", "Women's")
        self.assertEqual(len(self.g.ranking()), 3)

    def test_positions_out_of_range(self):
        self.add("Royal Rumble 1992")
        for pos in (0, -1, 3, True, "1"):
            with self.assertRaises(GameError):
                self.add("Royal Rumble 2004", position=pos)
        self.add("Royal Rumble 2004", position=2)  # N + 1 is fine
        e = self.g.ranking()[0]
        for pos in (0, 3):
            with self.assertRaises(GameError):
                self.g.move_ranking(e["id"], position=pos)
        self.assertEqual(names(self.g), [("Royal Rumble 1992", ""),
                                         ("Royal Rumble 2004", "")])

    def test_move_up_and_down_at_the_ends(self):
        a, b, c = (self.add(f"Royal Rumble {y}") for y in (1990, 1991, 1992))
        with self.assertRaises(GameError):
            self.g.move_ranking(a["id"], direction="up")
        with self.assertRaises(GameError):
            self.g.move_ranking(c["id"], direction="down")
        self.g.move_ranking(c["id"], direction="up")
        self.assertEqual([e["id"] for e in self.g.ranking()],
                         [a["id"], c["id"], b["id"]])
        self.g.move_ranking(a["id"], direction="down")
        self.assertEqual([e["id"] for e in self.g.ranking()],
                         [c["id"], a["id"], b["id"]])
        self.g.move_ranking(b["id"], position=1)
        self.assertEqual([e["id"] for e in self.g.ranking()],
                         [b["id"], c["id"], a["id"]])
        for bad in ({}, {"position": 1, "direction": "up"},
                    {"direction": "left"}):
            with self.assertRaises(GameError):
                self.g.move_ranking(a["id"], **bad)
        with self.assertRaises(NotFoundError):
            self.g.move_ranking(99, direction="up")

    def test_remove_and_ids_are_never_reused(self):
        a = self.add("Royal Rumble 1990")
        b = self.add("Royal Rumble 1991")
        self.g.remove_ranking(b["id"])
        c = self.add("Royal Rumble 1992")
        self.assertNotEqual(c["id"], b["id"])
        self.g.remove_ranking(a["id"])
        self.g.remove_ranking(c["id"])
        self.assertEqual(self.g.ranking(), [])
        self.assertEqual(self.disk()["ranking"], [])
        d = self.add("Royal Rumble 1993")
        self.assertGreater(d["id"], c["id"])
        with self.assertRaises(NotFoundError):
            self.g.remove_ranking(a["id"])

    def test_rank_a_finished_rumble(self):
        rid, n = self.play("Royal Rumble 2026", "Men's")
        self.add("Royal Rumble 1992")
        e = self.g.add_ranking(rumble_id=rid, position=1)[0]
        self.assertEqual((e["event"], e["label"], e["rumble_id"]),
                         ("Royal Rumble 2026", "Men's", rid))
        row = self.g.ranking()[0]
        self.assertEqual(row["rumble"]["status"], "finished")
        self.assertEqual(row["rumble"]["scores"], [17, 0])
        self.assertEqual(row["rumble"]["leader"], 0)
        self.assertEqual(row["rumble"]["winner"], {"player": 0, "number": n})
        self.assertEqual(row["rumble"]["winner_name"], "Yokozuna")
        self.assertIsNone(self.g.ranking()[1]["rumble"])
        self.assertEqual(self.g.ranked_rumbles(), [rid])
        with self.assertRaises(GameError):
            self.g.add_ranking(rumble_id=rid)  # already ranked

    def test_only_finished_rumbles_can_be_ranked(self):
        rid, _ = self.play("Royal Rumble 2026", finish=False)
        with self.assertRaises(GameError) as cm:
            self.g.add_ranking(rumble_id=rid)
        self.assertIn("finished", str(cm.exception))
        with self.assertRaises(NotFoundError):
            self.g.add_ranking(rumble_id=99)
        # Typing its name adds a plain entry; it links once finished.
        self.add("Royal Rumble 2026")
        self.assertIsNone(self.g.ranking()[0]["rumble_id"])
        self.g.finish(rid)
        self.assertEqual(self.g.ranking()[0]["rumble_id"], rid)

    def test_rumble_id_with_other_names_is_refused(self):
        rid, _ = self.play("Royal Rumble 2026", "Men's")
        with self.assertRaises(GameError):
            self.g.add_ranking(rumble_id=rid, event="Royal Rumble 1992")
        self.g.add_ranking(rumble_id=rid, event="royal rumble 2026",
                           label="MEN'S")
        self.assertEqual(names(self.g), [("Royal Rumble 2026", "Men's")])

    def test_typed_entry_links_the_most_recent_finished_rumble(self):
        old, _ = self.play("Royal Rumble 1997")
        new, _ = self.play("royal rumble 1997")
        self.play("Royal Rumble 1997", "Women's")
        e = self.add("ROYAL RUMBLE 1997")
        self.assertEqual(e["rumble_id"], new)
        # The entry shows the Rumble's own spelling.
        self.assertEqual(e["event"], "royal rumble 1997")
        self.assertNotEqual(old, new)

    def test_rename_follows(self):
        rid, _ = self.play("Royal Rumble 2026", "Men's")
        self.g.add_ranking(rumble_id=rid)
        self.g.update_rumble(rid, event="Royal Rumble 2027", label="Women's")
        self.assertEqual(names(self.g), [("Royal Rumble 2027", "Women's")])
        self.assertEqual(self.disk()["ranking"][0]["event"],
                         "Royal Rumble 2027")
        self.assertEqual(self.g.ranking()[0]["rumble_id"], rid)

    def test_rename_onto_another_entry_is_refused(self):
        rid, _ = self.play("Royal Rumble 2026")
        self.g.add_ranking(rumble_id=rid)
        self.add("Royal Rumble 1992")
        with self.assertRaises(GameError) as cm:
            self.g.update_rumble(rid, event="royal rumble 1992")
        self.assertIn("already has", str(cm.exception))
        self.assertEqual(self.g.rumble(rid)["event"], "Royal Rumble 2026")

    def test_renaming_an_unranked_rumble_onto_an_entry_links_it(self):
        rid, _ = self.play("Royal Rumble 1929")  # a typo
        self.add("Royal Rumble 1992")
        self.g.update_rumble(rid, event="Royal Rumble 1992")
        self.assertEqual(self.g.ranking()[0]["rumble_id"], rid)

    def test_reopen_changes_nothing(self):
        rid, _ = self.play("Royal Rumble 2026")
        self.add("Royal Rumble 1992")
        self.g.add_ranking(rumble_id=rid, position=1)
        before = copy.deepcopy(self.g.data["ranking"])
        self.g.reopen(rid)
        self.assertEqual(self.g.data["ranking"], before)
        row = self.g.ranking()[0]
        self.assertEqual(row["rumble"]["status"], "live")
        self.g.finish(rid)
        self.assertEqual(self.g.data["ranking"], before)

    def test_discard_unlinks(self):
        # Only a Rumble in setup can be discarded, and those are never
        # ranked through the app, so link one by hand to check the rule.
        self.add("Royal Rumble 1992")
        r, _ = self.g.create_rumble("Royal Rumble 1992")
        self.g.store.data["ranking"][0]["rumble_id"] = r["id"]
        validate_data(self.g.data)
        self.g.discard_rumble(r["id"])
        self.assertEqual(self.g.data["ranking"], [
            {"id": 1, "event": "Royal Rumble 1992", "label": "",
             "rumble_id": None}])

    def test_unranked_data_file_has_no_ranking_key(self):
        self.play("Royal Rumble 2026")
        self.assertNotIn("ranking", self.disk())
        self.assertEqual(self.g.ranking(), [])
        self.assertEqual(self.g.ranked_rumbles(), [])

    def test_json_export(self):
        rid, _ = self.play("Royal Rumble 2026", "Men's")
        self.add("Royal Rumble 1992")
        self.g.add_ranking(rumble_id=rid, position=1)
        out = export.to_json(self.g.data)
        self.assertEqual([(e["position"], e["event"], e["rumble_id"])
                          for e in out["ranking"]],
                         [(1, "Royal Rumble 2026", rid),
                          (2, "Royal Rumble 1992", None)])
        self.assertEqual(out["ranking"][0]["rumble"]["scores"], [17, 0])

    def test_csv_export(self):
        rid, n = self.play("=Royal Rumble 2026", "Men's")
        tie, _ = self.play("Royal Rumble 2027", winner=False)
        self.add("Royal Rumble 1992")
        self.g.add_ranking(rumble_id=rid, position=1)
        self.g.add_ranking(rumble_id=tie)
        self.g.add_ranking(event="Royal Rumble 2025", label="Men's",
                           position=2)
        self.g.reopen(tie)
        text = export.ranking_csv(self.g.data)
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[0], [
            "position", "event", "label", "played_in_app", "rumble_winner",
            "rumble_winner_player", "Eric points", "Adam points", "won_by"])
        self.assertEqual(rows[1], [
            "1", "'=Royal Rumble 2026", "Men's", "yes", f"#{n} Yokozuna",
            "Eric", "17", "0", "Eric"])
        self.assertEqual(rows[2], ["2", "Royal Rumble 2025", "Men's", "no",
                                   "", "", "", "", ""])
        self.assertEqual(rows[3][:4], ["3", "Royal Rumble 1992", "", "no"])
        # A reopened (live) Rumble has no final result yet.
        self.assertEqual(rows[4], ["4", "Royal Rumble 2027", "", "yes",
                                   "", "", "", "", ""])
        self.assertEqual(len(rows), 5)
        self.assertTrue(text.endswith("\r\n"))
        # The Rumbles CSV is unchanged by the ranking.
        self.assertEqual(export.to_csv(self.g.data).splitlines()[0],
                         ",".join(export.CSV_COLUMNS))

    def test_case_only_label_rename_onto_another_entry_is_refused(self):
        rid, _ = self.play("Royal Rumble 2026", "Men's")
        self.g.add_ranking(rumble_id=rid)
        self.add("Royal Rumble 2026", "women's")
        with self.assertRaises(GameError):
            self.g.update_rumble(rid, label="Women's")
        self.assertEqual(self.g.rumble(rid)["label"], "Men's")
        self.assertEqual(names(self.g), [("Royal Rumble 2026", "Men's"),
                                         ("Royal Rumble 2026", "women's")])

    def test_remove_without_next_id_never_reuses_the_highest(self):
        a = self.add("Royal Rumble 1990")
        b = self.add("Royal Rumble 1991")
        # A file with a ranking but no ranking_next_id (e.g. hand-edited).
        self.g.store.data.pop("ranking_next_id")
        validate_data(self.g.data)
        self.g.remove_ranking(b["id"])
        c = self.add("Royal Rumble 1992")
        self.assertGreater(c["id"], b["id"])
        self.assertEqual([e["id"] for e in self.g.ranking()], [a["id"], c["id"]])

    def test_json_export_leaves_out_a_reopened_rumbles_result(self):
        rid, _ = self.play("Royal Rumble 2026")
        self.g.add_ranking(rumble_id=rid)
        self.g.reopen(rid)
        row = export.to_json(self.g.data)["ranking"][0]
        self.assertEqual(row["rumble_id"], rid)  # still linked
        self.assertIsNone(row["rumble"])         # but no result yet
        self.g.finish(rid)
        row = export.to_json(self.g.data)["ranking"][0]
        self.assertEqual(row["rumble"]["status"], "finished")


class RankingFileTest(TempDir):
    """An invalid ranking section is invalid data like any other."""

    def base(self):
        return {"version": 1, "players": ["Eric", "Adam"], "rumbles": [],
                "ranking": [{"id": 1, "event": "Royal Rumble 1992",
                             "label": "", "rumble_id": None}],
                "ranking_next_id": 2}

    def load(self, data):
        self.write(data)
        g = Game(self.path)
        self.addCleanup(g.close)
        return g

    def test_valid_file_loads(self):
        g = self.load(self.base())
        self.assertFalse(g.store.load_failed)
        self.assertEqual(names(g), [("Royal Rumble 1992", "")])

    def test_invalid_rankings_are_refused(self):
        entry = self.base()["ranking"][0]
        bad = [
            {"ranking": {}},
            {"ranking": [{**entry, "note": "x"}]},
            {"ranking": [{**entry, "id": 0}]},
            {"ranking": [entry, {**entry, "event": "Royal Rumble 1993"}]},
            {"ranking": [entry, {**entry, "id": 2,
                                 "event": "ROYAL RUMBLE 1992"}]},
            {"ranking": [{**entry, "event": ""}]},
            {"ranking": [{**entry, "event": " Royal Rumble 1992"}]},
            {"ranking": [{**entry, "label": "x" * 41}]},
            {"ranking": [{**entry, "event": "a\u0000b"}]},
            {"ranking": [{**entry, "rumble_id": 7}]},
            {"ranking": [{**entry, "rumble_id": "1"}]},
            {"ranking_next_id": 1},
            {"ranking_next_id": True},
        ]
        for change in bad:
            with self.subTest(change=change):
                data = {**self.base(), **change}
                with self.assertRaises(DataFileError):
                    validate_data(data)
        data = self.base()
        del data["ranking"]
        with self.assertRaises(DataFileError):
            validate_data(data)  # ranking_next_id without a ranking

    def linked_base(self):
        """A valid file with a finished Rumble and an entry linked to it."""
        with Game(self.path, rng=random.Random(2)) as g:
            g.set_players(["Eric", "Adam"])
            r, _ = g.create_rumble("Royal Rumble 2026", 30, "Men's")
            g.start(r["id"])
            g.finish(r["id"])
            g.add_ranking(rumble_id=r["id"])
            g.add_ranking(event="Royal Rumble 1992")
            return copy.deepcopy(g.data), r["id"]

    def test_linked_entry_must_match_its_rumble(self):
        data, rid = self.linked_base()
        validate_data(copy.deepcopy(data))
        for key, value in (("event", "Royal Rumble 2027"),
                           ("event", "royal rumble 2026"),
                           ("label", "Women's"), ("label", "")):
            with self.subTest(key=key, value=value):
                bad = copy.deepcopy(data)
                bad["ranking"][0][key] = value
                with self.assertRaises(DataFileError):
                    validate_data(bad)
                g = self.load(bad)
                self.assertTrue(g.store.load_failed)
                self.assertIsNotNone(g.store.corrupt_backup)
                g.close()

    def test_two_entries_with_the_same_rumble_are_refused(self):
        data, rid = self.linked_base()
        # Different names, same Rumble: the link check refuses it.
        data["ranking"][1]["rumble_id"] = rid
        with self.assertRaises(DataFileError) as cm:
            validate_data(copy.deepcopy(data))
        self.assertIn(f"Rumble {rid} is ranked twice", str(cm.exception))
        self.assertTrue(self.load(data).store.load_failed)

    def test_top_level_must_be_an_object(self):
        for text in ("[]", '"ranking"', "1", "null"):
            with self.subTest(text=text):
                with self.assertRaises(DataFileError):
                    validate_data(json.loads(text))
                with open(self.path, "w", encoding="utf-8") as f:
                    f.write(text)
                g = Game(self.path)
                self.assertTrue(g.store.load_failed)
                g.close()

    def test_invalid_ranking_keeps_a_copy_and_saves_nothing(self):
        data = self.base()
        data["ranking"].append(dict(data["ranking"][0]))
        g = self.load(data)
        self.assertTrue(g.store.load_failed)
        self.assertIsNotNone(g.store.corrupt_backup)
        with self.assertRaises(GameError):
            g.add_ranking(event="Royal Rumble 2004")
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), data)


class BundledRankingTest(TempDir):
    """Seeding the bundled ranking (``data/ranking.json``)."""

    def open(self):
        g = history.open_game(self.path)
        self.addCleanup(g.close)
        return g

    def test_bundled_list(self):
        self.assertEqual(
            [(e["event"], e["label"]) for e in history.load_bundled_ranking()],
            BUNDLED)

    def test_seeded_on_a_new_install_with_1990_linked(self):
        g = self.open()
        self.assertEqual(names(g), BUNDLED)
        rows = {e["event"]: e for e in g.ranking()}
        rr1990 = next(r for r in g.rumbles()
                      if r["event"] == "Royal Rumble 1990")
        self.assertEqual(rows["Royal Rumble 1990"]["rumble_id"], rr1990["id"])
        self.assertEqual(rows["Royal Rumble 1990"]["position"], 5)
        self.assertEqual(rows["Royal Rumble 1990"]["rumble"]["scores"],
                         [10, 10])
        self.assertEqual(sum(e["rumble_id"] is not None for e in g.ranking()),
                         1)
        self.assertEqual(self.disk()["ranking"], g.data["ranking"])

    def test_seeded_on_a_file_without_a_ranking_key(self):
        with history.open_game(self.path) as g:  # a 0.1.x file
            g.data.pop("ranking")
            g.data.pop("ranking_next_id")
            g.update_rumble(1, label="")  # saves without the ranking
        self.assertNotIn("ranking", self.disk())
        self.assertEqual(names(self.open()), BUNDLED)

    def test_empty_ranking_stays_empty(self):
        with history.open_game(self.path) as g:
            for e in g.ranking():
                g.remove_ranking(e["id"])
        self.assertEqual(self.open().ranking(), [])
        self.assertEqual(self.disk()["ranking"], [])

    def test_changed_ranking_is_kept(self):
        with history.open_game(self.path) as g:
            first, second = g.ranking()[:2]
            g.move_ranking(first["id"], direction="down")
            g.remove_ranking(g.ranking()[-1]["id"])
            g.add_ranking(event="Royal Rumble 2001", position=1)
            kept = copy.deepcopy(g.data["ranking"])
        g = self.open()
        self.assertEqual(g.data["ranking"], kept)
        self.assertEqual(names(g)[:3], [("Royal Rumble 2001", ""),
                                        ("Royal Rumble 1992", ""),
                                        ("Royal Rumble 2025", "Men's")])
        self.assertNotIn(("Royal Rumble 2024", "Women's"), names(g))

    def test_bad_data_file_gets_no_ranking(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{broken")
        g = self.open()
        self.assertTrue(g.store.load_failed)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{broken")

    def test_blocked_game_is_not_seeded(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{broken")
        g = Game(self.path)
        self.addCleanup(g.close)
        self.assertTrue(g.blocked())
        self.assertEqual(g.seed_ranking(history.load_bundled_ranking()), 0)
        self.assertNotIn("ranking", g.data)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{broken")

    def test_bad_bundled_ranking_is_refused(self):
        path = os.path.join(self.dir, "ranking.json")
        for text in ('{"ranking": [{"event": "", "label": ""}]}',
                     '{"ranking": [{"event": "A", "label": "", "x": 1}]}',
                     '{"ranking": [{"event": "A", "label": ""},'
                     ' {"event": "a", "label": ""}]}',
                     '[]'):
            with self.subTest(text=text):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                with self.assertRaises(DataFileError):
                    history.load_bundled_ranking(path)


@unittest.skipIf(TestClient is None, "web dependencies not installed "
                 "(pip install -e '.[dev]')")
class RankingApiTest(TempDir):

    def setUp(self):
        super().setUp()
        session = Session(data_file=self.path,
                          factory=lambda data_file: Game(
                              data_file, rng=random.Random(9)))
        self.addCleanup(session.close)
        self.c = TestClient(create_app(session=session),
                            base_url="http://127.0.0.1")
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)
        self.ok(self.c.post("/api/players", json={"names": ["Eric", "Adam"]}))

    def ok(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def error(self, response, status=400):
        self.assertEqual(response.status_code, status, response.text)
        return response.json()["detail"]

    def finished(self, event, label=""):
        r = self.ok(self.c.post("/api/rumbles", json={
            "event": event, "label": label}))["rumble"]
        self.ok(self.c.post(f"/api/rumbles/{r['id']}/start"))
        out = self.ok(self.c.post(f"/api/rumbles/{r['id']}/finish"))
        return r["id"], out["state"]

    def test_rank_vs_view_ranking_flag(self):
        rid, state = self.finished("Royal Rumble 2026", "Men's")
        self.assertEqual(state["ranked_rumbles"], [])  # "Rank this Rumble"
        out = self.ok(self.c.post("/api/ranking", json={"rumble_id": rid}))
        self.assertEqual(out["state"]["ranked_rumbles"], [rid])  # "View"
        self.assertTrue(out["saved"])
        self.assertEqual(self.ok(self.c.get("/api/state"))["ranked_rumbles"],
                         [rid])
        # Finishing a Rumble that is already on the list links it, so its
        # result card shows "View ranking" straight away.
        self.ok(self.c.post("/api/ranking",
                            json={"event": "Royal Rumble 1992"}))
        other, state = self.finished("Royal Rumble 1992")
        self.assertEqual(state["ranked_rumbles"], [rid, other])

    def test_add_move_remove(self):
        add = lambda **b: self.c.post("/api/ranking", json=b)  # noqa: E731
        out = self.ok(add(event="Royal Rumble 1992"))
        a = out["ranking"][0]
        self.assertEqual(out["entry"]["id"], a["id"])  # the page highlights it
        out = self.ok(add(event="Royal Rumble 2025", label="Men's",
                          position=1))
        self.assertEqual([e["event"] for e in out["ranking"]],
                         ["Royal Rumble 2025", "Royal Rumble 1992"])
        self.assertIn("already ranked",
                      self.error(add(event="royal rumble 1992")))
        self.assertIn("position", self.error(add(event="X", position=4)))
        self.error(add(event="X", position="1"))
        self.error(add(label="Men's"))
        self.error(add(event="X", note="no"))
        rid, _ = self.finished("Royal Rumble 2026")
        self.c.post(f"/api/rumbles/{rid}/reopen")
        self.assertIn("finished", self.error(add(rumble_id=rid)))
        self.error(add(rumble_id=99), 404)

        move = lambda i, **b: self.c.post(  # noqa: E731
            f"/api/ranking/{i}/move", json=b)
        out = self.ok(move(a["id"], direction="up"))
        self.assertEqual(out["ranking"][0]["id"], a["id"])
        self.assertIn("top", self.error(move(a["id"], direction="up")))
        self.ok(move(a["id"], position=2))
        self.assertIn("bottom", self.error(move(a["id"], direction="down")))
        self.error(move(a["id"], direction="sideways"))
        self.error(move(a["id"]))
        self.assertIn("either", self.error(
            move(a["id"], position=1, direction="up")))
        self.error(move(99, direction="up"), 404)
        self.error(move(99, position=1), 404)
        self.error(self.c.delete("/api/ranking/99"), 404)

        out = self.ok(self.c.delete(f"/api/ranking/{a['id']}"))
        self.assertEqual([e["event"] for e in out["ranking"]],
                         ["Royal Rumble 2025"])
        self.error(self.c.delete(f"/api/ranking/{a['id']}"), 404)
        self.assertEqual(self.ok(self.c.get("/api/ranking"))["ranking"],
                         out["ranking"])

    def test_writes_from_other_sites_are_refused(self):
        r = self.c.post("/api/ranking", json={"event": "Royal Rumble 1992"},
                        headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)
        r = self.c.get("/api/ranking", headers={"Host": "evil.example"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.ok(self.c.get("/api/ranking"))["ranking"], [])

    def test_exports(self):
        rid, _ = self.finished("Royal Rumble 2026", "Men's")
        self.ok(self.c.post("/api/ranking", json={"rumble_id": rid}))
        self.ok(self.c.post("/api/ranking",
                            json={"event": "Royal Rumble 1992"}))
        r = self.c.get("/api/ranking.csv")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/csv"))
        self.assertIn("royal-rumble-ranking.csv",
                      r.headers["content-disposition"])
        self.assertTrue(r.text.startswith("\ufeffposition,event,label"))
        rows = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))
        self.assertEqual([row[:4] for row in rows[1:]],
                         [["1", "Royal Rumble 2026", "Men's", "yes"],
                          ["2", "Royal Rumble 1992", "", "no"]])
        out = self.ok(self.c.get("/api/export.json"))
        self.assertEqual([e["event"] for e in out["ranking"]],
                         ["Royal Rumble 2026", "Royal Rumble 1992"])
        self.assertEqual(out["ranking"][0]["rumble_id"], rid)


if __name__ == "__main__":
    unittest.main()
