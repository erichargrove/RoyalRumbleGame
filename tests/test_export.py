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
            self.assertEqual(c.get("/api/export.csv",
                                   headers={"host": "evil.example"}).status_code,
                             403)


if __name__ == "__main__":
    unittest.main()
