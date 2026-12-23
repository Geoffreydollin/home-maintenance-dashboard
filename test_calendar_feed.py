"""Tests for calendar_feed.py. Run: py -m unittest"""
import json
import os
import tempfile
import time
import unittest
from datetime import date, datetime
from unittest import mock

import calendar_feed as feed

ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:weekly
DTSTART:20260105T140000Z
DTEND:20260105T150000Z
RRULE:FREQ=WEEKLY
EXDATE:20260112T140000Z
SUMMARY:Piano
DESCRIPTION:private notes
END:VEVENT
BEGIN:VEVENT
UID:trip
DTSTART;VALUE=DATE:20260106
DTEND;VALUE=DATE:20260109
SUMMARY:Trip
END:VEVENT
BEGIN:VEVENT
UID:gone
DTSTART:20260106T140000Z
DTEND:20260106T150000Z
STATUS:CANCELLED
SUMMARY:Cancelled thing
END:VEVENT
BEGIN:VEVENT
UID:floating
DTSTART:20260107T200000
DTEND:20260108T000000
SUMMARY:Party
END:VEVENT
END:VCALENDAR
""".replace(b"\n", b"\r\n")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(feed, "CONFIG", os.path.join(tmp.name, "c.json"))
        p.start(); self.addCleanup(p.stop)
        self.addCleanup(feed._feeds.clear)
        feed._feeds.clear()

    def configure(self, *entries):
        with open(feed.CONFIG, "w", encoding="utf-8") as f:
            json.dump({"calendars": list(entries)}, f)

    def loaded(self, url="https://x/a.ics", **state):
        feed._feeds[url] = {"query": feed.parse(ICS), "ok_at": time.time(),
                            "tried_at": time.time(), "busy": False, "error": None, **state}


class Events(Base):
    def titles(self, start, days):
        return [e["title"] for e in feed.get(start, days)["events"]]

    def setUp(self):
        super().setUp()
        self.configure({"name": "A", "url": "https://x/a.ics"})
        self.loaded()

    def test_recurrence_exceptions_and_cancellations(self):
        self.assertEqual(self.titles(date(2026, 1, 5), 7), ["Piano", "Trip", "Party"])
        self.assertEqual(self.titles(date(2026, 1, 12), 7), [])        # EXDATE
        self.assertEqual(self.titles(date(2026, 1, 19), 7), ["Piano"])

    def test_all_day_end_is_inclusive_and_exclusive_day_is_free(self):
        trip = [e for e in feed.get(date(2026, 1, 8), 1)["events"] if e["title"] == "Trip"][0]
        self.assertEqual((trip["start"], trip["end"]), ("2026-01-06", "2026-01-08"))
        self.assertEqual(self.titles(date(2026, 1, 9), 1), [])

    def test_event_ending_at_midnight_is_not_on_the_next_day(self):
        self.assertIn("Party", self.titles(date(2026, 1, 7), 1))
        self.assertNotIn("Party", self.titles(date(2026, 1, 8), 1))

    def test_floating_time_is_kept_as_local(self):
        party = feed.get(date(2026, 1, 7), 1)["events"][-1]
        self.assertEqual(datetime.fromisoformat(party["start"]).hour, 20)

    def test_response_has_no_link_or_description(self):
        text = json.dumps(feed.get(date(2026, 1, 5), 7))
        self.assertNotIn("https://", text)
        self.assertNotIn("private notes", text)

    def test_range_is_capped(self):
        self.assertEqual(feed.get(date(2026, 1, 5), 9999)["days"], feed.MAX_DAYS)


class Feeds(Base):
    def test_failure_keeps_last_copy_and_hides_link(self):
        self.configure({"name": "A", "url": "https://x/secret.ics"})
        self.loaded("https://x/secret.ics")
        with mock.patch.object(feed, "fetch", side_effect=OSError("https://x/secret.ics")), \
                mock.patch("builtins.print") as printed:
            feed._refresh("https://x/secret.ics")
        out = feed.get(date(2026, 1, 5), 7)
        self.assertTrue(out["calendars"][0]["error"])
        self.assertEqual(len(out["events"]), 3)
        self.assertNotIn("secret", str(printed.call_args))

    def test_first_load_reports_loading(self):
        self.configure({"name": "A", "url": "https://x/a.ics"})
        with mock.patch.object(feed.threading, "Thread"):
            out = feed.get(date(2026, 1, 5), 7)
        self.assertTrue(out["loading"])

    def test_config(self):
        self.assertFalse(feed.get(date(2026, 1, 5), 7)["configured"])
        self.configure({"name": "A", "url": "webcal://x/a.ics"},
                       {"name": "Bad", "url": "file:///etc/passwd"}, "junk",
                       {"name": "B", "url": "https://x/b.ics", "color": "red;x"})
        cals = feed.load_config()
        self.assertEqual([c["name"] for c in cals], ["A", "B"])
        self.assertEqual(cals[0]["url"], "https://x/a.ics")
        self.assertEqual(cals[1]["color"], feed.PALETTE[1])

    def test_not_a_calendar(self):
        with self.assertRaises(ValueError):
            feed.parse(b"<html>sign in</html>")


if __name__ == "__main__":
    unittest.main()
