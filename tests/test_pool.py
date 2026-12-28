"""The pool the Next Rumble picker draws from: rules, the bundled pool,
spinning, automatic removal, export and the API.

Every test works on a data file in a fresh temporary directory.
"""

import collections
import copy
import json
import os
import random
import shutil
import tempfile
import unittest
import warnings
from unittest import mock

from royalrumble import export, history
from royalrumble.game import (EmptyPoolError, Game, GameError, NotFoundError,
                              rank_key, validate_data)
from royalrumble.store import DataFileError

try:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Using `httpx`")
        from fastapi.testclient import TestClient
    from royalrumble.app import Session, create_app
except ImportError:
    TestClient = None

MENS, WOMENS = "Men's", "Women's"


def rr(years, label=""):
    return {(f"Royal Rumble {y}", label) for y in years}


BUNDLED = (rr([1988, 1989, 1991, 1993, 1994, 1995, 1996, 1998,
               *range(2000, 2004), *range(2005, 2016)])
           | rr([2018, 2019, 2020, 2021, 2022, 2023, 2024, 2026], MENS)
           | rr([2018, 2019, 2020, 2021, 2025, 2026], WOMENS)
           | {("Greatest Royal Rumble", "")})


def names(pool):
    return [(e["event"], e["label"]) for e in pool]


class TempDir(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="royalrumble_pool_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "data.json")

    def disk(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text if isinstance(text, str) else json.dumps(text))


class PoolTest(TempDir):
    """The rules, on a Game with two players and no bundled data."""

    def setUp(self):
        super().setUp()
        self.g = Game(self.path, rng=random.Random(5))
        self.addCleanup(self.g.close)
        self.g.set_players(["Eric", "Adam"])

    def live(self, event, label=""):
        r, _ = self.g.create_rumble(event, label=label)
        self.g.start(r["id"])
        return r["id"]

    def test_add_and_round_trip(self):
        e, saved = self.g.add_pool("  Royal Rumble 2018 ", " Men's ")
        self.assertTrue(saved)
        self.assertEqual(e, {"id": 1, "event": "Royal Rumble 2018",
                             "label": MENS, "entrants": 30})
        self.g.add_pool("Royal Rumble 2018", WOMENS)
        self.g.add_pool("Small Rumble", entrants=20)
        pool = self.g.pool()
        self.assertEqual([e["entrants"] for e in pool], [30, 30, 20])
        self.assertEqual(self.disk()["pool"], pool)
        self.g.close()
        with Game(self.path) as again:
            self.assertFalse(again.store.load_failed)
            self.assertEqual(again.pool(), pool)

    def test_duplicates_are_refused(self):
        self.g.add_pool("Royal Rumble 2018", MENS)
        with self.assertRaisesRegex(GameError, "already in the pool"):
            self.g.add_pool("royal rumble 2018", "MEN'S")
        self.g.add_pool("Royal Rumble 2018")  # another label is another one
        self.assertEqual(len(self.g.pool()), 2)

    def test_bad_entries_are_refused(self):
        for args in (("",), ("   ",), (None,), ("x" * 61,), ("A\nB",),
                     ("A", "x" * 41), ("A", "", 9), ("A", "", 61),
                     ("A", "", True), ("A", "", "30")):
            with self.subTest(args=args), self.assertRaises(GameError):
                self.g.add_pool(*args)
        self.assertNotIn("pool", self.g.data)

    def test_entrants_follow_the_event(self):
        for event, n in (("ROYAL RUMBLE 1988", 20), ("Royal Rumble 2011", 40),
                         ("Royal Rumble 1989", 30)):
            self.assertEqual(self.g.add_pool(event)[0]["entrants"], n)
        e, _ = self.g.add_pool("greatest royal rumble")
        self.assertEqual(e["entrants"], 50)
        r, _ = self.g.create_rumble(e["event"], e["entrants"], e["label"])
        self.assertEqual(r["entrants"], 50)

    def test_remove_and_ids_are_never_reused(self):
        self.g.add_pool("A")
        b, _ = self.g.add_pool("B")
        self.g.remove_pool(b["id"])
        self.assertEqual(names(self.g.pool()), [("A", "")])
        c, _ = self.g.add_pool("C")
        self.assertEqual(c["id"], 3)
        with self.assertRaises(NotFoundError):
            self.g.remove_pool(b["id"])

    def test_remove_without_next_id_never_reuses_the_highest(self):
        self.g.data["pool"] = [{"id": 7, "event": "A", "label": "",
                                "entrants": None}]
        self.g.remove_pool(7)
        self.assertEqual(self.g.add_pool("B")[0]["id"], 8)

    def test_spin_is_uniform_and_changes_nothing(self):
        for i in range(10):
            self.g.add_pool(f"Rumble {i}")
        before = copy.deepcopy(self.g.data)
        with mock.patch.object(self.g.store, "save") as save:
            counts = collections.Counter(
                self.g.spin_pool()["id"] for _ in range(20000))
        save.assert_not_called()
        self.assertEqual(self.g.data, before)
        self.assertEqual(len(counts), 10)
        # 2000 expected each; the standard deviation is about 42.
        for n in counts.values():
            self.assertAlmostEqual(n, 2000, delta=250)

    def test_spin_an_empty_pool(self):
        with self.assertRaises(EmptyPoolError):
            self.g.spin_pool()

    def test_finishing_removes_the_entry_in_the_same_save(self):
        self.g.add_pool("Royal Rumble 2018", MENS)
        self.g.add_pool("Royal Rumble 2018", WOMENS)
        self.g.add_pool("Royal Rumble 2018")
        rid = self.live("ROYAL RUMBLE 2018", "men's")
        self.assertEqual(len(self.g.pool()), 3)  # not before it is finished
        with mock.patch.object(self.g.store, "save",
                               wraps=self.g.store.save) as save:
            self.g.finish(rid)
        save.assert_called_once()
        left = [("Royal Rumble 2018", WOMENS), ("Royal Rumble 2018", "")]
        self.assertEqual(names(self.g.pool()), left)
        self.assertEqual(names(self.disk()["pool"]), left)

    def test_reopen_and_discard_leave_the_pool_alone(self):
        self.g.add_pool("Royal Rumble 1998")
        self.g.add_pool("Royal Rumble 2001")
        r, _ = self.g.create_rumble("Royal Rumble 1998")
        self.g.discard_rumble(r["id"])
        self.assertEqual(len(self.g.pool()), 2)
        rid = self.live("Royal Rumble 1998")
        self.g.finish(rid)
        self.g.reopen(rid)
        self.assertEqual(names(self.g.pool()), [("Royal Rumble 2001", "")])
        self.g.add_pool("Royal Rumble 1998")  # by hand it can come back

    def test_ranking_by_hand_removes_the_entry_in_the_same_save(self):
        for label in (MENS, WOMENS, ""):
            self.g.add_pool("Royal Rumble 2018", label)
        with mock.patch.object(self.g.store, "save",
                               wraps=self.g.store.save) as save:
            self.g.add_ranking(event=" ROYAL RUMBLE 2018 ", label="men's")
        save.assert_called_once()
        left = [("Royal Rumble 2018", WOMENS), ("Royal Rumble 2018", "")]
        self.assertEqual(names(self.g.pool()), left)
        self.assertEqual(names(self.disk()["pool"]), left)

    def test_ranking_matches_names_like_finishing(self):
        # Composed and decomposed accents are the same name.
        self.g.add_pool("Rumble Caf\u00e9")
        self.g.add_ranking(event="RUMBLE CAFE\u0301")
        self.assertEqual(self.g.pool(), [])

    def test_rank_this_rumble_removes_the_entry(self):
        rid = self.live("Royal Rumble 1998")
        self.g.finish(rid)
        self.g.add_pool("royal rumble 1998")  # back in the pool by hand
        self.g.add_pool("Royal Rumble 1998", MENS)
        self.g.add_ranking(rumble_id=rid)
        self.assertEqual(names(self.g.pool()), [("Royal Rumble 1998", MENS)])

    def test_automatic_linking_removes_the_entry(self):
        self.g.add_ranking(event="Royal Rumble 1998")
        rid = self.live("Typo")
        self.g.finish(rid)
        self.g.add_pool("Royal Rumble 1998")
        self.g.add_pool("Royal Rumble 2001")
        self.g.update_rumble(rid, event="Royal Rumble 1998")
        self.assertEqual(self.g.ranking()[0]["rumble_id"], rid)
        self.assertEqual(names(self.g.pool()), [("Royal Rumble 2001", "")])

    def test_renaming_a_ranked_rumble_removes_its_new_name(self):
        rid = self.live("Typo")
        self.g.finish(rid)
        self.g.add_ranking(rumble_id=rid)
        self.g.add_pool("Royal Rumble 1998")
        self.g.update_rumble(rid, event="Royal Rumble 1998")
        self.assertEqual(self.g.pool(), [])

    def test_unranking_does_not_put_it_back(self):
        self.g.add_pool("Royal Rumble 1998")
        e, _ = self.g.add_ranking(event="Royal Rumble 1998")
        self.g.remove_ranking(e["id"])
        self.assertEqual(self.g.pool(), [])
        self.assertEqual(self.g.add_pool("Royal Rumble 1998")[0]["id"], 2)

    def test_a_ranked_rumble_can_be_put_back_by_hand(self):
        self.g.add_ranking(event="Royal Rumble 1998")
        other, _ = self.g.add_ranking(event="Royal Rumble 2001")
        self.g.add_pool("Royal Rumble 1998")
        self.g.move_ranking(other["id"], direction="up")
        self.g.remove_ranking(other["id"])
        self.assertEqual(names(self.g.pool()), [("Royal Rumble 1998", "")])

    def test_refused_ranking_leaves_the_pool_alone(self):
        self.g.add_pool("Royal Rumble 1998")
        with self.assertRaises(GameError):
            self.g.add_ranking(event="Royal Rumble 1998", position=5)
        self.assertEqual(len(self.g.pool()), 1)

    def test_finishing_the_last_one_leaves_an_empty_pool(self):
        self.g.add_pool("Royal Rumble 1998")
        self.g.finish(self.live("Royal Rumble 1998"))
        self.assertEqual(self.disk()["pool"], [])

    def test_no_pool_key_appears_by_itself(self):
        self.g.finish(self.live("Royal Rumble 1998"))
        self.assertNotIn("pool", self.disk())

    def test_json_export(self):
        self.assertEqual(export.to_json(self.g.data)["pool"], [])
        self.g.add_pool("Greatest Royal Rumble")
        self.assertEqual(export.to_json(self.g.data)["pool"], [
            {"id": 1, "event": "Greatest Royal Rumble", "label": "",
             "entrants": 50}])


class PoolFileTest(TempDir):
    """The pool section of a data file."""

    def data(self, *pool, **extra):
        return {"version": 1, "players": [], "rumbles": [],
                "pool": list(pool), **extra}

    def entry(self, **change):
        return {"id": 1, "event": "A", "label": "", "entrants": None, **change}

    def test_valid(self):
        validate_data(self.data())
        validate_data(self.data(self.entry(entrants=50), pool_next_id=2))

    def test_invalid(self):
        e = self.entry
        bad = [self.data(x) for x in (
            e(id=0), e(id=True), e(id="1"), e(event=""), e(event=" A"),
            e(event=5), e(label=None), e(label="x" * 41), e(entrants=9),
            e(entrants=61), e(entrants=True), e(entrants="50"), e(note=""),
            {"id": 1, "event": "A", "label": ""}, "A")]
        bad += [self.data(e(), e(event="B")), self.data(e(), e(id=2, event="a")),
                self.data(e(), pool_next_id=1), self.data(pool_next_id="2"),
                {**self.data(), "pool": {}}, {**self.data(), "pool": None}]
        no_pool = self.data(pool_next_id=1)
        del no_pool["pool"]
        for data in [*bad, no_pool]:
            with self.subTest(data=data), self.assertRaises(DataFileError):
                validate_data(data)

    def test_invalid_pool_keeps_a_copy_and_saves_nothing(self):
        data = self.data(self.entry(id=0))
        self.write(data)
        with history.open_game(self.path) as g:
            self.assertTrue(g.store.load_failed)
            self.assertIsNotNone(g.store.corrupt_backup)
            with self.assertRaises(GameError):
                g.add_pool("Royal Rumble 2004")
        self.assertEqual(self.disk(), data)


class BundledPoolTest(TempDir):
    """Seeding the bundled pool (``data/pool.json``)."""

    def open(self):
        g = history.open_game(self.path)
        self.addCleanup(g.close)
        return g

    def without_pool(self, change=lambda g: None):
        """A data file as 0.2.x left it."""
        with history.open_game(self.path) as g:
            del g.data["pool"], g.data["pool_next_id"]
            change(g)
            g.set_players(g.players)
        self.assertNotIn("pool", self.disk())

    def test_bundled_list(self):
        pool = history.load_bundled_pool()
        self.assertEqual(len(pool), 38)
        self.assertEqual(set(names(pool)), BUNDLED)
        self.assertEqual({e["event"]: e["entrants"] for e in pool
                          if e["entrants"] is not None},
                         {"Greatest Royal Rumble": 50})
        self.assertNotIn("Woman",
                         history.POOL_FILE.read_text(encoding="utf-8"))

    def test_nothing_ranked_or_finished_is_bundled(self):
        seen = {rank_key(*n) for n in
                names(history.load_bundled_ranking())
                + names(history.load_bundled()["rumbles"])}
        self.assertFalse(
            seen & {rank_key(*n) for n in names(history.load_bundled_pool())})

    def test_seeded_on_a_new_install(self):
        g = self.open()
        self.assertEqual(set(names(g.pool())), BUNDLED)
        self.assertEqual(names(self.disk()["pool"]), names(g.pool()))

    def test_every_entry_has_its_entrant_count(self):
        g = self.open()
        odd = {"Royal Rumble 1988": 20, "Royal Rumble 2011": 40,
               "Greatest Royal Rumble": 50}
        for pool in (g.pool(), export.to_json(g.data)["pool"]):
            for e in pool:
                self.assertEqual(e["entrants"], odd.get(e["event"], 30), e)

    def test_seeded_on_an_older_file(self):
        self.without_pool()
        self.assertEqual(len(self.open().pool()), 38)

    def test_watched_rumbles_are_not_seeded(self):
        def play(g):
            r, _ = g.create_rumble("royal rumble 1998")
            g.start(r["id"])
            g.finish(r["id"])
            g.add_ranking(event="Royal Rumble 2018", label="MEN'S")
            g.create_rumble("Royal Rumble 2001")  # not finished yet
        self.without_pool(play)
        self.assertEqual(set(names(self.open().pool())), BUNDLED - {
            ("Royal Rumble 1998", ""), ("Royal Rumble 2018", MENS)})

    def test_empty_pool_stays_empty(self):
        with history.open_game(self.path) as g:
            for e in g.pool():
                g.remove_pool(e["id"])
        self.assertEqual(self.open().pool(), [])
        self.assertEqual(self.disk()["pool"], [])

    def test_changed_pool_is_kept(self):
        with history.open_game(self.path) as g:
            g.remove_pool(g.pool()[0]["id"])
            g.add_pool("Royal Rumble 1999")
            kept = g.pool()
        self.assertEqual(self.open().pool(), kept)

    def test_starting_over_seeds_it_again(self):
        self.write("{broken")
        g = self.open()
        self.assertEqual(g.pool(), [])
        self.assertEqual(self.disk_text(), "{broken")
        self.assertTrue(g.start_over())
        self.assertEqual(len(g.pool()), 38)
        self.assertEqual(len(self.disk()["pool"]), 38)
        self.assertEqual(g.players, [])

    def test_failed_save_when_starting_over_is_reported(self):
        self.write("{broken")
        g = self.open()
        with mock.patch("royalrumble.store.os.replace",
                        side_effect=OSError("disk full")):
            self.assertFalse(g.start_over())
        self.assertIn("disk full", g.store.last_save_error)

    def disk_text(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read()

    def test_bad_bundled_pool_is_refused(self):
        path = os.path.join(self.dir, "pool.json")
        one = '{"event": "A", "label": "", "entrants": null}'
        for text in ('[]', '{"pool": {}}', '{"pool": [], "x": 1}',
                     '{"pool": [{"event": "A", "label": ""}]}',
                     f'{{"pool": [{one}, {one.lower()}]}}',
                     '{"pool": [{"event": "A", "label": "", "entrants": 5}]}'):
            with self.subTest(text=text):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                with self.assertRaises(DataFileError):
                    history.load_bundled_pool(path)

    def test_game_opens_without_a_readable_bundled_pool(self):
        with mock.patch.object(history, "load_bundled_pool",
                               side_effect=OSError("gone")):
            g = self.open()
        self.assertEqual(g.pool(), [])
        self.assertEqual(len(g.ranking()), 6)


@unittest.skipIf(TestClient is None, "web dependencies not installed "
                 "(pip install -e '.[dev]')")
class PoolApiTest(TempDir):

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

    def add(self, **body):
        return self.c.post("/api/pool", json=body)

    def pool(self):
        return self.ok(self.c.get("/api/pool"))["pool"]

    def test_add_and_remove(self):
        self.assertEqual(self.pool(), [])
        out = self.ok(self.add(event="Royal Rumble 2018", label=MENS))
        self.assertTrue(out["saved"])
        self.assertEqual(out["pool"], [out["entry"]])
        self.assertIn("already in the pool", self.error(
            self.add(event="royal rumble 2018", label=MENS)))
        for body in ({}, {"event": ""}, {"event": None}, {"event": 5},
                     {"event": "A", "label": 5}, {"event": "A", "x": 1},
                     {"event": "A", "entrants": "30"},
                     {"event": "A", "entrants": 9}):
            with self.subTest(body=body):
                self.error(self.add(**body))
        self.assertEqual(self.pool(), out["pool"])
        url = f"/api/pool/{out['entry']['id']}"
        self.assertEqual(self.ok(self.c.delete(url))["pool"], [])
        self.error(self.c.delete(url), 404)
        self.assertEqual(self.disk()["pool"], [])

    def test_spin(self):
        self.assertIn("empty", self.error(self.c.post("/api/pool/spin"), 409))
        self.ok(self.add(event="Royal Rumble 1998"))
        self.ok(self.add(event="Greatest Royal Rumble"))
        pool = self.pool()
        for _ in range(20):
            out = self.ok(self.c.post("/api/pool/spin"))
            self.assertIn(out["entry"], pool)
            self.assertEqual(out["pool"], pool)
        self.assertEqual(self.pool(), pool)

    def test_from_pick_to_finish(self):
        self.ok(self.add(event="Greatest Royal Rumble"))
        e = self.ok(self.c.post("/api/pool/spin"))["entry"]
        r = self.ok(self.c.post("/api/rumbles", json={
            "event": e["event"], "label": e["label"],
            "entrants": e["entrants"]}))["rumble"]
        self.assertEqual((r["event"], r["entrants"]),
                         ("Greatest Royal Rumble", 50))
        self.ok(self.c.post(f"/api/rumbles/{r['id']}/start"))
        self.assertEqual(self.pool(), [e])
        self.ok(self.c.post(f"/api/rumbles/{r['id']}/finish"))
        self.assertEqual(self.pool(), [])
        self.error(self.c.post("/api/pool/spin"), 409)

    def test_ranking_replies_carry_the_updated_pool(self):
        self.ok(self.add(event="Royal Rumble 2018", label=MENS))
        self.ok(self.add(event="Royal Rumble 2018", label=WOMENS))
        out = self.ok(self.c.post("/api/ranking", json={
            "event": "royal rumble 2018", "label": "men's"}))
        self.assertEqual(names(out["pool"]), [("Royal Rumble 2018", WOMENS)])
        self.assertEqual(out["pool"], self.pool())
        out = self.ok(self.c.delete(f"/api/ranking/{out['entry']['id']}"))
        self.assertEqual(names(out["pool"]), [("Royal Rumble 2018", WOMENS)])

    def test_writes_from_other_sites_are_refused(self):
        evil = {"Origin": "http://evil.example"}
        self.ok(self.add(event="A"))
        for r in (self.c.post("/api/pool", json={"event": "B"}, headers=evil),
                  self.c.post("/api/pool/spin", headers=evil),
                  self.c.delete("/api/pool/1", headers=evil),
                  self.c.get("/api/pool", headers={"Host": "evil.example"})):
            self.assertEqual(r.status_code, 403)
        self.assertEqual(names(self.pool()), [("A", "")])

    def test_export(self):
        self.ok(self.add(event="Royal Rumble 1998"))
        self.assertEqual(self.ok(self.c.get("/api/export.json"))["pool"],
                         self.pool())


if __name__ == "__main__":
    unittest.main()
