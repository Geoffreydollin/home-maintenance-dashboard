"""Tests for the Family app's state (family.py) and its API."""
import os
import tempfile
import unittest
from datetime import date
from unittest import mock

import app as webapp
import calendar_feed
import family

WED = date(2026, 12, 23)
THU = date(2026, 12, 24)
NEXT_MON = date(2026, 12, 28)


class Family(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for target, name, value in (
                (family, "DATA_FILE", os.path.join(folder.name, "family.json")),
                (calendar_feed, "CONFIG", os.path.join(folder.name, "none.json"))):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def do(self, action, day=WED, **fields):
        return family.apply({"action": action, **fields}, day)

    def people(self):
        self.do("person_save", name="Alex", color="#4ac7f0")
        return [p["id"] for p in self.do("person_save", name="Sam", color="#f6a721")["people"]]

    def test_starts_empty(self):
        v = family.view(WED)
        self.assertFalse(v["configured"])
        self.assertEqual([m["date"] for m in v["meals"]][::6], ["2026-12-23", "2026-12-29"])

    def test_chore_credit_undo_and_weekly_reset(self):
        alex, sam = self.people()
        chore = self.do("chore_save", title="Dishes", person=alex, stars=2)["chores"][0]
        self.do("chore_done", id=chore["id"], person=sam)       # Sam covered for Alex
        v = self.do("chore_done", id=chore["id"], person=sam)   # double tap
        self.assertEqual([p["stars"] for p in v["people"]], [0, 2])
        self.assertEqual((v["chores"][0]["done"], v["chores"][0]["done_by"]), (True, sam))
        self.assertFalse(family.view(THU)["chores"][0]["done"])
        v = self.do("chore_done", THU, id=chore["id"], person=alex)
        self.assertEqual([p["stars"] for p in v["people"]], [2, 2])
        self.assertEqual([p["stars"] for p in family.view(NEXT_MON)["people"]], [0, 0])
        v = self.do("chore_undo", THU, id=chore["id"])
        self.assertEqual([p["stars"] for p in v["people"]], [0, 2])

    def test_chore_weekdays(self):
        self.do("chore_save", title="Bins", days=["Monday", "Thursday"])
        self.assertEqual([family.view(d)["chores"][0]["today"] for d in (WED, THU, NEXT_MON)],
                         [False, True, True])

    def test_removing_a_person_frees_their_chores(self):
        alex, _ = self.people()
        chore = self.do("chore_save", title="Dishes", person=alex)["chores"][0]
        self.do("chore_done", id=chore["id"], person=alex)
        v = self.do("person_delete", id=alex)
        self.assertIsNone(v["chores"][0]["person"])
        self.assertEqual([p["name"] for p in v["people"]], ["Sam"])

    def test_shopping_list(self):
        milk = self.do("item_add", text="  Milk ")["shopping"][0]
        self.assertEqual(milk["text"], "Milk")
        self.assertEqual(len(self.do("item_add", text="milk")["shopping"]), 1)
        self.do("item_add", text="Eggs")
        self.do("item_toggle", id=milk["id"])
        v = self.do("items_clear")
        self.assertEqual([i["text"] for i in v["shopping"]], ["Eggs"])
        self.assertEqual(v["often_bought"], ["Milk"])
        self.assertEqual(self.do("item_add", text="Milk")["often_bought"], [])

    def test_meals(self):
        self.do("meal_set", date(2026, 12, 10), date="2026-12-10", text="Tacos")
        v = self.do("meal_set", date="2026-12-24", text="Roast")
        self.assertEqual((v["meals"][1]["text"], v["meal_ideas"]), ("Roast", ["Tacos"]))
        self.assertEqual(self.do("meal_set", date="2026-12-24", text="")["meals"][1]["text"], "")

    def test_bad_input_is_rejected_and_changes_nothing(self):
        before = family.view(WED)
        client = webapp.app.test_client()
        for bad in ({}, [], {"action": "nope"}, {"action": "item_add", "text": "  "},
                    {"action": "item_toggle", "id": "x"}, {"action": "meal_set", "date": "soon", "text": "x"},
                    {"action": "person_save", "name": "A", "color": "red;}"},
                    {"action": "chore_save", "title": "A", "days": ["Someday"]},
                    {"action": "chore_save", "title": "A", "days": [["x"]]},
                    {"action": "chore_save", "title": "A", "stars": 99},
                    {"action": "chore_save", "title": "A", "person": "ghost"}):
            self.assertEqual(client.post("/api/family", json=bad).status_code, 400, bad)
        self.assertEqual(family.view(WED), before)
        self.assertEqual(client.post("/api/family", json={"action": "item_add", "text": "Milk"}).status_code, 200)
        self.assertTrue(client.get("/api/family").get_json()["configured"])


if __name__ == "__main__":
    unittest.main()
