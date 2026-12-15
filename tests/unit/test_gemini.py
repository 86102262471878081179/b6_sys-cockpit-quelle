# -*- coding: utf-8 -*-
"""Tests fuer Punkt 25 Gemini-Anbindung (gemini_center.py).

Keine echten API-Aufrufe, kein echter Key - nur der Dummy "test-key".
Lauf: python3 -m unittest test_gemini -v   (oder pytest test_gemini.py)
"""
import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from gemini_center import (
    GEMINI_MODEL,
    build_gemini_request,
    call_gemini,
    extract_api_error,
    get_api_key,
    parse_gemini_response,
)


class RaisingSecrets:
    """Simuliert st.secrets ohne Secrets-Datei: Zugriff wirft."""

    def get(self, name):
        raise FileNotFoundError("No secrets found")


class TestGetApiKey(unittest.TestCase):
    def test_ohne_key_status(self):
        self.assertIsNone(get_api_key(secrets={}, environ={}))

    def test_secrets_wirft_faellt_auf_env_zurueck(self):
        self.assertIsNone(get_api_key(secrets=RaisingSecrets(), environ={}))
        self.assertEqual(
            get_api_key(secrets=RaisingSecrets(), environ={"GOOGLE_API_KEY": "test-key"}),
            "test-key",
        )

    def test_secrets_hat_vorrang(self):
        self.assertEqual(
            get_api_key(secrets={"GOOGLE_API_KEY": "test-key"}, environ={"GOOGLE_API_KEY": "env-key"}),
            "test-key",
        )

    def test_leerer_wert_zaehlt_als_fehlend(self):
        self.assertIsNone(get_api_key(secrets={"GOOGLE_API_KEY": "  "}, environ={}))


class TestBuildRequest(unittest.TestCase):
    def test_url_und_header(self):
        url, headers, payload = build_gemini_request("Hallo?", "test-key")
        self.assertEqual(
            url,
            f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
        )
        self.assertEqual(headers["x-goog-api-key"], "test-key")
        self.assertNotIn("test-key", url)  # Key nie in der URL (Logs)
        self.assertEqual(payload, {"contents": [{"parts": [{"text": "Hallo?"}]}]})


class TestParseResponse(unittest.TestCase):
    def test_erfolg(self):
        payload = {"candidates": [{"finishReason": "STOP",
                                   "content": {"parts": [{"text": "Antwort "}, {"text": "ok"}]}}]}
        text, fehler = parse_gemini_response(payload)
        self.assertEqual(text, "Antwort ok")
        self.assertIsNone(fehler)

    def test_api_fehler(self):
        payload = {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                             "message": "API key not valid."}}
        text, fehler = parse_gemini_response(payload)
        self.assertIsNone(text)
        self.assertIn("INVALID_ARGUMENT", fehler)
        self.assertIn("API key not valid.", fehler)

    def test_blockiert_und_leer(self):
        text, fehler = parse_gemini_response({"promptFeedback": {"blockReason": "SAFETY"}})
        self.assertIsNone(text)
        self.assertIn("SAFETY", fehler)
        text, fehler = parse_gemini_response({"candidates": []})
        self.assertIsNone(text)
        self.assertIsNotNone(fehler)

    def test_extract_api_error_ohne_objekt(self):
        self.assertIn("Unbekannter", extract_api_error(None))


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = body.encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestCallGeminiOhneNetz(unittest.TestCase):
    def test_erfolg_mit_fake_opener(self):
        body = json.dumps({"candidates": [{"content": {"parts": [{"text": "Hallo Thomas"}]}}]})
        seen = {}

        def fake_opener(req, timeout=None):
            seen["url"] = req.full_url
            seen["header"] = req.headers.get("X-goog-api-key")
            seen["timeout"] = timeout
            return FakeResponse(200, body)

        result = call_gemini("Hallo?", "test-key", opener=fake_opener)
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["text"], "Hallo Thomas")
        self.assertNotIn("test-key", seen["url"])
        self.assertEqual(seen["header"], "test-key")
        self.assertIsNotNone(seen["timeout"])
        self.assertNotIn("test-key", json.dumps(result))

    def test_http_fehler_ehrlich(self):
        body = json.dumps({"error": {"code": 403, "status": "PERMISSION_DENIED",
                                     "message": "Key blocked."}})

        def fake_opener(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", None,
                                         io.BytesIO(body.encode("utf-8")))

        result = call_gemini("Hallo?", "test-key", opener=fake_opener)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 403)
        self.assertIn("PERMISSION_DENIED", result["fehler"])
        self.assertNotIn("test-key", json.dumps(result))

    def test_netzwerkfehler_ehrlich(self):
        def fake_opener(req, timeout=None):
            raise urllib.error.URLError("kein Netz")

        result = call_gemini("Hallo?", "test-key", opener=fake_opener)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "FEHLER")
        self.assertIn("URLError", result["fehler"])


if __name__ == "__main__":
    unittest.main()
