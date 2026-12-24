"""Tests for the Equipment app's state (equipment.py, home_facts.py) and its API."""
import json
import os
import tempfile
import unittest
from datetime import date
from unittest import mock

import app as webapp
import equipment
import home_facts
import storage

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

    def log(self, item, month, work="Serviced", **fields):
        return self.do("service_save", item=item, month=month, work=work, **fields)

    def test_service_history(self):
        ac = self.do("add", kinds=["ac"])["items"][0]["id"]
        self.log(ac, "2024-05", who="Cool Air", cost=150)
        self.log(None, "2026-12", "Repaired", note="Front door lock", who="Bob")
        v = self.log(ac, "2026-12", "Repaired", note="New capacitor", who="Cool Air")
        self.assertEqual([(s["month"], s["item_name"], s["note"]) for s in v["service"]],
                         [("2026-12", "Air conditioner", "New capacitor"),
                          ("2026-12", None, "Front door lock"), ("2024-05", "Air conditioner", "")])
        self.assertEqual(v["helpers"], ["Cool Air", "Bob"])
        self.assertIsNone(v["items"][0]["year"])
        last = v["service"][0]["id"]
        v = self.log(ac, "2026-11", "Repaired", id=last, cost=300)
        self.assertEqual((len(v["service"]), v["service"][1]["cost"]), (3, 300))
        self.assertEqual(len(self.do("service_remove", id=last)["service"]), 2)

    def test_replacing_resets_the_age(self):
        ac = self.item("AC", 2010)["items"][0]["id"]
        self.assertEqual(self.log(ac, "2026-10", "Replaced")["items"][0]["due"], 2036)
        self.assertEqual(self.log(ac, "2012-01", "Replaced")["items"][0]["year"], 2026)

    def test_removed_item_keeps_history_and_can_come_back(self):
        ac = self.item("AC", 2020)["items"][0]["id"]
        self.item("Lamp", 2020)
        lamp = [i["id"] for i in self.item("Fan", 2020)["items"] if i["name"] == "Lamp"][0]
        self.log(ac, "2026-01")
        self.do("remove", id=lamp)
        v = self.do("remove", id=ac)
        self.assertEqual(([i["name"] for i in v["items"]], v["total"]), (["Fan"], 1000))
        self.assertEqual(v["service"][0]["item_name"], "AC")
        with self.assertRaises(ValueError):       # no history, so gone for good
            self.do("restore", id=lamp)
        self.assertEqual([i["name"] for i in self.do("restore", id=ac)["items"]], ["AC", "Fan"])

    def test_bad_service_is_refused(self):
        ac = self.do("add", kinds=["ac"])["items"][0]["id"]
        good = {"item": ac, "month": "2026-12", "work": "Serviced"}
        for bad in ({"month": "2027-01"}, {"month": "2026-13"}, {"month": None}, {"work": "Blessed"},
                    {"item": "nope"}, {"item": None}, {"cost": -5}, {"cost": "5"}, {"id": "nope"}):
            with self.assertRaises(ValueError, msg=bad):
                self.do("service_save", **{**good, **bad})
        self.assertEqual(equipment.view(TODAY)["service"], [])

    def test_file_from_before_service_history(self):
        storage._atomic_write(equipment.DATA_FILE, {"version": 1, "items": [
            {"id": "a", "kind": "ac", "name": "AC", "year": 2020, "life": 9, "cost": 10000}]})
        self.assertEqual(equipment.view(TODAY)["service"], [])
        self.assertEqual(len(self.log("a", "2026-12")["service"]), 1)

    def test_related_tasks_exist(self):
        with open(storage.SEED_FILE, encoding="utf-8") as fh:
            ids = {t["id"] for t in json.load(fh)}
        for kind, tasks in equipment.TASKS.items():
            self.assertIn(kind, equipment.CATALOG)
            self.assertLessEqual(set(tasks), ids)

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


class HomeFacts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(home_facts, "DATA_FILE", os.path.join(folder.name, "f.json"))
        patch.start()
        self.addCleanup(patch.stop)

    def test_save_edit_remove(self):
        client = webapp.app.test_client()

        def post(**body):
            res = client.post("/api/home-facts", json=body)
            return res.status_code, res.get_json()
        self.assertIn("Water shutoff", client.get("/api/home-facts").get_json()["suggestions"])
        post(action="save", name="Water shutoff", value="Left of the  garage")
        v = post(action="save", name="AC filter size", value="20x25x1")[1]
        self.assertEqual([(f["name"], f["value"]) for f in v["facts"]],
                         [("AC filter size", "20x25x1"), ("Water shutoff", "Left of the garage")])
        self.assertNotIn("Water shutoff", v["suggestions"])
        first = v["facts"][0]["id"]
        self.assertEqual(post(action="save", id=first, name="AC filter size", value="16x25x1")[1]["facts"][0]["value"], "16x25x1")
        for bad in ({"action": "save", "name": "X"}, {"action": "save", "value": "X"},
                    {"action": "remove", "id": "nope"}, {"action": "nope"}):
            self.assertEqual(post(**bad)[0], 400)
        self.assertEqual(len(post(action="remove", id=first)[1]["facts"]), 1)


if __name__ == "__main__":
    unittest.main()
