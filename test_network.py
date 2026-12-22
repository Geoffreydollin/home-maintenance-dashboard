"""Unit tests for network.py pure helpers (no threads / no sockets)."""

import unittest
from unittest import mock

import network


def _mac(i):
    """A unique, valid, locally-administered MAC for the i-th synthetic device."""
    return f"02:00:00:{(i >> 16) & 0xFF:02x}:{(i >> 8) & 0xFF:02x}:{i & 0xFF:02x}"


class TestNormalizeMac(unittest.TestCase):
    def test_colon_lowercased(self):
        self.assertEqual(network.normalize_mac("A0:AD:9F:A1:E7:90"), "a0:ad:9f:a1:e7:90")

    def test_dashes_converted(self):
        self.assertEqual(network.normalize_mac("A0-AD-9F-A1-E7-90"), "a0:ad:9f:a1:e7:90")

    def test_rejects_junk(self):
        self.assertIsNone(network.normalize_mac("not-a-mac"))
        self.assertIsNone(network.normalize_mac(""))
        self.assertIsNone(network.normalize_mac(None))

    def test_rejects_all_zero_and_broadcast(self):
        self.assertIsNone(network.normalize_mac("00:00:00:00:00:00"))
        self.assertIsNone(network.normalize_mac("ff:ff:ff:ff:ff:ff"))


class TestOuiVendor(unittest.TestCase):
    def setUp(self):
        self._saved = network._OUI
        network._OUI = {"AABBCC": "TestCo"}

    def tearDown(self):
        network._OUI = self._saved

    def test_known_prefix(self):
        self.assertEqual(network.oui_vendor("aa:bb:cc:dd:ee:ff"), "TestCo")

    def test_unknown_prefix(self):
        self.assertEqual(network.oui_vendor("11:22:33:44:55:66"), "")

    def test_none(self):
        self.assertEqual(network.oui_vendor(None), "")


class TestParseIpNeigh(unittest.TestCase):
    SAMPLE = (
        "192.168.4.77 dev wlan0 lladdr a0:ad:9f:a1:e7:90 DELAY\n"
        "192.168.4.1 dev wlan0 lladdr 64:d9:c2:0a:45:d2 STALE\n"
        "fe80::66d9:c2ff:fe0a:45d2 dev wlan0 lladdr 64:d9:c2:0a:45:d2 router STALE\n"
        "192.168.4.99 dev wlan0  FAILED\n"
        "192.168.4.5 dev wlan0 lladdr 00:00:00:00:00:00 STALE\n"
    )

    def test_parses_valid_rows_only(self):
        rows = network.parse_ip_neigh(self.SAMPLE)
        # FAILED (no lladdr) and the all-zero MAC are dropped -> 3 rows.
        self.assertEqual(len(rows), 3)

    def test_fields(self):
        rows = network.parse_ip_neigh(self.SAMPLE)
        first = rows[0]
        self.assertEqual(first["ip"], "192.168.4.77")
        self.assertEqual(first["mac"], "a0:ad:9f:a1:e7:90")
        self.assertEqual(first["state"], "DELAY")
        self.assertEqual(first["family"], "v4")

    def test_ipv6_family(self):
        rows = network.parse_ip_neigh(self.SAMPLE)
        v6 = [r for r in rows if r["family"] == "v6"]
        self.assertEqual(len(v6), 1)
        self.assertEqual(v6[0]["mac"], "64:d9:c2:0a:45:d2")

    def test_empty(self):
        self.assertEqual(network.parse_ip_neigh(""), [])


class TestKindFrom(unittest.TestCase):
    def test_service_mapping(self):
        self.assertEqual(network.kind_from(["_googlecast._tcp.local."]), "Media / Cast")
        self.assertEqual(network.kind_from(["_ipp._tcp.local."]), "Printer")
        self.assertEqual(network.kind_from(["_airplay._tcp.local."]), "Apple / AirPlay")

    def test_ssdp_hint(self):
        self.assertEqual(network.kind_from([], "InternetGatewayDevice/1.0", ""), "Router / Gateway")

    def test_vendor_fallback(self):
        self.assertEqual(network.kind_from([], "", "Raspberry Pi Trading"), "Computer")
        self.assertEqual(network.kind_from([], "", "eero"), "Router / Gateway")

    def test_default(self):
        self.assertEqual(network.kind_from([], "", ""), "Device")

    def test_services_take_priority_over_vendor(self):
        self.assertEqual(
            network.kind_from(["_googlecast._tcp.local."], "", "Raspberry Pi Trading"),
            "Media / Cast",
        )

    def test_ssh_is_computer(self):
        self.assertEqual(network.kind_from(["_ssh._tcp.local."]), "Computer")

    def test_spotify_alone_is_speaker(self):
        # Weak signal, no vendor help -> treat as a speaker.
        self.assertEqual(network.kind_from(["_spotify-connect._tcp.local."], "", ""), "Speaker")

    def test_spotify_with_pc_vendor_is_computer(self):
        # A PC advertising Spotify Connect should not be mislabelled a speaker.
        self.assertEqual(
            network.kind_from(["_spotify-connect._tcp.local."], "", "ASUSTek COMPUTER"),
            "Computer",
        )


class TestFriendlyAndHost(unittest.TestCase):
    def test_friendly_prefers_fn(self):
        props = {b"md": b"Chromecast", b"fn": b"Living Room TV"}
        self.assertEqual(network._friendly_from_props(props), "Living Room TV")

    def test_friendly_ignores_non_fn_keys(self):
        # md / n / nm are codec flags or model codes, not friendly names.
        self.assertEqual(network._friendly_from_props({b"md": b"Chromecast"}), "")
        self.assertEqual(network._friendly_from_props({b"n": b"0,1,2"}), "")

    def test_friendly_empty(self):
        self.assertEqual(network._friendly_from_props(None), "")
        self.assertEqual(network._friendly_from_props({}), "")

    def test_display_host_strips_local(self):
        self.assertEqual(network._display_host("Movie-Room.local."), "Movie-Room")
        self.assertEqual(network._display_host("nas.LOCAL"), "nas")
        self.assertEqual(network._display_host(""), "")


class TestRegistryCaps(unittest.TestCase):
    """Flood guards: bounded memory + disk writes only for labeled devices."""

    def _monitor(self):
        # A bare collector with no persisted state and no real pings/disk I/O.
        with mock.patch.object(network.netstore, "load", return_value={}):
            return network.Monitor()

    def test_discovery_does_not_persist(self):
        mon = self._monitor()
        with mock.patch.object(network.netstore, "save") as save:
            mon._touch(_mac(1), ip="10.0.0.1")
            mon._touch(_mac(1), ip="10.0.0.1")  # second sighting, same MAC
        self.assertIn(_mac(1), mon.devices)
        self.assertNotIn(_mac(1), mon._persist)   # unlabeled -> never on disk
        save.assert_not_called()

    def test_label_persists_then_clears(self):
        mon = self._monitor()
        mon._touch(_mac(2), ip="10.0.0.2")
        with mock.patch.object(network.netstore, "save") as save:
            self.assertTrue(mon.set_label(_mac(2), "Kitchen speaker"))
            self.assertEqual(mon._persist[_mac(2)]["label"], "Kitchen speaker")
            self.assertTrue(mon.set_label(_mac(2), ""))     # clear it
            self.assertNotIn(_mac(2), mon._persist)         # pruned from disk
        self.assertEqual(save.call_count, 2)

    def test_load_prunes_unlabeled_persist(self):
        stored = {
            _mac(1): {"first_seen": "2020-01-01T00:00:00", "label": "Office PC"},
            _mac(2): {"first_seen": "2020-01-02T00:00:00", "label": ""},   # unlabeled
            _mac(3): {"first_seen": "2020-01-03T00:00:00"},                # legacy row
        }
        with mock.patch.object(network.netstore, "load", return_value=stored):
            mon = network.Monitor()
        self.assertEqual(list(mon._persist), [_mac(1)])   # only the labeled one

    def test_device_cap_bounds_registry(self):
        mon = self._monitor()
        for i in range(network.MAX_DEVICES + 50):
            mon._touch(_mac(i), ip=f"10.1.{i // 256}.{i % 256}")
        self.assertEqual(len(mon.devices), network.MAX_DEVICES)
        self.assertTrue(mon._cap_warned)

    def test_pending_cap_bounds_buffer(self):
        mon = self._monitor()
        mon._ping = lambda ip: None   # never actually ping in a test
        for i in range(network.MAX_PENDING + 50):
            mon._meta_for_ip(f"10.2.{i // 256}.{i % 256}", service="_x._tcp.local.")
        self.assertLessEqual(len(mon.pending_meta), network.MAX_PENDING)


if __name__ == "__main__":
    unittest.main()
