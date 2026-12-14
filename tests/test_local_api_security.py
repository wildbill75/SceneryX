import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import local_api_security as las  # noqa: E402

TOKEN = las.get_local_api_token()


def ev(method, path, **headers):
    h = {"Host": "127.0.0.1:8383"}
    h.update(headers)
    return las.evaluate_request(method, path, h)


class LocalApiSecurityTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("SCENERYX_LOCAL_API_RELAXED", None)

    def test_host_header_must_be_loopback(self):
        self.assertFalse(ev("GET", "/api/telemetry", Host="evil.example:8383")[0])
        self.assertFalse(ev("GET", "/api/telemetry", Host="192.168.1.20:8383")[0])
        for host in ("127.0.0.1:8383", "localhost:8383", "[::1]:8383", "localhost"):
            self.assertTrue(ev("GET", "/api/telemetry", Host=host)[0], host)

    def test_destructive_routes_need_token(self):
        self.assertEqual(ev("POST", "/api/pilot_hub/reset_logbook"), (False, "token_required"))
        self.assertEqual(ev("DELETE", "/api/logbook/12"), (False, "token_required"))
        self.assertEqual(ev("GET", "/dispatch/discard"), (False, "token_required"))
        self.assertEqual(ev("POST", "/api/pilot_hub/reset_logbook", Origin="http://127.0.0.1:8383")[1], "token_required")
        self.assertTrue(ev("POST", "/api/pilot_hub/reset_logbook", **{las.TOKEN_HEADER: TOKEN})[0])
        self.assertTrue(ev("DELETE", "/api/logbook/12", **{las.TOKEN_HEADER: TOKEN})[0])
        self.assertFalse(ev("POST", "/api/pilot_hub/reset_logbook", **{las.TOKEN_HEADER: "wrong"})[0])

    def test_foreign_web_pages_cannot_mutate_or_read(self):
        self.assertEqual(ev("POST", "/api/smart_lod/toggle", Origin="https://evil.example")[1], "foreign_origin")
        self.assertEqual(ev("POST", "/api/smart_lod/toggle", Origin="null")[1], "foreign_origin")
        self.assertEqual(ev("GET", "/api/dispatch/pause", **{"Sec-Fetch-Site": "cross-site"})[1], "cross_site")
        self.assertEqual(ev("GET", "/api/telemetry", Origin="https://evil.example")[1], "foreign_origin")
        self.assertEqual(ev("GET", "/api/logbook", **{"Sec-Fetch-Site": "cross-site"})[1], "cross_site")

    def test_panel_and_python_clients_still_work(self):
        # No Origin / Sec-Fetch headers (Python clients, Coherent GT): allowed
        self.assertTrue(ev("GET", "/api/telemetry")[0])
        self.assertTrue(ev("POST", "/api/smart_lod/set_lod")[0])
        self.assertTrue(ev("GET", "/api/dispatch/pause?mode=timer_only")[0])
        # Panel served by the server itself, MSFS Coherent origin
        self.assertTrue(ev("POST", "/api/smart_lod/toggle", Origin="http://127.0.0.1:8383")[0])
        self.assertTrue(ev("GET", "/api/telemetry", Origin="coui://html_ui")[0])
        self.assertTrue(ev("POST", "/api/smart_lod/toggle", Origin="coui://html_ui")[0])

    def test_static_assets_open_to_img_tags(self):
        self.assertTrue(ev("GET", "/assets/badges/x.png", **{"Sec-Fetch-Site": "cross-site"})[0])
        self.assertTrue(ev("GET", "/api/airline_logo/AFR.png", **{"Sec-Fetch-Site": "cross-site"})[0])
        self.assertFalse(ev("POST", "/panel/ui_prefs", Origin="https://evil.example")[0])

    def test_preflight_only_checks_host(self):
        self.assertTrue(ev("OPTIONS", "/api/logbook/1", Origin="https://evil.example")[0])
        self.assertFalse(ev("OPTIONS", "/api/logbook/1", Host="evil.example")[0])

    def test_token_authorises_desktop_window(self):
        self.assertTrue(ev("POST", "/api/dispatch/persistence", Origin="null", **{las.TOKEN_HEADER: TOKEN})[0])
        self.assertTrue(ev("GET", "/api/logbook", Origin="null", **{las.TOKEN_HEADER: TOKEN})[0])

    def test_relaxed_mode_keeps_host_rule(self):
        os.environ["SCENERYX_LOCAL_API_RELAXED"] = "1"
        try:
            self.assertTrue(ev("POST", "/api/pilot_hub/reset_logbook", Origin="https://evil.example")[0])
            self.assertFalse(ev("POST", "/api/pilot_hub/reset_logbook", Host="evil.example")[0])
        finally:
            os.environ.pop("SCENERYX_LOCAL_API_RELAXED", None)


if __name__ == "__main__":
    unittest.main()
