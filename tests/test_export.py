"""History export (JSON and CSV), directly and through the API.

Every test works on a data file in a fresh temporary directory.
"""

import csv
import io
import os
import random
import shutil
import tempfile
import unittest
import warnings
from datetime import timedelta, timezone

from royalrumble import export
from royalrumble.game import Game

try:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Using `httpx`")
        from fastapi.testclient import TestClient
    from royalrumble.app import Session, create_app
except ImportError:
    TestClient = None


class ExportTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="royalrumble_export_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "data.json")
        self.g = Game(self.path, rng=random.Random(3))
        self.addCleanup(self.g.close)
        self.g.set_players(["Eric", "Sam"])
        r, _ = self.g.create_rumble("=Royal Rumble 1997", 30, "Men's")
        self.id = r["id"]
        self.g.start(self.id)
        self.a = [w["number"] for w in r["wrestlers"] if w["player"] == 0][0]
        self.x = [w["number"] for w in r["wrestlers"] if w["player"] == 1][0]
        self.g.update_wrestler(self.id, 0, self.a, name="=HYPERLINK(1)",
                               winner=True)
        self.g.eliminate(self.id, 0, self.a, "opponent", 1)
        self.g.update_wrestler(self.id, 1, self.x, name="Zoë 🥊",
                               non_roster=True)

    def finish(self):
        self.g.finish(self.id)

    def rows(self):
        return list(csv.DictReader(io.StringIO(export.to_csv(self.g.data))))

    def test_only_finished_rumbles(self):
        self.assertEqual(self.rows(), [])
        self.assertEqual(export.to_json(self.g.data)["rumbles"], [])
        self.finish()
        self.assertEqual(len(self.rows()), 10)

    def test_csv_rows(self):
        self.finish()
        rows = self.rows()
        self.assertEqual(list(rows[0]), export.CSV_COLUMNS)
        a = next(r for r in rows if r["number"] == str(self.a))
        self.assertEqual(a["player"], "Eric")
        self.assertEqual(a["label"], "Men's")
        self.assertEqual(a["event"], "'=Royal Rumble 1997")
        self.assertEqual(a["wrestler"], "'=HYPERLINK(1)")  # no formulas
        self.assertEqual((a["eliminations"], a["opponent_eliminations"]),
                         ("1", "1"))
        self.assertEqual((a["final_four"], a["winner"]), ("yes", "yes"))
        self.assertEqual(a["points"], "17")
        self.assertEqual(a["player_total"], "17")
        self.assertEqual(a["rumble_won_by"], "Eric")
        x = next(r for r in rows if r["number"] == str(self.x))
        self.assertEqual(x["wrestler"], "Zoë 🥊")
        self.assertEqual(x["points"], "2")
        self.assertEqual(x["player_total"], "2")

    def test_json(self):
        self.finish()
        out = export.to_json(self.g.data)
        self.assertEqual(out["players"], ["Eric", "Sam"])
        r = out["rumbles"][0]
        self.assertEqual(r["scores"], [17, 2])
        self.assertEqual(r["won_by"], "Eric")
        self.assertEqual(r["event"], "=Royal Rumble 1997")
        self.assertEqual(out["events"][0]["points"], [17, 2])
        self.assertEqual(out["totals"]["players"][0]["games_won"], 1)
        # The game's data is not changed by exporting.
        self.assertNotIn("points", self.g.data["rumbles"][0]["wrestlers"][0])

    def test_formula_prefixes_escaped(self):
        for text in ("+1", "-1", "@SUM(A1)", "\tTab", "=1"):
            with self.subTest(text=text):
                self.assertEqual(export._cell(text), "'" + text)
        # Only at the start, and numbers stay numbers.
        self.assertEqual(export._cell("A-1"), "A-1")
        self.assertEqual(export._cell(-1), -1)
        self.g.update_wrestler(self.id, 1, self.x, name="+cmd")
        self.g.update_rumble(self.id, label="@here")
        self.finish()
        rows = self.rows()
        self.assertTrue(all(r["label"] == "'@here" for r in rows))
        self.assertEqual(next(r for r in rows if r["number"] == str(self.x))
                         ["wrestler"], "'+cmd")

    def test_date_is_local(self):
        self.finish()
        # 9:30 pm Eastern on Jan 25 is 02:30 UTC on Jan 26.
        self.g.data["rumbles"][0]["created"] = "2026-01-26T02:30:00Z"
        eastern = timezone(timedelta(hours=-5))
        rows = list(csv.DictReader(io.StringIO(
            export.to_csv(self.g.data, tz=eastern))))
        self.assertEqual({r["date"] for r in rows}, {"2026-01-25"})
        self.assertEqual({r["created_utc"] for r in rows},
                         {"2026-01-26T02:30:00Z"})
        utc = list(csv.DictReader(io.StringIO(
            export.to_csv(self.g.data, tz=timezone.utc))))
        self.assertEqual(utc[0]["date"], "2026-01-26")
        self.assertEqual(export.local_date("garbage"), "garbage")

    def finish_tie(self):
        """A second Rumble that ends 15 to 15."""
        r, _ = self.g.create_rumble("Royal Rumble 1998", 30, "")
        self.g.start(r["id"])
        p0 = [w["number"] for w in r["wrestlers"] if w["player"] == 0][0]
        p1 = [w["number"] for w in r["wrestlers"] if w["player"] == 1][0]
        self.g.update_wrestler(r["id"], 0, p0, winner=True)  # 10 + 5
        self.g.update_wrestler(r["id"], 1, p1, final_four=True)  # 5
        for _ in range(10):
            self.g.eliminate(r["id"], 1, p1, "plain", 1)  # + 10
        self.g.finish(r["id"])
        return r["id"]

    def test_several_rumbles_and_a_tie(self):
        self.finish()
        tie = self.finish_tie()
        rows = self.rows()
        self.assertEqual(len(rows), 20)
        # Oldest first, each Rumble's rows together.
        self.assertEqual([r["rumble_id"] for r in rows],
                         [str(self.id)] * 10 + [str(tie)] * 10)
        tied = [r for r in rows if r["rumble_id"] == str(tie)]
        self.assertEqual({r["rumble_won_by"] for r in tied}, {"tie"})
        self.assertEqual({r["player_total"] for r in tied}, {"15"})
        self.assertEqual({r["event"] for r in tied}, {"Royal Rumble 1998"})
        out = export.to_json(self.g.data)
        self.assertEqual([r["id"] for r in out["rumbles"]], [self.id, tie])
        self.assertIsNone(out["rumbles"][1]["won_by"])
        self.assertEqual(out["rumbles"][1]["scores"], [15, 15])
        self.assertEqual(out["totals"]["ties"], 1)
        self.assertEqual(len(out["events"]), 2)

    @unittest.skipIf(TestClient is None, "web dependencies not installed")
    def test_api_downloads(self):
        self.finish()
        self.g.close()
        session = Session(data_file=self.path)
        self.addCleanup(session.close)
        with TestClient(create_app(session=session),
                        base_url="http://127.0.0.1") as c:
            r = c.get("/api/export.csv")
            self.assertEqual(r.status_code, 200)
            self.assertIn("attachment", r.headers["content-disposition"])
            self.assertTrue(r.headers["content-type"].startswith("text/csv"))
            self.assertTrue(r.content.startswith("\ufeff".encode()))
            self.assertIn("Zoë 🥊", r.content.decode("utf-8-sig"))
            r = c.get("/api/export.json")
            self.assertEqual(r.status_code, 200)
            self.assertIn(".json", r.headers["content-disposition"])
            self.assertEqual(r.json()["rumbles"][0]["scores"], [17, 2])
            for url in ("/api/export.csv", "/api/export.json"):
                self.assertEqual(c.get(url, headers={"host": "evil.example"})
                                 .status_code, 403, url)

    def test_numbers_per_player(self):
        self.finish()
        before = len(self.rows())
        r, _ = self.g.create_rumble("Royal Rumble 1999")
        self.g.update_rumble(r["id"], numbers=2)
        self.g.start(r["id"])
        self.g.finish(r["id"])
        rows = self.rows()
        self.assertEqual({x["numbers_per_player"] for x in rows[:before]},
                         {"5"})
        self.assertEqual([x["numbers_per_player"] for x in rows[before:]],
                         ["2"] * 4)
        counts = [x["numbers_per_player"]
                  for x in export.to_json(self.g.data)["rumbles"]]
        self.assertEqual(counts, [5] * (len(counts) - 1) + [2])


if __name__ == "__main__":
    unittest.main()
