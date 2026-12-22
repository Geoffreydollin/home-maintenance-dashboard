"""Unit tests for network.py pure helpers (no threads / no sockets)."""

import unittest

import network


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


if __name__ == "__main__":
    unittest.main()
