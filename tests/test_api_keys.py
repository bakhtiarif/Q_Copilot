# SPDX-License-Identifier: GPL-2.0-or-later
"""API keys are kept encrypted in QGIS Authentication, never as plain text in the QGIS settings."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from ._support import load, start_qgis

key_store = load("core.key_store")
settings_mod = load("core.settings")
profiles = load("core.profiles")

KEY = "key-used-only-in-tests-42"


class FakeAuthManager:
    def __init__(self, disabled=False, readable=True):
        self.disabled, self.readable = disabled, readable
        self.values, self.encrypted, self.reads = {}, {}, 0

    def isDisabled(self):
        return self.disabled

    def storeAuthSetting(self, key, value, encrypt=False):
        if self.disabled:
            return False
        self.values[key], self.encrypted[key] = value, encrypt
        return True

    def authSetting(self, key, defaultValue=None, decrypt=False):
        self.reads += 1
        return self.values.get(key, defaultValue) if self.readable else defaultValue

    def removeAuthSetting(self, key):
        self.values.pop(key, None)
        return True

    def existsAuthSetting(self, key):
        return key in self.values


@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class KeyTests(unittest.TestCase):
    def setUp(self):
        self.auth = FakeAuthManager()
        patcher = mock.patch.object(key_store, "auth_manager", lambda: self.auth)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.settings = settings_mod.SettingsStore()
        self.addCleanup(self.settings.set, "provider_profiles_json", "")

    def profile(self, **kw):
        return profiles.ProviderProfile(id="prof-test", name="Test", provider_kind="openai",
                                        base_url="https://api.example.com/v1", model="m", **kw)

    def raw_json(self):
        return str(self.settings.get("provider_profiles_json", ""))

    def test_a_saved_key_is_encrypted_in_qgis_authentication_and_not_in_the_settings(self):
        self.assertEqual(self.settings.save_provider_profiles([self.profile(api_key=KEY)]), [])
        self.assertNotIn(KEY, self.raw_json())
        self.assertEqual(self.auth.values["q_copilot/prof-test/api_key"], KEY)
        self.assertTrue(self.auth.encrypted["q_copilot/prof-test/api_key"])
        prof = self.settings.provider_profiles[0]
        self.assertEqual(prof.api_key, "")
        self.assertTrue(prof.key_stored)
        self.assertTrue(prof.is_ready)

    def test_the_key_is_read_only_when_it_is_needed(self):
        self.settings.save_provider_profiles([self.profile(api_key=KEY)])
        self.settings.active_profile_id = "prof-test"
        self.settings.provider_profiles
        self.settings.active_profile()
        self.assertEqual(self.auth.reads, 0)  # no master password question when QGIS starts
        self.assertEqual(self.settings.ready_profile().api_key, KEY)
        self.assertEqual(self.auth.reads, 1)

    def test_an_old_plain_text_key_moves_to_the_encrypted_store_on_first_use(self):
        self.settings.set("provider_profiles_json", json.dumps([self.profile(api_key=KEY).to_dict()]))
        self.settings.active_profile_id = "prof-test"
        self.assertEqual(self.settings.ready_profile().api_key, KEY)
        self.assertNotIn(KEY, self.raw_json())
        self.assertEqual(self.auth.values["q_copilot/prof-test/api_key"], KEY)

    def test_without_qgis_authentication_the_key_still_works_and_the_user_is_told(self):
        self.auth.disabled = True
        self.assertEqual(self.settings.save_provider_profiles([self.profile(api_key=KEY)]), ["Test"])
        self.settings.active_profile_id = "prof-test"
        self.assertEqual(self.settings.ready_profile().api_key, KEY)

    def test_deleting_a_profile_forgets_its_key(self):
        other = profiles.ProviderProfile(id="prof-other", name="Other", provider_kind="local",
                                         base_url="http://localhost:11434/v1", model="m")
        self.settings.save_provider_profiles([self.profile(api_key=KEY), other])
        self.assertTrue(self.settings.delete_profile("prof-test"))
        self.assertNotIn("q_copilot/prof-test/api_key", self.auth.values)

    def test_a_key_that_cannot_be_read_stops_the_request_with_a_clear_message(self):
        self.settings.save_provider_profiles([self.profile(api_key=KEY)])
        self.settings.active_profile_id = "prof-test"
        self.auth.readable = False  # for example the master password was not entered
        session = load("core.session").QCopilotSession(settings=self.settings, registry=load("core.tool_registry").ToolRegistry(),
                                                       context_provider=lambda: {})
        errors = []
        session.error_occurred.connect(lambda _run, msg: errors.append(msg))
        session.send_message("hello", thread_id="t1")
        self.assertEqual(len(errors), 1)
        self.assertIn("QGIS Authentication", errors[0])
