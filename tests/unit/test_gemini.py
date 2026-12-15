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
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from gemini_center import (
    GEMINI_MODEL,
    build_gemini_request,
    call_gemini,
    check_datenschutz_gate,
    current_berlin_stamp,
    gate_namen_aus_secrets,
    extract_api_error,
    extract_grounding,
    get_api_key,
    parse_gemini_response,
)

FIXED_NOW = datetime(2026, 12, 15, 15, 17, 0, tzinfo=timezone.utc)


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
            get_api_key(secrets=RaisingSecrets(),
                        environ={"GOOGLE_API_KEY": "test-key"}),
            "test-key",
        )

    def test_secrets_hat_vorrang(self):
        self.assertEqual(
            get_api_key(secrets={"GOOGLE_API_KEY": "test-key"},
                        environ={"GOOGLE_API_KEY": "env-key"}),
            "test-key",
        )

    def test_leerer_wert_zaehlt_als_fehlend(self):
        self.assertIsNone(get_api_key(secrets={"GOOGLE_API_KEY": "  "},
                                      environ={}))


class TestBerlinZeitUndGroundingRequest(unittest.TestCase):
    def test_berlin_stamp_aus_utc(self):
        stamp = current_berlin_stamp(now=FIXED_NOW)
        self.assertIn("Dienstag, 15.12.2026 16:17:00", stamp)
        self.assertIn("Europe/Berlin", stamp)
        self.assertIn("UTC+01:00", stamp)

    def test_url_header_zeit_und_google_search_tool(self):
        url, headers, payload = build_gemini_request(
            "Hallo?", "test-key", now=FIXED_NOW)
        self.assertEqual(
            url,
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{GEMINI_MODEL}:generateContent",
        )
        self.assertEqual(headers["x-goog-api-key"], "test-key")
        self.assertNotIn("test-key", url)  # Key nie in der URL (Logs)
        text = payload["contents"][0]["parts"][0]["text"]
        self.assertIn("15.12.2026 16:17:00", text)
        self.assertIn("Europe/Berlin", text)
        self.assertIn("Hallo?", text)
        self.assertEqual(payload["tools"], [{"google_search": {}}])
        self.assertNotIn("test-key", json.dumps(payload))

    def test_ohne_grounding_kein_tool_aber_zeit(self):
        _url, _headers, payload = build_gemini_request(
            "Hallo?", "test-key", use_google_search=False, now=FIXED_NOW)
        self.assertNotIn("tools", payload)
        self.assertIn("Europe/Berlin",
                      payload["contents"][0]["parts"][0]["text"])


class TestParseResponse(unittest.TestCase):
    def test_erfolg(self):
        payload = {"candidates": [{"finishReason": "STOP",
                   "content": {"parts": [{"text": "Antwort "},
                                          {"text": "ok"}]}}]}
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
        text, fehler = parse_gemini_response(
            {"promptFeedback": {"blockReason": "SAFETY"}})
        self.assertIsNone(text)
        self.assertIn("SAFETY", fehler)
        text, fehler = parse_gemini_response({"candidates": []})
        self.assertIsNone(text)
        self.assertIsNotNone(fehler)

    def test_extract_api_error_ohne_objekt(self):
        self.assertIn("Unbekannter", extract_api_error(None))

    def test_extract_grounding_quellen(self):
        payload = {"candidates": [{
            "content": {"parts": [{"text": "Aktuell."}]},
            "groundingMetadata": {
                "webSearchQueries": ["aktuell heute"],
                "groundingChunks": [{"web": {
                    "uri": "https://example.org/quelle",
                    "title": "Beispielquelle",
                }}],
            },
        }]}
        grounding = extract_grounding(payload)
        self.assertTrue(grounding["grounded"])
        self.assertEqual(grounding["queries"], ["aktuell heute"])
        self.assertEqual(grounding["sources"], [{
            "title": "Beispielquelle",
            "uri": "https://example.org/quelle",
        }])

    def test_extract_grounding_ohne_metadaten_ehrlich_false(self):
        grounding = extract_grounding(
            {"candidates": [{"content": {"parts": [{"text": "x"}]}}]})
        self.assertFalse(grounding["grounded"])
        self.assertEqual(grounding["sources"], [])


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
    def test_erfolg_mit_fake_opener_und_zeit(self):
        body = json.dumps({"candidates": [
            {"content": {"parts": [{"text": "Hallo Thomas"}]}}]})
        seen = {}

        def fake_opener(req, timeout=None):
            seen["url"] = req.full_url
            seen["header"] = req.headers.get("X-goog-api-key")
            seen["timeout"] = timeout
            seen["payload"] = json.loads(req.data.decode("utf-8"))
            return FakeResponse(200, body)

        result = call_gemini("Hallo?", "test-key", opener=fake_opener,
                             now=FIXED_NOW)
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["text"], "Hallo Thomas")
        self.assertNotIn("test-key", seen["url"])
        self.assertEqual(seen["header"], "test-key")
        self.assertIsNotNone(seen["timeout"])
        self.assertEqual(seen["payload"]["tools"],
                         [{"google_search": {}}])
        self.assertIn("15.12.2026 16:17:00", result["berlin_time"])
        # Keine Grounding-Metadaten -> ehrlich nicht web-geprueft.
        self.assertFalse(result["grounding"])
        self.assertIn("keine Grounding-Metadaten",
                      result["grounding_note"])
        self.assertNotIn("test-key", json.dumps(result))

    def test_erfolg_mit_grounding_quellen(self):
        body = json.dumps({"candidates": [{
            "content": {"parts": [{"text": "Aktuell."}]},
            "groundingMetadata": {
                "webSearchQueries": ["heute aktuell"],
                "groundingChunks": [{"web": {
                    "uri": "https://example.org/a",
                    "title": "Quelle A",
                }}],
            },
        }]})

        def fake_opener(req, timeout=None):
            return FakeResponse(200, body)

        result = call_gemini("Was ist aktuell?", "test-key",
                             opener=fake_opener, now=FIXED_NOW)
        self.assertTrue(result["ok"])
        self.assertTrue(result["grounding"])
        self.assertFalse(result["grounding_fallback"])
        self.assertEqual(result["grounding_sources"][0]["title"],
                         "Quelle A")
        self.assertNotIn("test-key", json.dumps(result))

    def test_grounding_abgelehnt_ehrlicher_fallback(self):
        calls = []
        error_body = json.dumps({"error": {
            "code": 429, "status": "RESOURCE_EXHAUSTED",
            "message": "You exceeded your current quota, please check your plan.",
        }})
        ok_body = json.dumps({"candidates": [
            {"content": {"parts": [{"text": "Ohne Suche."}]}}]})

        def fake_opener(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8"))
            calls.append(payload)
            if len(calls) == 1:
                raise urllib.error.HTTPError(
                    req.full_url, 429, "Too Many Requests", None,
                    io.BytesIO(error_body.encode("utf-8")))
            return FakeResponse(200, ok_body)

        result = call_gemini("Aktuell?", "test-key", opener=fake_opener,
                             now=FIXED_NOW)
        self.assertTrue(result["ok"])
        self.assertEqual(len(calls), 2)
        self.assertIn("tools", calls[0])
        self.assertNotIn("tools", calls[1])
        self.assertTrue(result["grounding_fallback"])
        self.assertFalse(result["grounding"])
        self.assertIn("Fallback ohne Google-Search-Grounding",
                      result["grounding_note"])
        self.assertIn("nicht web-geprueft", result["grounding_note"])
        self.assertNotIn("test-key", json.dumps(result))

    def test_http_fehler_ehrlich_kein_fallback_bei_403(self):
        body = json.dumps({"error": {"code": 403,
                                     "status": "PERMISSION_DENIED",
                                     "message": "Key blocked."}})
        calls = []

        def fake_opener(req, timeout=None):
            calls.append(req)
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden",
                                         None,
                                         io.BytesIO(body.encode("utf-8")))

        result = call_gemini("Hallo?", "test-key", opener=fake_opener,
                             now=FIXED_NOW)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 403)
        self.assertEqual(len(calls), 1)
        self.assertIn("PERMISSION_DENIED", result["fehler"])
        self.assertNotIn("test-key", json.dumps(result))

    def test_netzwerkfehler_ehrlich(self):
        def fake_opener(req, timeout=None):
            raise urllib.error.URLError("kein Netz")

        result = call_gemini("Hallo?", "test-key", opener=fake_opener,
                             now=FIXED_NOW)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "FEHLER")
        self.assertIn("URLError", result["fehler"])


class TestDatenschutzGate(unittest.TestCase):
    """Nur synthetische Platzhalter, keine echten Daten."""

    def test_normale_frage_geht_durch(self):
        self.assertEqual(check_datenschutz_gate("Erklaere Photosynthese kurz."), [])
        self.assertEqual(check_datenschutz_gate("Was ist ein Verwaltungsakt?"), [])

    def test_aktenzeichen_blockiert(self):
        self.assertIn("Aktenzeichen", check_datenschutz_gate("Stand zu 12 BvR 345/26?"))
        self.assertIn("Aktenzeichen", check_datenschutz_gate("Az. 7 Js 89/25 pruefen"))

    def test_icd_und_gesundheit_blockiert(self):
        self.assertIn("ICD-10-Code", check_datenschutz_gate("Code E11.9 erklaeren"))
        self.assertIn("Gesundheitsdaten", check_datenschutz_gate("Meine Diagnose und Therapie"))

    def test_name_aus_secrets_blockiert(self):
        self.assertIn("Personenname",
                      check_datenschutz_gate("Brief an Musterfrau", extra_namen=["Musterfrau"]))
        self.assertEqual(gate_namen_aus_secrets(secrets={"DATENSCHUTZ_NAMEN": "A, B"}), ["A", "B"])

    def test_behoerden_kuerzel_blockiert(self):
        for text in ("Was sagt die StA dazu?",
                     "Termin beim OLG Musterstadt",
                     "Schreiben der Staatsanwaltschaft erhalten",
                     "Beschluss des Bundesverfassungsgerichts",
                     "Klage vor dem LG Musterstadt",
                     "Verfahren am AG Musterstadt",
                     "Bescheid vom FA Musterstadt",
                     "Post vom Finanzamt Musterstadt",
                     "Meldung ans Polizeipräsidium Musterstadt"):
            self.assertIn("Behoerde", check_datenschutz_gate(text), text)

    def test_mehrdeutige_kuerzel_ohne_kontext_gehen_durch(self):
        self.assertEqual(
            check_datenschutz_gate("Was macht ein Finanzamt allgemein?"), [])
        self.assertEqual(
            check_datenschutz_gate("Erklaere den Unterschied zwischen "
                                   "einer GmbH und einer AG."), [])

    def test_herr_frau_name_blockiert(self):
        for text in ("Brief an Herrn Beispielname schreiben",
                     "Frau Musterfrau-Doppel hat angerufen",
                     "Antwort von Herr Dr. Beispielname",
                     "Rueckmeldung von Frau von Beispielname"):
            self.assertIn("Personenname", check_datenschutz_gate(text), text)

    def test_generelles_namensverbot_vorname_allein(self):
        for text in ("Was hat Max gestern gemacht?",
                     "Anna schreibt einen Brief.",
                     "Annas Buch liegt hier.",
                     "Anna-Maria kommt morgen."):
            self.assertIn("Personenname", check_datenschutz_gate(text), text)

    def test_generelles_namensverbot_namenspaar(self):
        for text in ("Der Termin mit Mustermann Musterfrau ist morgen.",
                     "Bitte an Beispielname Musterfrau senden",
                     "Beispielname Musterfrau hat angerufen.",
                     "Rueckmeldung von Beispielname von Musterfrau"):
            self.assertIn("Personenname", check_datenschutz_gate(text), text)

    def test_generelles_namensverbot_titel_und_rolle(self):
        for text in ("Antwort von Dr. Mustermann erhalten",
                     "Der Richter Mustermann entscheidet morgen.",
                     "Zeugin Beispielname sagte aus.",
                     "Frage an die Staatsanwältin Mustermann"):
            self.assertIn("Personenname", check_datenschutz_gate(text), text)

    def test_generelles_namensverbot_kontext_und_initiale(self):
        for text in ("Er heißt Mustermann.",
                     "Die Person namens Beispielname fehlt.",
                     "Mein Name ist Mustermann.",
                     "Schreiben von M. Mustermann liegt vor."):
            self.assertIn("Personenname", check_datenschutz_gate(text), text)

    def test_anrede_nur_initiale_erlaubt(self):
        # Erlaubte Form: Herr/Frau + erster Buchstabe, kein voller Name.
        for text in ("Brief an Herrn M. und Frau S. schreiben.",
                     "Herr M. hat angerufen.",
                     "Frau S. Der Termin ist morgen.",
                     "Die Person heißt Herr M."):
            self.assertEqual(check_datenschutz_gate(text), [], text)

    def test_voller_name_trotz_initiale_blockiert(self):
        for text in ("Herr Mustermann hat angerufen.",
                     "Frau Musterfrau hat angerufen.",
                     "M. Mustermann hat angerufen.",
                     "Frau S. Mustermann kam gestern."):
            self.assertIn("Personenname", check_datenschutz_gate(text), text)

    def test_normale_fragen_ohne_namen_gehen_durch(self):
        for text in ("Was ist Datenschutz?",
                     "Erkläre das Grundgesetz.",
                     "Was macht ein Finanzamt?",
                     "Was ist heute aktuell wichtig? Nenne Quellen.",
                     "Erkläre Künstliche Intelligenz kurz.",
                     "Was steht im Bürgerlichen Gesetzbuch?",
                     "Wie funktioniert Google Search?",
                     "Nenne z. B. Datenschutz als Thema."):
            self.assertEqual(check_datenschutz_gate(text), [], text)

    def test_langes_dokument_blockiert(self):
        self.assertIn("Originaldokument", check_datenschutz_gate("x" * 2001))
        self.assertIn("Originaldokument",
                      check_datenschutz_gate("Sehr geehrte Damen und Herren, ..."))

    def test_call_wird_bei_treffer_nicht_ausgefuehrt(self):
        def opener_darf_nicht(req, timeout=None):
            raise AssertionError("Gate haette blockieren muessen")

        result = call_gemini("Stand zu 12 BvR 345/26?", "test-key",
                             opener=opener_darf_nicht)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "GATE")
        self.assertNotIn("345/26", result["fehler"])


if __name__ == "__main__":
    unittest.main()
