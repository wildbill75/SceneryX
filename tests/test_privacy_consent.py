"""GDPR opt-in: nothing goes to the leaderboard or support without an explicit, current consent (P1-3)."""

import hashlib
import json
import os
import urllib.error
import tempfile
import unittest
from unittest import mock

import leaderboard_sync
import privacy_consent


class PrivacyConsentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"APPDATA": self.tmp.name, "SCENERYX_OFFLINE": ""})
        self.env.start()
        os.makedirs(os.path.join(self.tmp.name, "SceneryX"), exist_ok=True)
        self.profile = os.path.join(self.tmp.name, "SceneryX", "leaderboard_profile.json")
        self.cache = os.path.join(self.tmp.name, "SceneryX", "leaderboard_cache.json")
        self.db = os.path.join(self.tmp.name, "SceneryX", "logbook.db")

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def _settings(self, **kw):
        with open(os.path.join(self.tmp.name, "SceneryX", "settings.json"), "w", encoding="utf-8") as f:
            json.dump(kw, f)

    def test_defaults_are_off(self):
        self.assertFalse(privacy_consent.leaderboard_allowed())
        self.assertFalse(privacy_consent.crash_reports_allowed())
        self.assertFalse(privacy_consent.summary()["answered"])

    def test_old_true_values_without_consent_screen_do_not_count(self):
        # Versions up to 2.0.3 stored auto_send_crash_reports=True without ever asking.
        self._settings(auto_send_crash_reports=True, leaderboard_sharing=True)
        self.assertFalse(privacy_consent.crash_reports_allowed())
        self.assertFalse(privacy_consent.leaderboard_allowed())

    def test_explicit_opt_in_counts(self):
        self._settings(**privacy_consent.consent_settings_patch(True, False))
        self.assertTrue(privacy_consent.leaderboard_allowed())
        self.assertFalse(privacy_consent.crash_reports_allowed())

    def test_offline_switch_blocks_everything(self):
        self._settings(**privacy_consent.consent_settings_patch(True, True))
        with mock.patch.dict(os.environ, {"SCENERYX_OFFLINE": "1"}):
            self.assertFalse(privacy_consent.leaderboard_allowed())
            self.assertFalse(privacy_consent.crash_reports_allowed())

    def test_sync_sends_nothing_without_consent(self):
        with mock.patch.object(leaderboard_sync, "_supabase_http_json") as http:
            res = leaderboard_sync.sync_leaderboard_profile(db_path=self.db, profile_path=self.profile, cache_path=self.cache)
            self.assertFalse(leaderboard_sync.sync_leaderboard_profile_async(db_path=self.db, profile_path=self.profile))
        http.assert_not_called()
        self.assertEqual(res["status"], "disabled")

    def test_sync_sends_with_consent_and_only_the_token_hash(self):
        self._settings(**privacy_consent.consent_settings_patch(True, False))
        with mock.patch.object(leaderboard_sync, "_supabase_http_json", return_value=(201, [{}])) as http:
            res = leaderboard_sync.sync_leaderboard_profile(db_path=self.db, profile_path=self.profile, cache_path=self.cache)
        self.assertTrue(res["synced"])
        method, url = http.call_args_list[0].args[:2]
        sent = http.call_args_list[0].kwargs["payload"]
        self.assertEqual(method, "POST")
        with open(self.profile, encoding="utf-8") as f:
            token = json.load(f)["delete_token"]
        self.assertEqual(sent["delete_token_hash"], hashlib.sha256(token.encode()).hexdigest())
        self.assertNotIn(token, json.dumps(sent))
        self.assertNotIn("delete_token", leaderboard_sync.load_local_identity(profile_path=self.profile))

    def test_sync_still_works_before_the_database_is_migrated(self):
        self._settings(**privacy_consent.consent_settings_patch(True, False))
        err = urllib.error.HTTPError("u", 400, "column not found", {}, None)
        with mock.patch.object(leaderboard_sync, "_supabase_http_json", side_effect=[err, (201, [{}]), (200, [])]) as http:
            res = leaderboard_sync.sync_leaderboard_profile(db_path=self.db, profile_path=self.profile, cache_path=self.cache)
        self.assertTrue(res["synced"])
        self.assertNotIn("delete_token_hash", http.call_args_list[1].kwargs["payload"])

    def test_token_survives_callsign_and_sync_metadata_updates(self):
        leaderboard_sync.get_or_create_pilot_id(profile_path=self.profile)
        with open(self.profile, encoding="utf-8") as f:
            token = json.load(f)["delete_token"]
        leaderboard_sync.save_local_callsign("Bertrand_75", profile_path=self.profile, mirror_legacy=False)
        leaderboard_sync._update_sync_metadata("SYNCED", profile_path=self.profile)
        with open(self.profile, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["delete_token"], token)

    def test_delete_uses_secret_rpc_and_rotates_identity_only_on_success(self):
        old_id = leaderboard_sync.get_or_create_pilot_id(profile_path=self.profile)
        with open(self.profile, encoding="utf-8") as f:
            token = json.load(f)["delete_token"]
        with mock.patch.object(leaderboard_sync, "_supabase_http_json", return_value=(200, False)):
            res = leaderboard_sync.delete_leaderboard_profile(profile_path=self.profile, cache_path=self.cache)
        self.assertFalse(res["deleted"])
        self.assertEqual(leaderboard_sync.get_or_create_pilot_id(profile_path=self.profile), old_id)

        with mock.patch.object(leaderboard_sync, "_supabase_http_json", return_value=(200, True)) as http:
            res = leaderboard_sync.delete_leaderboard_profile(profile_path=self.profile, cache_path=self.cache)
        self.assertTrue(res["deleted"])
        method, url = http.call_args.args[:2]
        self.assertEqual(method, "POST")
        self.assertTrue(url.endswith("/rest/v1/rpc/delete_leaderboard_pilot"))
        self.assertEqual(http.call_args.kwargs["payload"], {"p_pilot_id": old_id, "p_token": token})
        self.assertNotEqual(leaderboard_sync.get_or_create_pilot_id(profile_path=self.profile), old_id)


if __name__ == "__main__":
    unittest.main()
