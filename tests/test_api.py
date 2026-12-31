"""API tests. Run with:  python -m unittest discover tests

Needs the dev dependencies (pip install -e ".[dev]"). Every test works on a
data file in a fresh temporary directory, never on a real data file.
"""

import json
import os
import random
import shutil
import tempfile
import unittest
import warnings
from unittest import mock

from royalrumble.game import Game

EVENT = "Royal Rumble 1997"

try:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Using `httpx`")
        from fastapi.testclient import TestClient
    from royalrumble.app import Session, create_app
except ImportError:  # dev dependencies not installed
    TestClient = None


@unittest.skipIf(TestClient is None, "web dependencies not installed "
                 "(pip install -e '.[dev]')")
class ApiTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="royalrumble_api_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "data.json")

    def client(self, session=None, seed=11):
        if session is None:
            session = Session(
                data_file=self.path,
                factory=lambda data_file: Game(data_file,
                                               rng=random.Random(seed)))
        self.session = session
        self.addCleanup(session.close)
        c = TestClient(create_app(session=session),
                       base_url="http://127.0.0.1")
        c.__enter__()
        self.addCleanup(c.__exit__, None, None, None)
        return c

    def ok(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def error(self, response, status=400):
        self.assertEqual(response.status_code, status, response.text)
        return response.json()["detail"]

    def disk(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def write(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))


class GameApiTest(ApiTest):
    """A client with two players and helpers for a live Rumble."""

    def setUp(self):
        super().setUp()
        self.c = self.client()
        self.ok(self.c.post("/api/players", json={"names": ["Eric", "Friend"]}))

    def create(self, **body):
        body.setdefault("event", EVENT)
        return self.ok(self.c.post("/api/rumbles", json=body))["rumble"]

    def live(self, **body):
        r = self.create(**body)
        return self.ok(self.c.post(f"/api/rumbles/{r['id']}/start"))["rumble"]

    def numbers(self, r, player):
        return [w["number"] for w in r["wrestlers"] if w["player"] == player]

    def wurl(self, r, player, number):
        return f"/api/rumbles/{r['id']}/wrestlers/{player}/{number}"

    def patch(self, r, player, number, **body):
        return self.c.patch(self.wurl(r, player, number), json=body)

    def elim(self, r, player, number, kind="plain", delta=1):
        return self.c.post(self.wurl(r, player, number) + "/eliminations",
                           json={"kind": kind, "delta": delta})

    def wrestler(self, out, player, number):
        for w in out["rumble"]["wrestlers"]:
            if w["player"] == player and w["number"] == number:
                return w
        raise AssertionError("no such wrestler")


class StateTest(ApiTest):

    def test_fresh_state(self):
        c = self.client()
        s = self.ok(c.get("/api/state"))
        self.assertEqual(s["app"], "royalrumble")
        self.assertEqual(s["players"], [])
        self.assertIsNone(s["current"])
        self.assertTrue(s["status"]["ready"])
        self.assertEqual(s["status"]["data_file"], self.path)
        self.assertFalse(s["status"]["can_quit"])
        self.assertEqual(s["limits"]["default_entrants"], 30)
        self.assertEqual(s["points"]["winner"], 10)
        self.assertEqual(s["totals"]["rumbles"], 0)
        self.assertFalse(os.path.exists(self.path))  # nothing saved yet

    def test_health(self):
        c = self.client()
        h = self.ok(c.get("/api/health"))
        self.assertEqual(h, {"app": "royalrumble", "version": h["version"],
                             "data_file": self.path, "ready": True})

    def test_index_served(self):
        c = self.client()
        r = c.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["x-frame-options"], "DENY")


class FrontendTest(ApiTest):

    def test_page_and_assets_served(self):
        c = self.client()
        page = c.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("/static/app.js", page.text)
        self.assertEqual(page.headers["cache-control"], "no-cache")
        for name in ("app.js", "style.css", "themes.css"):
            r = c.get(f"/static/{name}")
            self.assertEqual(r.status_code, 200, name)
            self.assertEqual(r.headers["x-frame-options"], "DENY")
            self.assertEqual(r.headers["cache-control"], "no-cache")

    def test_static_content_types_are_fixed(self):
        # On Windows mimetypes can say text/plain for .js and .css (from
        # the registry); with nosniff the page would then never load.
        c = self.client()
        expected = {"/": "text/html; charset=utf-8",
                    "/static/app.js": "text/javascript; charset=utf-8",
                    "/static/style.css": "text/css; charset=utf-8",
                    "/static/themes.css": "text/css; charset=utf-8"}
        with mock.patch("starlette.responses.guess_type",
                        return_value=("text/plain", None)):
            for url, ctype in expected.items():
                r = c.get(url)
                self.assertEqual(r.status_code, 200, url)
                self.assertEqual(r.headers["content-type"], ctype, url)
                self.assertEqual(r.headers["x-content-type-options"],
                                 "nosniff")

    def test_unchanged_asset_is_revalidated(self):
        c = self.client()
        r = c.get("/static/app.js")
        again = c.get("/static/app.js",
                      headers={"if-none-match": r.headers["etag"]})
        self.assertEqual(again.status_code, 304)
        self.assertEqual(again.headers["cache-control"], "no-cache")

    def test_no_path_traversal(self):
        c = self.client()
        for url in ("/static/%2e%2e/app.py", "/static/..%2fapp.py",
                    "/static/%2e%2e%2fapp.py", "/static/..%5capp.py",
                    "/static/%2e%2e/%2e%2e/pyproject.toml",
                    "/static//etc/passwd"):
            r = c.get(url)
            # The URL really reached the server with the dots in it.
            self.assertIn("static/", str(r.request.url), url)
            self.assertEqual(r.status_code, 404, url)
            self.assertNotIn("create_app", r.text)


class PlayersApiTest(ApiTest):

    def test_set_players_saves(self):
        c = self.client()
        out = self.ok(c.post("/api/players", json={"names": [" Eric ", "Sam"]}))
        self.assertTrue(out["saved"])
        self.assertEqual(out["state"]["players"], ["Eric", "Sam"])
        self.assertEqual(self.disk()["players"], ["Eric", "Sam"])

    def test_bad_players(self):
        c = self.client()
        for body in ({"names": ["Eric"]}, {"names": ["Eric", "eric"]},
                     {"names": ["Eric", ""]}, {"names": ["Eric", 5]},
                     {"names": "Eric"}, {}, {"names": ["A", "B"], "x": 1}):
            self.error(c.post("/api/players", json=body))
        self.assertFalse(os.path.exists(self.path))

    def test_rumble_needs_players(self):
        c = self.client()
        self.assertIn("player names", self.error(c.post("/api/rumbles",
                                                     json={"event": EVENT})))


class RumbleApiTest(GameApiTest):

    def test_create_defaults(self):
        out = self.ok(self.c.post("/api/rumbles", json={"event": EVENT}))
        r = out["rumble"]
        self.assertEqual((r["event"], r["entrants"], r["label"], r["status"]),
                         (EVENT, 30, "", "setup"))
        self.assertEqual(self.disk()["rumbles"][0]["event"], EVENT)
        self.assertEqual(out["state"]["current"]["id"], r["id"])
        self.assertEqual(r["players"], ["Eric", "Friend"])
        self.assertEqual(r["scores"], [0, 0])
        self.assertIsNone(r["leader"])
        self.assertEqual(r["wrestlers"][0]["points"]["total"], 0)

    def test_create_validation(self):
        for body in ({"entrants": 9}, {"entrants": 61}, {"entrants": "30"},
                     {"entrants": 30.5}, {"entrants": True},
                     {"label": "x" * 41}, {"label": 5}, {"other": 1}):
            self.error(self.c.post("/api/rumbles", json={"event": EVENT, **body}))
        self.assertEqual(self.disk()["rumbles"], [])

    def test_event_is_required_and_cleaned(self):
        for body in ({}, {"entrants": 30}, {"event": ""}, {"event": "   "},
                     {"event": None}, {"event": 1997}, {"event": "x" * 61},
                     {"event": "Royal\nRumble"}, {"event": "RR\u202e97"}):
            detail = self.error(self.c.post("/api/rumbles", json=body))
            self.assertTrue(detail, body)
        self.assertEqual(self.disk()["rumbles"], [])
        r = self.create(event="  Royal Rumble 1997  ", label="Men's")
        self.assertEqual(r["event"], "Royal Rumble 1997")
        out = self.ok(self.c.get("/api/state"))
        self.assertEqual(out["current"]["event"], "Royal Rumble 1997")
        self.assertEqual(out["limits"]["max_event"], 60)

    def finish(self, event, label=""):
        r = self.live(event=event, label=label)
        n = self.numbers(r, 0)[0]
        self.ok(self.patch(r, 0, n, winner=True))
        return self.ok(self.c.post(f"/api/rumbles/{r['id']}/finish"))

    def test_history_grouped_by_event(self):
        for label, winner in (("Men's", 0), ("Women's", 1)):
            r = self.live(label=label)
            n = self.numbers(r, winner)[0]
            self.ok(self.patch(r, winner, n, winner=True))
            self.ok(self.elim(r, winner, n))
            self.ok(self.c.post(f"/api/rumbles/{r['id']}/finish"))
        r = self.live(event="Royal Rumble 1998")
        self.ok(self.patch(r, 0, self.numbers(r, 0)[0], winner=True))
        self.ok(self.c.post(f"/api/rumbles/{r['id']}/finish"))
        h = self.ok(self.c.get("/api/history"))
        self.assertEqual([(x["event"], x["label"]) for x in h["rumbles"]],
                         [("Royal Rumble 1998", ""), (EVENT, "Women's"),
                          (EVENT, "Men's")])
        self.assertEqual(h["events"], [
            {"event": "Royal Rumble 1998", "rumbles": [3], "points": [15, 0],
             "won": [1, 0], "ties": 0},
            {"event": EVENT, "rumbles": [2, 1], "points": [16, 16],
             "won": [1, 1], "ties": 0},
        ])

    def test_event_editable_even_when_finished(self):
        r = self.live()
        url = f"/api/rumbles/{r['id']}"
        out = self.ok(self.c.patch(url, json={"event": "RR '97"}))
        self.assertEqual(out["rumble"]["event"], "RR '97")
        self.error(self.c.patch(url, json={"event": ""}))
        self.error(self.c.patch(url, json={"event": 97}))
        n = self.numbers(r, 0)[0]
        self.ok(self.patch(r, 0, n, winner=True))
        self.ok(self.c.post(url + "/finish"))
        out = self.ok(self.c.patch(url, json={"event": "Royal Rumble 1997",
                                              "label": "Men's"}))
        self.assertEqual((out["rumble"]["event"], out["rumble"]["label"]),
                         ("Royal Rumble 1997", "Men's"))
        self.assertEqual(out["rumble"]["status"], "finished")
        h = self.ok(self.c.get("/api/history"))
        self.assertEqual(h["rumbles"][0]["event"], "Royal Rumble 1997")
        self.assertEqual(h["events"][0]["event"], "Royal Rumble 1997")

    def test_numbers_unique_and_in_range(self):
        r = self.create(entrants=12, label="Women's")
        a, b = self.numbers(r, 0), self.numbers(r, 1)
        self.assertEqual(len(set(a) | set(b)), 10)
        self.assertTrue(all(1 <= n <= 12 for n in a + b))
        self.assertEqual(r["label"], "Women's")

    def test_redeal_only_in_setup(self):
        r = self.create()
        out = self.ok(self.c.post(f"/api/rumbles/{r['id']}/redeal"))
        self.assertNotEqual(self.numbers(r, 0) + self.numbers(r, 1),
                            self.numbers(out["rumble"], 0)
                            + self.numbers(out["rumble"], 1))
        self.ok(self.c.post(f"/api/rumbles/{r['id']}/start"))
        self.assertIn("live", self.error(
            self.c.post(f"/api/rumbles/{r['id']}/redeal")))

    def test_change_entrants_only_in_setup(self):
        r = self.create()
        out = self.ok(self.c.patch(f"/api/rumbles/{r['id']}",
                                   json={"entrants": 10}))
        self.assertEqual(sorted(self.numbers(out["rumble"], 0)
                                + self.numbers(out["rumble"], 1)),
                         list(range(1, 11)))
        self.ok(self.c.post(f"/api/rumbles/{r['id']}/start"))
        self.error(self.c.patch(f"/api/rumbles/{r['id']}",
                                json={"entrants": 20}))
        out = self.ok(self.c.patch(f"/api/rumbles/{r['id']}",
                                   json={"label": "Men's"}))
        self.assertEqual(out["rumble"]["label"], "Men's")

    def test_numbers_per_player(self):
        r = self.create()
        url = f"/api/rumbles/{r['id']}"
        self.assertEqual((r["numbers_per_player"], r["max_numbers"]), (5, 10))
        self.assertNotIn("numbers_per_player", self.disk()["rumbles"][0])
        self.assertNotIn("max_numbers", self.disk()["rumbles"][0])
        for n in (1, 10):
            r = self.ok(self.c.patch(url, json={"numbers_per_player": n}))[
                "rumble"]
            self.assertEqual(r["numbers_per_player"], n)
            self.assertEqual([len(self.numbers(r, p)) for p in (0, 1)], [n, n])
        for bad in (0, 11, "5", 5.5, True):
            self.error(self.c.patch(url, json={"numbers_per_player": bad}))
        r = self.ok(self.c.patch(url, json={"entrants": 10}))["rumble"]
        self.assertEqual((r["numbers_per_player"], r["max_numbers"]), (5, 5))
        self.assertIn("to 5", self.error(
            self.c.patch(url, json={"numbers_per_player": 6})))
        self.ok(self.c.patch(url, json={"numbers_per_player": 2}))
        self.ok(self.c.post(f"{url}/start"))
        self.assertIn("live", self.error(
            self.c.patch(url, json={"numbers_per_player": 3})))
        self.ok(self.c.post(f"{url}/finish"))
        row = self.ok(self.c.get("/api/history"))["rumbles"][0]
        self.assertEqual(row["numbers_per_player"], 2)

    def test_finish_without_winner(self):
        r = self.live()
        out = self.ok(self.c.post(f"/api/rumbles/{r['id']}/finish"))
        self.assertEqual(out["rumble"]["status"], "finished")
        self.assertIsNone(out["rumble"]["winner"])
        self.assertEqual(out["state"]["totals"]["rumbles"], 1)

    def test_one_unfinished_rumble(self):
        self.create()
        self.assertIn("current Rumble",
                      self.error(self.c.post("/api/rumbles",
                                             json={"event": EVENT})))

    def test_discard_setup_only(self):
        r = self.create()
        out = self.ok(self.c.delete(f"/api/rumbles/{r['id']}"))
        self.assertIsNone(out["state"]["current"])
        self.assertNotIn("rumble", out)
        r = self.live()
        self.error(self.c.delete(f"/api/rumbles/{r['id']}"))

    def test_unknown_rumble_is_404(self):
        self.error(self.c.post("/api/rumbles/99/start"), 404)
        self.error(self.c.get("/api/rumbles/99"), 404)
        self.error(self.c.get("/api/rumbles/abc"), 400)

    def test_mark_eliminated(self):
        r = self.live()
        n = self.numbers(r, 0)[0]
        self.ok(self.elim(r, 0, n))
        before = self.ok(self.c.get(f"/api/rumbles/{r['id']}"))
        out = self.ok(self.patch(r, 0, n, out=True))
        after = self.ok(self.c.get(f"/api/rumbles/{r['id']}"))
        w = next(x for x in after["wrestlers"]
                 if x["player"] == 0 and x["number"] == n)
        self.assertTrue(w["out"])
        self.assertEqual(after["scores"], before["scores"])
        self.assertTrue(out["saved"])
        self.error(self.patch(r, 0, n, out="yes"))

    def test_finish_and_reopen(self):
        r = self.live()
        n = self.numbers(r, 1)[0]
        self.ok(self.patch(r, 1, n, winner=True))
        out = self.ok(self.c.post(f"/api/rumbles/{r['id']}/finish"))
        self.assertEqual(out["rumble"]["status"], "finished")
        self.assertIsNone(out["state"]["current"])
        self.assertEqual(out["state"]["totals"]["rumbles"], 1)
        # Read-only now.
        self.error(self.elim(r, 1, n))
        self.error(self.patch(r, 1, n, name="X"))
        out = self.ok(self.c.post(f"/api/rumbles/{r['id']}/reopen"))
        self.assertEqual(out["state"]["current"]["id"], r["id"])
        self.ok(self.elim(r, 1, n))
        self.error(self.c.post(f"/api/rumbles/{r['id']}/reopen"))

    def test_setup_is_not_editable(self):
        r = self.create()
        n = self.numbers(r, 0)[0]
        self.error(self.patch(r, 0, n, name="X"))
        self.error(self.elim(r, 0, n))


class WrestlerApiTest(GameApiTest):

    def setUp(self):
        super().setUp()
        self.r = self.live()
        self.a, self.b = self.numbers(self.r, 0)[:2]
        self.x = self.numbers(self.r, 1)[0]

    def test_name_and_non_roster(self):
        out = self.ok(self.patch(self.r, 0, self.a, name=" Star ",
                                 non_roster=True))
        w = self.wrestler(out, 0, self.a)
        self.assertEqual(w["name"], "Star")
        self.assertEqual(w["points"]["non_roster"], 2)
        self.assertEqual(out["rumble"]["scores"], [2, 0])
        saved = [w for w in self.disk()["rumbles"][0]["wrestlers"]
                 if w["number"] == self.a][0]
        self.assertEqual(saved["name"], "Star")
        self.assertNotIn("points", saved)  # scores are never stored

    def test_bad_wrestler_requests(self):
        self.error(self.patch(self.r, 0, self.x, name="X"), 404)  # not theirs
        self.error(self.patch(self.r, 2, self.a, name="X"), 404)
        self.error(self.patch(self.r, 0, self.a, name="x" * 61))
        self.error(self.patch(self.r, 0, self.a, non_roster="yes"))
        self.error(self.patch(self.r, 0, self.a, non_roster=1))
        self.error(self.patch(self.r, 0, self.a, points=99))
        self.error(self.c.patch(self.wurl(self.r, "a", self.a), json={}))

    def test_empty_patch_changes_nothing(self):
        before = self.disk()
        out = self.ok(self.patch(self.r, 0, self.a))
        self.assertEqual(self.wrestler(out, 0, self.a)["name"], "")
        self.assertEqual(self.disk(), before)

    def test_winner_implies_final_four(self):
        out = self.ok(self.patch(self.r, 0, self.a, winner=True))
        w = self.wrestler(out, 0, self.a)
        self.assertTrue(w["final_four"])
        self.assertEqual(w["points"]["total"], 15)
        self.assertEqual(out["rumble"]["winner"],
                         {"player": 0, "number": self.a})
        self.assertIn("final four", self.error(
            self.patch(self.r, 0, self.a, final_four=False)))
        self.error(self.patch(self.r, 0, self.b, winner=True,
                              final_four=False))

    def test_one_winner(self):
        self.ok(self.patch(self.r, 0, self.a, winner=True))
        self.assertIn("already the winner", self.error(
            self.patch(self.r, 1, self.x, winner=True)))
        self.ok(self.patch(self.r, 0, self.a, winner=False))
        out = self.ok(self.patch(self.r, 1, self.x, winner=True))
        self.assertEqual(out["rumble"]["winner"],
                         {"player": 1, "number": self.x})

    def test_final_four_limit(self):
        ws = [(w["player"], w["number"]) for w in self.r["wrestlers"]]
        for p, n in ws[:4]:
            self.ok(self.patch(self.r, p, n, final_four=True))
        self.assertIn("already has 4", self.error(
            self.patch(self.r, *ws[4], final_four=True)))

    def test_eliminations_and_undo_bounds(self):
        out = self.ok(self.elim(self.r, 0, self.a))
        out = self.ok(self.elim(self.r, 0, self.a, "opponent"))
        w = self.wrestler(out, 0, self.a)
        self.assertEqual((w["eliminations"], w["opponent_eliminations"]), (2, 1))
        self.assertEqual(w["points"]["total"], 3)
        self.assertEqual(out["rumble"]["scores"], [3, 0])
        self.assertEqual(out["rumble"]["leader"], 0)
        # Plain minus can't take the opponent elimination away.
        self.ok(self.elim(self.r, 0, self.a, "plain", -1))
        self.assertIn("opponent", self.error(
            self.elim(self.r, 0, self.a, "plain", -1)))
        self.ok(self.elim(self.r, 0, self.a, "opponent", -1))
        self.error(self.elim(self.r, 0, self.a, "opponent", -1))
        self.error(self.elim(self.r, 0, self.a, "plain", -1))
        w = [w for w in self.disk()["rumbles"][0]["wrestlers"]
             if w["number"] == self.a][0]
        self.assertEqual((w["eliminations"], w["opponent_eliminations"]), (0, 0))

    def test_bad_elimination_requests(self):
        for body in ({"kind": "plain", "delta": 2},
                     {"kind": "plain", "delta": 0},
                     {"kind": "plain", "delta": "1"},
                     {"kind": "plain", "delta": True},
                     {"kind": "plain", "delta": 1.0},
                     {"kind": "both", "delta": 1},
                     {"kind": "plain"}, {"delta": 1}, {}):
            r = self.c.post(self.wurl(self.r, 0, self.a) + "/eliminations",
                            json=body)
            self.assertEqual(r.status_code, 400, (body, r.text))
        w = self.wrestler({"rumble": self.ok(
            self.c.get(f"/api/rumbles/{self.r['id']}"))}, 0, self.a)
        self.assertEqual(w["eliminations"], 0)

    def test_history(self):
        self.ok(self.elim(self.r, 0, self.a, "opponent"))
        self.ok(self.patch(self.r, 1, self.x, winner=True, name="Champ"))
        h = self.ok(self.c.get("/api/history"))
        self.assertEqual(h["rumbles"], [])
        self.ok(self.c.post(f"/api/rumbles/{self.r['id']}/finish"))
        h = self.ok(self.c.get("/api/history"))
        self.assertEqual(h["players"], ["Eric", "Friend"])
        row = h["rumbles"][0]
        self.assertEqual(row["scores"], [2, 15])
        self.assertEqual(row["leader"], 1)
        self.assertEqual(row["winner"], {"player": 1, "number": self.x})
        self.assertEqual(row["winner_name"], "Champ")
        p0, p1 = h["totals"]["players"]
        self.assertEqual((p0["games_won"], p1["games_won"]), (0, 1))
        self.assertEqual((p0["total_points"], p1["total_points"]), (2, 15))
        self.assertEqual(p1["rumble_winners"], 1)
        detail = self.ok(self.c.get(f"/api/rumbles/{self.r['id']}"))
        self.assertEqual(detail["scores"], [2, 15])

    def test_history_winner_without_a_name(self):
        self.ok(self.patch(self.r, 0, self.a, winner=True))
        self.ok(self.c.post(f"/api/rumbles/{self.r['id']}/finish"))
        row = self.ok(self.c.get("/api/history"))["rumbles"][0]
        self.assertEqual(row["winner"], {"player": 0, "number": self.a})
        self.assertEqual(row["winner_name"], "")

    def test_save_failure_is_reported(self):
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            out = self.ok(self.elim(self.r, 0, self.a))
        self.assertFalse(out["saved"])
        self.assertIn("disk full", out["save_error"])
        self.assertEqual(self.wrestler(out, 0, self.a)["eliminations"], 1)
        out = self.ok(self.elim(self.r, 0, self.a))
        self.assertTrue(out["saved"])


class LocalOnlyTest(GameApiTest):

    def test_other_hosts_refused(self):
        for host in ("evil.example", "192.168.1.5", "127.0.0.1.evil.example"):
            r = self.c.get("/api/state", headers={"host": host})
            self.assertEqual(r.status_code, 403, host)
        self.ok(self.c.get("/api/state", headers={"host": "localhost:8765"}))

    def test_cross_site_writes_refused(self):
        bad = ({"origin": "http://evil.example"},
               {"origin": "http://127.0.0.1:9999"},
               {"origin": "null"},
               {"sec-fetch-site": "cross-site"},
               {"sec-fetch-site": "same-site"})
        for headers in bad:
            r = self.c.post("/api/rumbles", json={"event": EVENT},
                            headers=headers)
            self.assertEqual(r.status_code, 403, headers)
            self.assertEqual(r.headers["x-frame-options"], "DENY")
        self.assertEqual(self.disk()["rumbles"], [])
        # The app's own page is fine.
        self.ok(self.c.post("/api/rumbles", json={"event": EVENT},
                            headers={"origin": "http://127.0.0.1",
                                     "sec-fetch-site": "same-origin"}))

    def test_localhost_origin_with_localhost_host(self):
        host = {"host": "localhost:8765"}
        self.ok(self.c.post("/api/rumbles", json={"event": EVENT},
                            headers={**host, "origin": "http://localhost:8765",
                                     "sec-fetch-site": "same-origin"}))
        # A different origin than the Host is refused, even a local one.
        for origin in ("http://127.0.0.1:8765", "http://localhost:9999"):
            r = self.c.patch("/api/rumbles/1", json={"label": "X"},
                             headers={**host, "origin": origin})
            self.assertEqual(r.status_code, 403, origin)
        self.assertEqual(self.disk()["rumbles"][0]["label"], "")

    def test_unexpected_error_is_500_with_headers(self):
        c = TestClient(create_app(session=self.session),
                       base_url="http://127.0.0.1",
                       raise_server_exceptions=False)
        with mock.patch.object(Game, "history",
                               side_effect=RuntimeError("boom")), \
                mock.patch("traceback.print_exception"):
            r = c.get("/api/history")
        self.assertEqual(r.status_code, 500)
        self.assertIn("RuntimeError: boom", r.json()["detail"])
        self.assertEqual(r.headers["x-frame-options"], "DENY")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertIn("frame-ancestors 'none'",
                      r.headers["content-security-policy"])

    def test_security_headers_everywhere(self):
        for r in (self.c.get("/api/state"), self.c.get("/api/rumbles/99"),
                  self.c.post("/api/players", json={})):
            self.assertEqual(r.headers["x-frame-options"], "DENY")
            self.assertIn("frame-ancestors 'none'",
                          r.headers["content-security-policy"])


class SessionTest(ApiTest):

    def test_second_copy_reports_lock_and_can_retry(self):
        first = Game(self.path)
        c = self.client(session=Session(data_file=self.path))
        s = self.ok(c.get("/api/state"))
        self.assertFalse(s["status"]["ready"])
        self.assertIn("already running", s["status"]["lock_error"])
        self.assertIn("already running",
                      self.error(c.post("/api/players",
                                        json={"names": ["A", "B"]}), 503))
        first.close()
        out = self.ok(c.post("/api/session/retry"))
        self.assertTrue(out["state"]["status"]["ready"])
        self.ok(c.post("/api/players", json={"names": ["A", "B"]}))

    def test_retry_when_already_open(self):
        c = self.client()
        game = self.session.game
        out = self.ok(c.post("/api/session/retry"))
        self.assertTrue(out["state"]["status"]["ready"])
        self.assertIs(self.session.game, game)  # not reopened

    def test_start_over_refused_on_good_file(self):
        c = self.client()
        self.ok(c.post("/api/players", json={"names": ["A", "B"]}))
        r = c.post("/api/session/start-over", json={"confirm": True})
        self.assertEqual(r.status_code, 400)
        self.assertIn("nothing to start over", r.json()["detail"])
        self.assertTrue(r.json()["state"]["status"]["ready"])
        self.assertEqual(self.disk()["players"], ["A", "B"])

    def test_corrupt_file_blocks_until_start_over(self):
        self.write("{broken")
        c = self.client()
        st = self.ok(c.get("/api/state"))["status"]
        self.assertTrue(st["load_failed"])
        self.assertTrue(st["can_start_over"])
        self.assertTrue(os.path.exists(st["corrupt_backup"]))
        self.assertIn("could not be loaded", st["blocked"])
        self.error(c.post("/api/players", json={"names": ["A", "B"]}))
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{broken")
        self.error(c.post("/api/session/start-over", json={}))
        out = self.ok(c.post("/api/session/start-over",
                             json={"confirm": True}))
        self.assertTrue(out["saved"])
        self.assertFalse(out["state"]["status"]["load_failed"])
        self.ok(c.post("/api/players", json={"names": ["A", "B"]}))
        self.assertEqual(self.disk()["players"], ["A", "B"])

    def test_quit_without_launcher_refused(self):
        c = self.client()
        self.error(c.post("/api/quit"), 409)

    def test_presence_without_launcher(self):
        # Only the launcher stops the server when the page closes; here the
        # page is told there is nothing to hold open.
        c = self.client()
        self.assertEqual(c.get("/api/presence").status_code, 204)

    def test_quit_calls_launcher(self):
        called = []
        session = Session(data_file=self.path)
        self.addCleanup(session.close)
        app = create_app(session=session, on_quit=lambda: called.append(1))
        with TestClient(app, base_url="http://127.0.0.1") as c:
            self.assertTrue(self.ok(c.get("/api/state"))["status"]["can_quit"])
            self.ok(c.post("/api/quit"))
        self.assertEqual(called, [1])


if __name__ == "__main__":
    unittest.main()
