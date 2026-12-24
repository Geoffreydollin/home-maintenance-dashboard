"""Tests for the Sonos client (sonos.py) and /api/music. No speaker needed."""
import unittest
from unittest import mock

import app as webapp
import sonos


def member(uuid, name, host="192.168.1.70", extra=""):
    return f'<ZoneGroupMember UUID="{uuid}" ZoneName="{name}" Location="http://{host}:1400/xml/x.xml" {extra}/>'


def zones(*groups):
    return "<ZoneGroupState><ZoneGroups>" + "".join(
        f'<ZoneGroup Coordinator="{lead}">{"".join(members)}</ZoneGroup>' for lead, *members in groups
    ) + '</ZoneGroups><VanishedDevices><Device UUID="Z" ZoneName="Patio"/></VanishedDevices></ZoneGroupState>'


def track(inner):
    return ('<DIDL-Lite xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/" '
            f'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/"><item>{inner}</item></DIDL-Lite>')


class Parsing(unittest.TestCase):
    def test_groups(self):
        groups = sonos._parse_groups(zones(
            ("B", member("A", "Office"), member("B", "Kitchen", "192.168.1.71"), member("C", "Kitchen", extra='Invisible="1"')),
            ("D", member("D", "Den", "192.168.1.72"))))
        self.assertEqual([(g["id"], g["name"], g["base"]) for g in groups], [
            ("D", "Den", "http://192.168.1.72:1400"), ("B", "Kitchen + Office", "http://192.168.1.71:1400")])

    def test_only_talks_to_the_home_network(self):
        for host in ("8.8.8.8", "example.com"):
            self.assertEqual(sonos._parse_groups(zones(("A", member("A", "Den", host)))), [])

    def test_track(self):
        base = "http://192.168.1.70:1400"
        got = sonos._parse_track(track("<dc:title>Song &amp; Dance</dc:title><dc:creator>Band</dc:creator>"
                                       "<upnp:albumArtURI>/getaa?s=1&amp;u=x</upnp:albumArtURI>"), base)
        self.assertEqual(got, {"title": "Song & Dance", "artist": "Band", "art": base + "/getaa?s=1&u=x"})
        radio = sonos._parse_track(track("<dc:title>stream.mp3?id=4</dc:title><r:streamContent>Band - Song</r:streamContent>"
                                         "<upnp:albumArtURI>https://example.com/a.jpg</upnp:albumArtURI>"), base)
        self.assertEqual((radio["title"], radio["art"]), ("Band - Song", None))
        self.assertEqual(sonos._parse_track("NOT_IMPLEMENTED", base)["title"], "")
        for title in ("Who Are You?", "Why?", "R&amp;B"):
            self.assertTrue(sonos._parse_track(track(f"<dc:title>{title}</dc:title>"), base)["title"])


class Speakers(unittest.TestCase):
    def setUp(self):
        self.sent, self.broken = [], set()
        self.replies = {
            "GetZoneGroupState": {"ZoneGroupState": zones(("A", member("A", "Den")))},
            "GetTransportInfo": {"CurrentTransportState": "PLAYING"},
            "GetCurrentTransportActions": {"Actions": "Set, Stop, Pause, Play, Next"},
            "GetPositionInfo": {"TrackURI": "x-sonos:1", "TrackMetaData": track("<dc:title>Song</dc:title>")},
            "GetGroupVolume": {"CurrentVolume": "30"},
        }
        devices = [{"ip": "192.168.1.70", "vendor": "Sonos"}, {"ip": "192.168.1.5", "vendor": "Apple"}]

        def call(base, service, action, **args):
            if action in self.broken:
                raise sonos.SonosError("no")
            if action not in self.replies:
                self.sent.append((base, action, args.get("Adjustment")))
            return self.replies.get(action, {})
        for target, name, value in ((sonos, "_call", call), (sonos, "_last_seen", []),
                                    (sonos.network, "get_devices", lambda: devices)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.devices = devices

    def test_view(self):
        v = sonos.view()
        group = v["groups"][0]
        self.assertEqual((v["status"], group["title"], group["volume"], group["playing"]), ("ok", "Song", 30, True))
        self.assertEqual(group["can"], {"play": True, "pause": True, "next": True, "previous": False})

    def test_status_when_missing_or_silent(self):
        self.broken.add("GetTransportInfo")
        self.assertEqual(sonos.view()["status"], "offline")
        self.broken.add("GetZoneGroupState")
        self.assertEqual(sonos.view()["status"], "offline")
        self.devices.clear()
        sonos._last_seen.clear()
        self.assertEqual(sonos.view()["status"], "none")

    def test_actions(self):
        base = "http://192.168.1.70:1400"
        sonos.apply({"action": "louder", "id": "A"})
        self.assertEqual(self.sent, [(base, "SnapshotGroupVolume", None), (base, "SetRelativeGroupVolume", 5)])
        self.sent.clear()
        self.broken.add("Pause")                       # live radio
        sonos.apply({"action": "pause", "id": "A"})
        self.assertEqual(self.sent, [(base, "Stop", None)])

    def test_api_errors(self):
        client = webapp.app.test_client()
        self.assertEqual(client.post("/api/music", json={"action": "explode", "id": "A"}).status_code, 400)
        self.assertEqual(client.post("/api/music", json={"action": "play", "id": "http://8.8.8.8"}).status_code, 502)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
