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
        })
        self.assertEqual(d["mac"], "A0:AD:9F:A1:E7:90")
        self.assertEqual(d["ip"], "192.168.4.77")
        self.assertEqual(d["name"], "Geoff's PC")
        self.assertEqual(d["conn"], "wired")
        self.assertEqual(d["node"], "Office")
        self.assertTrue(d["connected"])
        # usage is merged in separately, so parse_device alone carries no bytes
        self.assertNotIn("dl_bytes", d)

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

class TestParseUsage(unittest.TestCase):
    def test_download_upload_bytes(self):
        u = eero_api.parse_usage({"mac": "A0:AD:9F:A1:E7:90",
                                  "download": 25700000000, "upload": 900000000})
        self.assertEqual(u["mac"], "a0:ad:9f:a1:e7:90")   # lower-cased for matching
        self.assertEqual(u["dl_bytes"], 25700000000)
        self.assertEqual(u["ul_bytes"], 900000000)

    def test_missing_is_zero(self):
        u = eero_api.parse_usage({"mac": "aa:bb:cc:dd:ee:ff"})
        self.assertEqual((u["dl_bytes"], u["ul_bytes"]), (0, 0))

    def test_garbage_is_zero(self):
        u = eero_api.parse_usage({"mac": "x", "download": "n/a", "upload": None})
        self.assertEqual((u["dl_bytes"], u["ul_bytes"]), (0, 0))

    def test_negative_clamped_to_zero(self):
        self.assertEqual(eero_api.parse_usage({"download": -5})["dl_bytes"], 0)


class TestMergeUsage(unittest.TestCase):
    def test_merges_by_mac_case_insensitive(self):
        devices = [{"mac": "AA:BB:CC:00:11:22", "connected": True, "nickname": "TV"}]
        usage = [{"mac": "aa:bb:cc:00:11:22", "download": 7000000000, "upload": 30000000}]
        merged = eero_api.merge_usage(devices, usage)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["name"], "TV")
        self.assertEqual(merged[0]["dl_bytes"], 7000000000)
        self.assertEqual(merged[0]["ul_bytes"], 30000000)

    def test_device_without_usage_is_zero(self):
        merged = eero_api.merge_usage([{"mac": "de:ad:be:ef:00:01"}], [])
        self.assertEqual((merged[0]["dl_bytes"], merged[0]["ul_bytes"]), (0, 0))


class TestWindowIso(unittest.TestCase):
    def test_start_before_end_and_utc(self):
        start, end = eero_api._window_iso(24)
        self.assertLess(start, end)
        self.assertTrue(start.endswith("Z") and end.endswith("Z"))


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
