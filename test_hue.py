"""Tests for the Hue client (hue.py) and /api/lights. No bridge needed."""
import os
import tempfile
import unittest
from unittest import mock

import app as webapp
import hue

ROOM, ZONE, EMPTY = "room-1", "zone-1", "room-2"
LIGHT = "11111111-2222-3333-4444-555555555555"
HOUSE = "99999999-2222-3333-4444-555555555555"
SCENE = "aaaaaaaa-2222-3333-4444-555555555555"
DATA = {
    "room": [{"id": ROOM, "metadata": {"name": "Kitchen"}, "services": [{"rid": LIGHT, "rtype": "grouped_light"}]},
             {"id": EMPTY, "metadata": {"name": "Attic"}, "services": []}],
    "zone": [{"id": ZONE, "metadata": {"name": "Downstairs"}, "services": [{"rid": HOUSE, "rtype": "grouped_light"}]}],
    "grouped_light": [
        {"id": LIGHT, "on": {"on": True}, "dimming": {"brightness": 0.4}, "owner": {"rtype": "room"}},
        {"id": HOUSE, "on": {"on": False}, "dimming": {"brightness": 0.0}, "owner": {"rtype": "bridge_home"}}],
    "scene": [{"id": SCENE, "metadata": {"name": "Relax"}, "group": {"rid": ROOM}, "status": {"active": "static"}}],
}


class FakeBridge:
    """Stands in for hue._Bridge. `answers` maps host -> certificate fingerprint."""
    answers, sent, pressed = {}, [], False

    def __init__(self, host, fingerprint=None, key=None):
        if host not in self.answers or (fingerprint and fingerprint != self.answers[host]):
            raise hue.HueError("no")
        self.host, self.key, self.fingerprint = host, key, self.answers[host]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def list(self, kind):
        if self.key != "good":
            raise hue.NotPaired("no")
        return DATA[kind]

    def call(self, method, path, body=None):
        if path == "/api/config":
            return {"modelid": "BSB003"}
        if path == "/api":
            return ([{"success": {"username": "good"}}] if FakeBridge.pressed
                    else [{"error": {"type": 101}}])
        self.sent.append((path.rsplit("/", 2)[1:], body))
        return {}


class Hue(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = os.path.join(folder.name, "hue.json")
        self.devices = [{"ip": "10.0.0.2", "vendor": "Signify"}, {"ip": "10.0.0.9", "vendor": "Sonos"}]
        for target, name, value in ((hue, "DATA_FILE", self.file), (hue, "_Bridge", FakeBridge),
                                    (hue.network, "get_devices", lambda: self.devices)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        FakeBridge.answers, FakeBridge.sent, FakeBridge.pressed = {"10.0.0.2": "print"}, [], False

    def pair(self):
        FakeBridge.pressed = True
        self.assertTrue(hue.apply({"action": "pair"})["paired"])

    def test_pairing_waits_for_the_button(self):
        self.assertEqual(hue.view()["status"], "unpaired")
        self.assertFalse(hue.apply({"action": "pair"})["paired"])
        self.assertFalse(os.path.exists(self.file))
        self.pair()
        self.assertEqual(hue.view()["status"], "ok")

    def test_no_bridge_on_the_network(self):
        self.devices.clear()
        self.assertEqual(hue.view()["status"], "none")

    def test_rooms(self):
        self.pair()
        rooms = hue.view()["rooms"]
        self.assertEqual([(r["name"], r["kind"], r["on"], r["level"]) for r in rooms],
                         [("Kitchen", "room", True, 1), ("Downstairs", "zone", False, None)])
        self.assertEqual(rooms[0]["scenes"], [{"id": SCENE, "name": "Relax", "active": True}])

    def test_actions(self):
        self.pair()
        for payload in ({"action": "set", "id": LIGHT, "on": False}, {"action": "set", "id": LIGHT, "level": 40},
                        {"action": "scene", "id": SCENE}, {"action": "all_off"}):
            hue.apply(payload)
        self.assertEqual(FakeBridge.sent, [
            (["grouped_light", LIGHT], {"on": {"on": False}}),
            (["grouped_light", LIGHT], {"on": {"on": True}, "dimming": {"brightness": 40}}),
            (["scene", SCENE], {"recall": {"action": "active"}}),
            (["grouped_light", HOUSE], {"on": {"on": False}})])

    def test_bad_requests_never_reach_the_bridge(self):
        self.pair()
        for payload in ({}, {"action": "set", "id": "../../api", "on": True}, {"action": "set", "id": LIGHT},
                        {"action": "set", "id": LIGHT, "level": 0}, {"action": "set", "id": LIGHT, "level": True},
                        {"action": "set", "id": LIGHT + "\n", "on": True}, {"action": "scene"}):
            with self.assertRaises(ValueError, msg=payload):
                hue.apply(payload)
        self.assertEqual(FakeBridge.sent, [])

    def test_follows_the_bridge_to_a_new_address_but_not_an_impostor(self):
        self.pair()
        self.devices = [{"ip": "10.0.0.3", "vendor": "Signify"}, {"ip": "10.0.0.4", "vendor": "Signify"}]
        FakeBridge.answers = {"10.0.0.2": "other", "10.0.0.3": "other"}
        self.assertEqual(hue.view()["status"], "offline")
        FakeBridge.answers["10.0.0.4"] = "print"
        self.assertEqual(hue.view()["status"], "ok")
        self.assertEqual(hue._load()["host"], "10.0.0.4")

    def test_api_never_returns_the_key(self):
        self.pair()
        client = webapp.app.test_client()
        self.assertNotIn("good", client.get("/api/lights").get_data(as_text=True))
        self.assertEqual(client.post("/api/lights", json={"action": "nope"}).status_code, 400)
        FakeBridge.answers = {}
        self.assertEqual(client.post("/api/lights", json={"action": "all_off"}).status_code, 502)


if __name__ == "__main__":
    unittest.main()
