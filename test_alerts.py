"""Tests for alerts.py and backup_status.py. Run: py -m unittest"""
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import alerts
import backup_status


def feature(event="Tornado Warning", severity="Extreme", vtec=None, **over):
    props = {"id": "urn:1", "event": event, "severity": severity, "status": "Actual",
             "messageType": "Alert", "sent": "2026-06-01T12:00:00-04:00",
             "ends": None, "expires": "2099-01-01T00:00:00+00:00", "parameters": {}}
    if vtec:
        props["parameters"]["VTEC"] = [vtec]
    params = over.pop("parameters", {})
    props["parameters"].update(params)
    props.update(over)
    return {"properties": props}


NEW = "/O.NEW.KTBW.TO.W.0012.260601T1600Z-260601T1645Z/"
CON = "/O.CON.KTBW.TO.W.0012.000000T0000Z-260601T1645Z/"


class Shape(unittest.TestCase):
    def tiers(self, *features):
        return [a["tier"] for a in alerts.shape({"features": list(features)})]

    def test_tiers(self):
        self.assertEqual(self.tiers(feature()), ["takeover"])
        self.assertEqual(self.tiers(feature("Severe Thunderstorm Warning", "Severe")), ["banner"])
        self.assertEqual(self.tiers(feature("Tornado Watch", "Extreme")), ["banner"])
        self.assertEqual(self.tiers(feature("Rip Current Statement", "Moderate")), ["info"])

    def test_extreme_damage_tag_escalates_to_takeover(self):
        f = feature("Flash Flood Warning", "Severe",
                    parameters={"flashFloodDamageThreat": ["CATASTROPHIC"]})
        self.assertEqual(self.tiers(f), ["takeover"])

    def test_update_keeps_key_and_newest_wins(self):
        out = alerts.shape({"features": [
            feature(vtec=CON, id="urn:2", sent="2026-06-01T12:10:00-04:00", description="new"),
            feature(vtec=NEW, id="urn:1", description="old")]})
        self.assertEqual([(a["key"], a["description"]) for a in out],
                         [("KTBW.TO.W.0012", "new")])

    def test_escalation_changes_key(self):
        a = alerts.shape({"features": [feature(vtec=NEW)]})[0]["key"]
        b = alerts.shape({"features": [feature(
            vtec=CON, parameters={"tornadoDamageThreat": ["CATASTROPHIC"]})]})[0]["key"]
        self.assertNotEqual(a, b)

    def test_drops_tests_and_cancellations(self):
        self.assertEqual(self.tiers(feature(status="Test"), feature(messageType="Cancel")), [])

    def test_most_urgent_first(self):
        self.assertEqual(self.tiers(feature("Flood Advisory", "Minor", id="a"),
                                    feature("Flood Watch", "Severe", id="b"), feature(id="c")),
                         ["takeover", "banner", "info"])

    def test_error_document_is_not_read_as_all_clear(self):
        with self.assertRaises(ValueError):
            alerts.shape({"title": "Bad Request", "status": 400})

    def test_unwrap(self):
        self.assertEqual(alerts._unwrap("one\ntwo\n\n- a\n- b"), "one two\n\n- a\n- b")


class Get(unittest.TestCase):
    def setUp(self):
        saved = dict(alerts._cache)
        self.addCleanup(alerts._cache.update, saved)
        alerts._cache.update(alerts=None, ok_at=0.0, tried_at=0.0, started=time.time())
        p = mock.patch("weather.load_config", return_value={"latitude": 28, "longitude": -82})
        p.start(); self.addCleanup(p.stop)

    def test_failure_keeps_unexpired_and_drops_expired(self):
        now = datetime.now(timezone.utc)
        alerts._cache.update(ok_at=time.time() - 600, tried_at=time.time() - 600, alerts=[
            {"event": "live", "until": (now + timedelta(hours=1)).isoformat()},
            {"event": "gone", "until": (now - timedelta(minutes=1)).isoformat()}])
        with mock.patch("alerts._fetch", side_effect=OSError):
            out = alerts.get()
        self.assertEqual([a["event"] for a in out["alerts"]], ["live"])
        self.assertTrue(out["available"])

    def test_long_outage_is_reported(self):
        alerts._cache["started"] = time.time() - 7200
        with mock.patch("alerts._fetch", side_effect=OSError):
            out = alerts.get()
        self.assertFalse(out["available"])
        self.assertFalse(out["ok"])

    def test_cached_between_calls(self):
        with mock.patch("alerts._fetch", return_value=[]) as f:
            alerts.get(); alerts.get()
        self.assertEqual(f.call_count, 1)

    def test_example_location_is_never_used(self):
        with mock.patch("weather.load_config", return_value={}) as lc, \
                mock.patch("alerts._fetch") as f:
            self.assertEqual(alerts.get()["error"], "no_location")
        lc.assert_called_with(include_example=False)
        f.assert_not_called()


class Backup(unittest.TestCase):
    def test_states(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(backup_status.check(d, now)["configured"])
            os.mkdir(os.path.join(d, "history"))
            self.assertEqual(backup_status.check(d, now)["problem"], "stale")
            open(os.path.join(d, "history", "tasks-1.json"), "w").close()
            self.assertIsNone(backup_status.check(d, now)["problem"])
            with mock.patch("backup_status._oldest_unpushed", return_value=now - 3 * 86400):
                self.assertEqual(backup_status.check(d, now)["problem"], "not_pushed")
            self.assertEqual(backup_status.check(d, now + 3 * 86400)["problem"], "stale")


if __name__ == "__main__":
    unittest.main()
