# -*- coding: utf-8 -*-
"""Tests fuer das CENTER PIN-Schloss.

Nur synthetische Test-PIN in der Testumgebung - niemals eine echte
PIN in Tests, Code oder Logs.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from pin_gate import (  # noqa: E402
    get_center_pin, is_unlocked, lock, pin_status, try_unlock,
    wait_seconds,
)

TEST_PIN = "test-pin-synthetisch"
SECRETS = {"CENTER_PIN": TEST_PIN}


class TestPinGate(unittest.TestCase):
    def test_pin_aus_secrets(self):
        self.assertEqual(get_center_pin(secrets=SECRETS, environ={}),
                         TEST_PIN)

    def test_pin_aus_environ_fallback(self):
        self.assertEqual(
            get_center_pin(secrets={}, environ={"CENTER_PIN": TEST_PIN}),
            TEST_PIN)

    def test_pin_fehlt(self):
        self.assertIsNone(get_center_pin(secrets={}, environ={}))
        self.assertIsNone(get_center_pin(
            secrets={"CENTER_PIN": "  "}, environ={}))

    def test_status_ohne_session_und_ohne_pin(self):
        # Keine Session, kein Secret: App bleibt zu, Status 'fehlt'.
        self.assertEqual(pin_status({}, secrets={}, environ={}), "fehlt")
        self.assertFalse(is_unlocked({}))

    def test_status_schloss_wenn_pin_gesetzt(self):
        self.assertEqual(pin_status({}, secrets=SECRETS, environ={}),
                         "schloss")

    def test_korrekte_pin_entsperrt(self):
        session = {}
        ok, _msg = try_unlock(session, TEST_PIN, secrets=SECRETS,
                              environ={})
        self.assertTrue(ok)
        self.assertTrue(is_unlocked(session))
        self.assertEqual(pin_status(session, secrets={}, environ={}),
                         "offen")

    def test_falsche_pin_bleibt_zu_und_zaehlt(self):
        session = {}
        ok, msg = try_unlock(session, "falsch", secrets=SECRETS,
                             environ={}, now=1000.0)
        self.assertFalse(ok)
        self.assertFalse(is_unlocked(session))
        self.assertIn("Versuch 1", msg)
        self.assertNotIn(TEST_PIN, msg)

    def test_leere_pin_bleibt_zu(self):
        session = {}
        ok, _msg = try_unlock(session, "", secrets=SECRETS, environ={},
                              now=1000.0)
        self.assertFalse(ok)
        self.assertFalse(is_unlocked(session))

    def test_ohne_secret_kein_entsperren(self):
        session = {}
        ok, msg = try_unlock(session, TEST_PIN, secrets={}, environ={})
        self.assertFalse(ok)
        self.assertIn("CENTER_PIN", msg)
        self.assertFalse(is_unlocked(session))

    def test_wartezeit_nach_fehlversuchen(self):
        session = {}
        for i in range(3):
            try_unlock(session, "falsch", secrets=SECRETS, environ={},
                       now=1000.0 + i)
        # Direkt danach: Bremse aktiv, auch korrekte PIN wartet kurz.
        self.assertGreater(wait_seconds(session, now=1002.0), 0)
        ok, msg = try_unlock(session, TEST_PIN, secrets=SECRETS,
                             environ={}, now=1002.0)
        self.assertFalse(ok)
        self.assertIn("warten", msg)
        # Nach der Wartezeit geht es wieder - kein hartes Aussperren.
        ok, _msg = try_unlock(session, TEST_PIN, secrets=SECRETS,
                              environ={}, now=1200.0)
        self.assertTrue(ok)
        self.assertTrue(is_unlocked(session))

    def test_sperren_setzt_session_zurueck(self):
        session = {}
        try_unlock(session, TEST_PIN, secrets=SECRETS, environ={})
        self.assertTrue(is_unlocked(session))
        lock(session)
        self.assertFalse(is_unlocked(session))
        self.assertEqual(pin_status(session, secrets=SECRETS, environ={}),
                         "schloss")


if __name__ == "__main__":
    unittest.main()
