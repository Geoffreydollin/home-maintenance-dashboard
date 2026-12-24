"""Tests for the Equipment app's state (equipment.py) and its API."""
import os
import tempfile
import unittest
from datetime import date
from unittest import mock

import app as webapp
import equipment

TODAY = date(2026, 12, 24)
NEXT_YEAR = date(2027, 1, 1)


class Equipment(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(equipment, "DATA_FILE", os.path.join(folder.name, "e.json"))
        patch.start()
        self.addCleanup(patch.stop)

    def do(self, action, **fields):
        return equipment.apply({"action": action, **fields}, TODAY)

    def item(self, name, year, life=10, cost=1000):
        return self.do("save", name=name, year=year, life=life, cost=cost)

    def test_starts_empty(self):
        v = equipment.view(TODAY)
        self.assertEqual((v["items"], v["total"]), ([], 0))
        self.assertEqual([v["years"][0]["year"], v["years"][-1]["year"]], [2026, 2036])

    def test_added_kinds_have_defaults_but_no_date(self):
        v = self.do("add", kinds=["ac", "dishwasher", "ac"])
        self.assertEqual([(i["name"], i["life"], i["due"]) for i in v["items"]],
                         [("Air conditioner", 9, None)] * 2 + [("Dishwasher", 9, None)])
        self.assertEqual(v["items"][0]["usual"], [5, 12])
        self.assertEqual(v["total"], 0)      # undated items aren't in the plan

    def test_plan(self):
        self.item("Past it", 2000, cost=300)
        self.item("This year", 2016, cost=200)
        self.item("Next year", 2017, cost=5000)
        self.item("Last in range", 2026, cost=None)
        v = self.item("Beyond", 2026, life=11, cost=9999)
        by_year = {y["year"]: (len(y["items"]), y["cost"]) for y in v["years"] if y["items"]}
        self.assertEqual(by_year, {2026: (2, 500), 2027: (1, 5000), 2036: (1, 0)})
        self.assertEqual((v["total"], v["per_year"]), (5500, 550))
        self.assertEqual([i["name"] for i in v["items"]],
                         ["Past it", "This year", "Next year", "Last in range", "Beyond"])

    def test_plan_rolls_over_at_new_year(self):
        self.item("Heater", 2017)
        first = equipment.view(NEXT_YEAR)["years"][0]
        self.assertEqual((first["year"], len(first["items"])), (2027, 1))

    def test_edit_keeps_kind_and_remove(self):
        i = self.do("add", kinds=["ac"])["items"][0]
        v = self.do("save", id=i["id"], kind="fridge", name="Upstairs AC", year=2020, life=12, cost=9000)
        self.assertEqual((v["items"][0]["kind"], v["items"][0]["due"]), ("ac", 2032))
        self.assertEqual(self.do("remove", id=i["id"])["items"], [])

    def test_bad_input_changes_nothing(self):
        good = {"name": "X", "year": 2020, "life": 10, "cost": 5}
        for bad in ({"name": " "}, {"year": 2027}, {"year": 1800}, {"year": "2020"}, {"life": 0},
                    {"life": None}, {"life": True}, {"cost": -1}, {"cost": 1.5}, {"kind": "spaceship"},
                    {"id": "nope"}):
            with self.assertRaises(ValueError, msg=bad):
                self.do("save", **{**good, **bad})
        for kinds in ([], None, ["spaceship"], "ac"):
            with self.assertRaises(ValueError):
                self.do("add", kinds=kinds)
        self.assertEqual(equipment.view(TODAY)["items"], [])

    def test_catalog_is_sane(self):
        for kind, (name, _, low, high, cost) in equipment.CATALOG.items():
            self.assertTrue(name and 1 <= low <= high <= 40 and 0 < cost < 50000, kind)

    def test_api(self):
        client = webapp.app.test_client()
        res = client.post("/api/equipment", json={"action": "add", "kinds": ["fridge"]})
        self.assertEqual((res.status_code, len(res.get_json()["items"])), (200, 1))
        self.assertEqual(len(client.get("/api/equipment").get_json()["items"]), 1)
        for bad in ({"action": "nope"}, [1], {"action": "remove", "id": "x"}, {"action": "add", "kinds": [[]]}):
            self.assertEqual(client.post("/api/equipment", json=bad).status_code, 400)


if __name__ == "__main__":
    unittest.main()
