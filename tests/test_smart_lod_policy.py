"""P2-7: Smart LOD can be switched off remotely, per simulator and MSFS version."""

import unittest

import smart_lod_policy as slp


class SmartLodPolicyTests(unittest.TestCase):
    def tearDown(self):
        slp.set_remote_policy({})

    def test_no_policy_keeps_previous_behaviour(self):
        self.assertEqual(slp.decide("2024", "1.5.12.0", {}), (True, ""))
        self.assertTrue(slp.decide("2024", None, {})[0])

    def test_global_switch(self):
        self.assertFalse(slp.decide("2020", "1.39.9.0", {"disabled": True})[0])

    def test_blocklist(self):
        pol = {"2024": {"blocked": ["1.6.3.0"]}}
        self.assertFalse(slp.decide("2024", "1.6.3.0", pol)[0])
        self.assertTrue(slp.decide("2024", "1.6.4.0", pol)[0])
        self.assertTrue(slp.decide("2020", "1.6.3.0", pol)[0])

    def test_whitelist(self):
        pol = {"2024": {"allowed": ["1.5.12.0"]}}
        self.assertTrue(slp.decide("2024", "1.5.12.0", pol)[0])
        ok, why = slp.decide("2024", "1.5.13.0", pol)
        self.assertFalse(ok)
        self.assertIn("1.5.13.0", why)
        self.assertFalse(slp.decide("2024", None, pol)[0])

    def test_manifest_block_is_stored(self):
        slp.set_remote_policy({"version": "PRO_2.0.4", "smart_lod": {"disabled": True}})
        self.assertFalse(slp.decide("2024", "1.0.0.0")[0])
        slp.set_remote_policy({"version": "PRO_2.0.4"})
        self.assertTrue(slp.decide("2024", "1.0.0.0")[0])


if __name__ == "__main__":
    unittest.main()
