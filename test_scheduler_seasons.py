"""Tests for custom intervals, seasons and right-time-of-year scheduling."""
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

import app as webapp
import scheduler
import storage


def custom(every, unit, **extra):
    return {"frequency": "custom", "interval": {"every": every, "unit": unit}, **extra}


class CustomIntervals(unittest.TestCase):
    def test_days_weeks_months(self):
        done = date(2026, 6, 15)
        self.assertEqual(scheduler.compute_next_due(custom(10, "days"), done), date(2026, 6, 25))
        self.assertEqual(scheduler.compute_next_due(custom(6, "weeks"), done), date(2026, 7, 27))
        self.assertEqual(scheduler.compute_next_due(custom(2, "months"), done), date(2026, 8, 15))

    def test_every_other_week_keeps_its_weekday(self):
        task = custom(2, "weeks", schedule={"days_of_week": ["Monday"]})
        self.assertEqual(scheduler.compute_next_due(task, date(2026, 6, 15)), date(2026, 6, 29))
        # Done two days late: still a Monday.
        self.assertEqual(scheduler.compute_next_due(task, date(2026, 6, 17)), date(2026, 6, 29))

    def test_done_the_night_before_is_not_due_again_tomorrow(self):
        task = {"frequency": "twice_weekly", "next_due": "2026-06-18",
                "schedule": {"days_of_week": ["Monday", "Thursday"]}}
        self.assertEqual(scheduler.compute_next_due(task, date(2026, 6, 17)), date(2026, 6, 22))

    def test_rejects_bad_values(self):
        for bad in (None, {}, {"every": 0, "unit": "days"}, {"every": True, "unit": "days"},
                    {"every": 2, "unit": "years"}, {"every": 1.5, "unit": "days"}):
            self.assertFalse(scheduler.valid_interval(bad), bad)
        for bad in ([], [0], [13], "May", [1.0], [True]):
            self.assertFalse(scheduler.valid_months(bad), bad)


class RightTimeOfYear(unittest.TestCase):
    may = {"frequency": "annual", "months": [5]}
    spring_fall = {"frequency": "biannual", "months": [4, 10]}

    def test_annual_stays_in_its_month(self):
        for done in (date(2027, 2, 1), date(2027, 4, 20), date(2027, 5, 10), date(2027, 5, 31),
                     date(2027, 7, 28), date(2027, 12, 20)):
            self.assertEqual(scheduler.compute_next_due(self.may, done), date(2028, 5, 15), done)

    def test_twice_a_year_alternates(self):
        self.assertEqual(scheduler.compute_next_due(self.spring_fall, date(2027, 4, 10)), date(2027, 10, 15))
        self.assertEqual(scheduler.compute_next_due(self.spring_fall, date(2027, 10, 20)), date(2028, 4, 15))

    def test_missed_one_keeps_nagging(self):
        task = {**self.may, "next_due": "2027-05-15"}
        self.assertEqual(scheduler.effective_due(task, date(2027, 8, 1)), (date(2027, 5, 15), False))


class Seasons(unittest.TestCase):
    mow = {"frequency": "weekly", "schedule": {"day_of_week": "Monday"},
           "months": [3, 4, 5, 6, 7, 8, 9, 10, 11]}
    winter = {"frequency": "monthly", "months": [11, 12, 1, 2]}

    def test_last_one_of_the_season_skips_to_the_next(self):
        self.assertEqual(scheduler.compute_next_due(self.mow, date(2026, 11, 30)), date(2027, 3, 1))
        self.assertEqual(scheduler.compute_next_due(self.mow, date(2026, 11, 16)), date(2026, 11, 23))

    def test_paused_out_of_season_and_not_overdue_after(self):
        task = {**self.mow, "next_due": "2026-11-23"}
        self.assertEqual(scheduler.effective_due(task, date(2026, 12, 20)), (date(2027, 3, 1), True))
        self.assertEqual(scheduler.effective_due(task, date(2027, 3, 3)), (date(2027, 3, 1), False))
        self.assertEqual(scheduler.effective_due(task, date(2026, 11, 30)), (date(2026, 11, 23), False))

    def test_season_across_new_year(self):
        task = {**self.winter, "next_due": "2026-12-28"}
        self.assertEqual(scheduler.effective_due(task, date(2027, 1, 10)), (date(2026, 12, 28), False))
        self.assertEqual(scheduler.effective_due(task, date(2027, 6, 1)), (date(2027, 11, 1), True))

    def test_every_month_combination_terminates_in_season(self):
        for bits in range(1, 4096):
            months = [m for m in range(1, 13) if bits >> (m - 1) & 1]
            for freq in ("monthly", "annual"):
                task = {"frequency": freq, "months": months, "next_due": "2026-01-31"}
                due = scheduler.compute_next_due(task, date(2026, 1, 31))
                self.assertIn(due.month, months)
                self.assertGreater(due, date(2026, 1, 31))
                scheduler.effective_due(task, date(2026, 8, 31))


class Reschedule(unittest.TestCase):
    today = date(2026, 12, 23)

    def test_counts_from_last_completion_but_never_lands_in_the_past(self):
        self.assertEqual(scheduler.reschedule(custom(2, "weeks"), date(2026, 12, 20), self.today), date(2027, 1, 3))
        self.assertEqual(scheduler.reschedule(custom(2, "days"), date(2026, 12, 1), self.today), self.today)

    def test_never_done_only_moves_sooner(self):
        task = custom(1, "months", next_due="2027-07-01")
        self.assertEqual(scheduler.reschedule(task, None, self.today), date(2027, 1, 23))
        task = custom(6, "months", next_due="2027-01-05")
        self.assertEqual(scheduler.reschedule(task, None, self.today), date(2027, 1, 5))


class LiveData(unittest.TestCase):
    """Migration and API, against a throwaway copy of the data file."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "tasks.json")
        patch = mock.patch.object(storage, "DATA_FILE", self.path)
        patch.start()
        self.addCleanup(patch.stop)
        self.client = webapp.app.test_client()

    def write_v1(self):
        with open(storage.SEED_FILE, encoding="utf-8") as fh:
            tasks = [{k: v for k, v in t.items() if k != "months"} for t in json.load(fh)]
        tasks = [{**t, "next_due": "2027-07-28"} for t in tasks if t["id"] != "hvac-drain-line"]
        by_id = {t["id"]: t for t in tasks}
        by_id["hvac-filter"].update(priority="low", next_due="2027-01-19")
        by_id["elec-ceiling-fan"].update(frequency="monthly")
        state = {"version": 1, "tasks": tasks,
                 "history": [{"task_id": "roof-pro-inspect", "completed_at": "2026-12-01T09:00:00"}]}
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        return state

    def test_migration(self):
        before = self.write_v1()
        state = storage.load_state(date(2026, 12, 23))
        by_id = {t["id"]: t for t in state["tasks"]}
        self.assertEqual(by_id["wd-hurricane-shutters"]["next_due"], "2027-05-15")
        self.assertEqual(by_id["roof-pro-inspect"]["next_due"], "2027-04-15")
        self.assertEqual((by_id["hvac-filter"]["priority"], by_id["hvac-filter"]["next_due"]), ("low", "2027-01-19"))
        self.assertNotIn("months", by_id["elec-ceiling-fan"])  # user changed its frequency
        self.assertIn("hvac-drain-line", by_id)
        self.assertEqual(state["history"], before["history"])
        with open(self.path + ".v1.bak", encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), before)
        # Runs once: a second load changes nothing.
        self.assertEqual(storage.load_state(date(2026, 12, 24)), state)

    def test_edit_schedule(self):
        url = "/api/tasks/grass-cut"
        task = self.client.patch(url, json={"interval": {"every": 2, "unit": "weeks"},
                                            "days_of_week": ["Saturday"], "months": [3, 4, 5]}).get_json()
        self.assertEqual((task["frequency"], task["schedule"], task["months"]),
                         ("custom", {"days_of_week": ["Saturday"]}, [3, 4, 5]))
        self.assertEqual(date.fromisoformat(task["next_due"]).weekday(), 5)
        unchanged = self.client.patch(url, json={"interval": {"every": 0, "unit": "weeks"}, "months": [99],
                                                 "days_of_week": ["Someday"], "frequency": "hourly"}).get_json()
        self.assertEqual(unchanged, task)
        off = self.client.patch(url, json={"frequency": "as_needed"}).get_json()
        self.assertIsNone(off["next_due"])

    def test_create_task(self):
        res = self.client.post("/api/tasks", json={"name": "  Clean grill ", "interval": {"every": 6, "unit": "weeks"}})
        self.assertEqual(res.status_code, 201)
        task = res.get_json()
        self.assertEqual(task["name"], "Clean grill")
        self.assertEqual(task["next_due"], (date.today() + timedelta(weeks=6)).isoformat())
        listed = [t for t in self.client.get("/api/state").get_json()["tasks"] if t["id"] == task["id"]]
        self.assertEqual((listed[0]["interval_days"], listed[0]["paused"]), (42, False))
        self.assertEqual(self.client.post("/api/tasks", json={"name": " "}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
