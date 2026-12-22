"""Unit tests for eero_api's pure parsing helpers (no network calls)."""

import unittest

import eero_api


class TestParseDevice(unittest.TestCase):
    def test_full_device(self):
        d = eero_api.parse_device({
            "mac": "A0:AD:9F:A1:E7:90",
            "ip": "192.168.4.77",
            "nickname": "Geoff's PC",
            "hostname": "Th3Geoffrey",
            "manufacturer": "ASUSTek",
            "wireless": False,
            "connected": True,
            "source": {"location": "Office"},
            "usage": {"down_mbps": 18.4, "up_mbps": 0.61},
        })
        self.assertEqual(d["mac"], "A0:AD:9F:A1:E7:90")
        self.assertEqual(d["ip"], "192.168.4.77")
        self.assertEqual(d["name"], "Geoff's PC")
        self.assertEqual(d["conn"], "wired")
        self.assertEqual(d["node"], "Office")
        self.assertTrue(d["connected"])
        self.assertEqual(d["down_mbps"], 18.4)
        self.assertEqual(d["up_mbps"], 0.61)

    def test_nickname_none_string_falls_back_to_hostname(self):
        d = eero_api.parse_device({"hostname": "chromecast-123", "nickname": "None"})
        self.assertEqual(d["name"], "chromecast-123")

    def test_missing_nickname_uses_hostname(self):
        d = eero_api.parse_device({"hostname": "nas"})
        self.assertEqual(d["name"], "nas")

    def test_wireless_true_is_wifi(self):
        self.assertEqual(eero_api.parse_device({"wireless": True})["conn"], "wifi")

    def test_connection_type_fallback(self):
        self.assertEqual(eero_api.parse_device({"connection_type": "wired"})["conn"], "wired")
        self.assertEqual(eero_api.parse_device({"connection_type": "wireless"})["conn"], "wifi")

    def test_unknown_connection_is_blank(self):
        self.assertEqual(eero_api.parse_device({})["conn"], "")

    def test_ips_list_of_dicts(self):
        d = eero_api.parse_device({"ips": [{"ip": "10.0.0.5"}, {"ip": "10.0.0.6"}]})
        self.assertEqual(d["ip"], "10.0.0.5")

    def test_ips_list_of_strings(self):
        self.assertEqual(eero_api.parse_device({"ips": ["10.0.0.9"]})["ip"], "10.0.0.9")

    def test_usage_alt_keys(self):
        d = eero_api.parse_device({"usage": {"down": 3, "up": 1}})
        self.assertEqual(d["down_mbps"], 3.0)
        self.assertEqual(d["up_mbps"], 1.0)

    def test_usage_missing_is_zero(self):
        d = eero_api.parse_device({})
        self.assertEqual(d["down_mbps"], 0.0)
        self.assertEqual(d["up_mbps"], 0.0)

    def test_usage_garbage_is_zero(self):
        d = eero_api.parse_device({"usage": {"down_mbps": "n/a"}})
        self.assertEqual(d["down_mbps"], 0.0)


class TestNetworkIds(unittest.TestCase):
    def test_network_id_from_url(self):
        self.assertEqual(eero_api.network_id("/2.2/networks/123456"), "123456")
        self.assertEqual(eero_api.network_id("https://api-user.e2ro.com/2.2/networks/42/x"), "42")
        self.assertIsNone(eero_api.network_id("/2.2/account"))
        self.assertIsNone(eero_api.network_id(""))

    def test_network_urls(self):
        acct = {"networks": {"data": [
            {"url": "/2.2/networks/1"}, {"url": "/2.2/networks/2"}, {"nourl": True},
        ]}}
        self.assertEqual(eero_api.network_urls(acct), ["/2.2/networks/1", "/2.2/networks/2"])

    def test_network_urls_empty(self):
        self.assertEqual(eero_api.network_urls({}), [])
        self.assertEqual(eero_api.network_urls({"networks": {}}), [])


if __name__ == "__main__":
    unittest.main()
