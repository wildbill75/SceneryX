"""Live test of the local REST server hardening (loopback bind, Host/Origin guard, token, body cap, backup)."""
import http.client
import json
import os
import socket
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="scx_test_appdata_")
os.environ["APPDATA"] = _TMP
os.environ["HOME"] = _TMP
os.environ["USERPROFILE"] = _TMP

import flight_remote_server as frs  # noqa: E402
import local_api_security as las  # noqa: E402

PORT = 18391


def req(method, path, headers=None, body=None, host="127.0.0.1"):
    conn = http.client.HTTPConnection(host, PORT, timeout=20)
    h = {"Host": f"127.0.0.1:{PORT}"}
    h.update(headers or {})
    conn.request(method, path, body=body, headers=h)
    r = conn.getresponse()
    data = r.read()
    conn.close()
    return r.status, dict(r.getheaders()), data


class RemoteServerHardeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert frs.start_remote_server(port=PORT)

    @classmethod
    def tearDownClass(cls):
        frs.stop_remote_server()

    def test_listens_on_loopback_only(self):
        self.assertEqual(frs._server_instance.server_address[0], "127.0.0.1")
        v6 = frs._server_instance_v6
        if v6 is not None:
            self.assertEqual(v6.server_address[0], "::1")

    def test_not_reachable_on_lan_address(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("192.0.2.1", 9))
            lan_ip = s.getsockname()[0]
        finally:
            s.close()
        if lan_ip.startswith("127."):
            self.skipTest("no non-loopback interface")
        with self.assertRaises(OSError):
            socket.create_connection((lan_ip, PORT), timeout=3).close()

    def test_status_and_basic_read(self):
        status, headers, body = req("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["app"], "SceneryX")

    def test_dns_rebinding_host_refused(self):
        status, _, body = req("GET", "/api/telemetry", headers={"Host": "evil.example:8383"})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body)["reason"], "bad_host")

    def test_foreign_site_cannot_reset_or_delete(self):
        evil = {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
        for method, path in (("POST", "/api/pilot_hub/reset_logbook"), ("DELETE", "/api/logbook/1"),
                             ("POST", "/api/dispatch/persistence/clear"), ("DELETE", "/api/dispatch/persistence")):
            status, _, _ = req(method, path, headers=evil)
            self.assertEqual(status, 403, (method, path))
        # even without any browser headers the destructive routes need the token
        self.assertEqual(req("POST", "/api/pilot_hub/reset_logbook")[0], 403)
        self.assertFalse(os.path.exists(os.path.join(_TMP, "SceneryX", "logbook.db.bak_reset")))

    def test_cors_is_not_wildcard_for_foreign_origin(self):
        status, headers, _ = req("OPTIONS", "/api/logbook/1", headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 200)
        low = {k.lower(): v for k, v in headers.items()}
        self.assertIn(las.TOKEN_HEADER.lower(), low["access-control-allow-headers"].lower())
        self.assertEqual(low["access-control-allow-origin"], "https://evil.example")  # reflected; the real request is still refused
        self.assertEqual(req("GET", "/api/logbook", headers={"Origin": "https://evil.example"})[0], 403)

    def test_token_allows_reset_and_creates_backup(self):
        tok = {las.TOKEN_HEADER: las.get_local_api_token(), "Origin": "null"}
        status, _, body = req("POST", "/api/pilot_hub/reset_logbook", headers=tok)
        self.assertEqual(status, 200, body)
        self.assertTrue(json.loads(body)["ok"])
        files = os.listdir(os.path.join(_TMP, "SceneryX"))
        self.assertTrue(any(f.startswith("logbook.db.bak_reset_") for f in files), files)

    def test_oversized_body_is_ignored(self):
        big = str(frs.MAX_REQUEST_BODY_BYTES + 1)
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
        conn.putrequest("POST", "/api/panel/ui_prefs")
        conn.putheader("Content-Length", big)
        conn.endheaders()
        r = conn.getresponse()
        r.read()
        conn.close()
        self.assertEqual(r.status, 200)  # handler falls back to {} instead of reading 16 MB+

    def test_json_body_reaches_the_handler(self):
        # The in-game panel sends its actions (PAUSE in flight, panel sections...) as a JSON body.
        status, _, body = req("POST", "/api/panel/ui_prefs", headers={"Content-Type": "application/json"},
                              body=json.dumps({"panel_sections": {"perf": False}}))
        self.assertEqual(status, 200, body)
        self.assertIs(json.loads(body)["panel_sections"]["perf"], False)
        status, _, body = req("POST", "/api/panel/ui_prefs", headers={"Content-Type": "application/json"},
                              body=json.dumps({"panel_sections": {"perf": True}}))
        self.assertIs(json.loads(body)["panel_sections"]["perf"], True)

    def test_panel_path_prefix_confusion(self):
        status, _, _ = req("GET", "/panel/../in_game_panel_evil/x")
        self.assertIn(status, (403, 404))


if __name__ == "__main__":
    unittest.main()
