# -*- coding: utf-8 -*-
"""
CENTER Punkt 25: Cybrraria-Anbindung ueber Streamlit Secrets
(Anzeigename Cybrraria, dahinter Googles Gemini-API).

Ehrlich statt Fake:
- Kein API-Key im Code, kein Key in der URL, kein Key in Logs/Anzeigen.
- Key nur aus st.secrets["GOOGLE_API_KEY"], Fallback os.environ.
- Ohne Key: klarer Fehlt-Status + Anleitung, kein simulierter Chat.
- Mit Key: echter REST-Aufruf an die offizielle Google-API
  (generativelanguage.googleapis.com), Key im Header x-goog-api-key.
- Jeder Prompt enthaelt das echte aktuelle Datum und die aktuelle
  Uhrzeit in der Zeitzone Europe/Berlin (serverseitig erzeugt).
- Google-Search-Grounding wird als Tool "google_search" angefordert,
  wenn die API/das Modell es unterstuetzt. Lehnt die API das Tool ab,
  folgt genau ein ehrlich gekennzeichneter Fallback ohne Suche.
  Ohne Grounding-Metadaten/Quellen wird eine Antwort nicht als
  web-geprueft ausgegeben.
- Nur Standardbibliothek (urllib) - keine neue Abhaengigkeit noetig.
  requests steht nicht in requirements.txt; httpx/google-genai schon,
  werden hier aber bewusst nicht gebraucht.

Die Kernfunktionen (get_api_key, current_berlin_stamp,
build_gemini_request, parse_gemini_response, extract_grounding,
extract_api_error, call_gemini) brauchen kein Streamlit und sind ohne
echten API-Aufruf testbar.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover - sehr alte Python-Versionen
    ZoneInfo = None

GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
SECRET_NAME = "GOOGLE_API_KEY"
TIMEOUT_SECONDS = 60
BERLIN_TZ_NAME = "Europe/Berlin"

# --- Datenschutz-Gate (kritisch, Anordnung 2026-12-15) -------------------
# Oeffentliche Endpunkte (Gemini/Google, Render, Streamlit Cloud) duerfen
# niemals echte Gesundheitsdaten, Namen, Aktenzeichen oder Original-
# dokumente ungefiltert erhalten. Alles an externe APIs muss vorher durch
# den Stahlfurt-Anonymisierer (Behoerden B-01..B-13, Personen 001..034).
# Diese Tabelle ist der private Deonymisierungsschluessel und gehoert
# NICHT in dieses oeffentliche Repo. Deshalb hier ehrlich als Gate-
# Blocker: Eingabe wird vor jedem Call geprueft, bei Treffer wird
# BLOCKIERT (kein Call). Gemeldet wird nur die Kategorie, nie der
# sensible Inhalt (kein Log, keine Wiederholung).
# Eigene Namen kann Thomas privat ueber das Streamlit Secret
# DATENSCHUTZ_NAMEN (kommagetrennt) hinterlegen - nicht im Code.

_GATE_MUSTER = [
    ("Aktenzeichen", re.compile(
        r"\b\d{1,4}\s?(?:BvR|BvL|BvQ|BvE|Js|O\s?Js|U\s?Js|StR|ZR|AR|Ss|Ws|KLS|Ns|Cs|O|U|T|F|K|V|W)\s?\d{1,6}/\d{2,4}\b")),
    ("Aktenzeichen", re.compile(r"\b(?:Az\.?|Aktenzeichen|Geschaeftszeichen|Geschäftszeichen)\b", re.I)),
    ("ICD-10-Code", re.compile(r"\b[A-TV-Z]\d{2}(?:\.\d{1,2})?\b")),
    ("Gesundheitsdaten", re.compile(
        r"\b(?:LADA|Diabetes|Diagnose|ICD|Insulin|Patient(?:in|en)?|Krankenkasse|"
        r"Arztbrief|Befund|Therapie|Erkrankung|Blutdruck|HbA1c|Medikament)\b", re.I)),
    ("Originaldokument", re.compile(
        r"(?:Sehr geehrte|Mit freundlichen Gruessen|Mit freundlichen Grüßen|"
        r"Betreff:|Anlage:|Originaldokument)", re.I)),
    ("Kontaktdaten", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")),
    ("Kontaktdaten", re.compile(r"\bDE\d{2}(?:\s?\d{4}){4}\s?\d{2}\b")),
    # Behoerden (Stahlfurt B-01..B-13): eindeutige Kuerzel und
    # Langformen als eigenstaendiges Wort, schreibungsgenau (kein
    # Fehlalarm auf Kleinschreibung/allgemeine Woerter).
    ("Behoerde", re.compile(
        r"\b(?:GStA|StA|OLG|BVerfG|BGH|BVerwG|OVG|VG|LSG|SG|ArbG|LAG)\b")),
    ("Behoerde", re.compile(
        r"\b(?:Generalstaatsanwaltschaft|Staatsanwaltschaft|"
        r"Oberlandesgericht|Landgericht|Amtsgericht|"
        r"Bundesverfassungsgericht|Bundesgerichtshof|"
        r"Bundesverwaltungsgericht|Oberverwaltungsgericht|"
        r"Verwaltungsgericht|Landessozialgericht|Sozialgericht|"
        r"Arbeitsgericht|Landesarbeitsgericht|Polizeipraesidium|"
        r"Polizeipräsidium)(?:e?s)?\b")),
    # Mehrdeutige Kuerzel (AG/LG/FA) und Finanzamt nur mit Kontext:
    # Ortsname (grossgeschrieben), Zahl oder Aktenzeichen-Naehe.
    # So blockiert z. B. eine Firmen-AG oder ein allgemeines
    # "Was macht ein Finanzamt?" nicht.
    ("Behoerde", re.compile(
        r"\b(?:AG|LG|FA)\s+(?:[A-ZÄÖÜ][a-zäöüß]+|\d|[IVX]+\b)")),
    ("Behoerde", re.compile(
        r"\b(?:AG|LG|FA)\b[^.\n]{0,30}\b\d{1,4}\s?(?:Js|O\s?Js|BvR|"
        r"StR|ZR|AR|Ss|Ws|KLS|Ns|Cs)\s?\d{1,6}/\d{2,4}\b")),
    ("Behoerde", re.compile(
        r"\bFinanzamt\s+(?:[A-ZÄÖÜ][a-zäöüß]+|\d)")),
    # Personennamen in Anredeform: Herr/Frau/Herrn + Nachname
    # (auch Herr Dr. X, Frau X-Y, Herr von X). Keine echten Namen
    # im Code; private Liste bleibt DATENSCHUTZ_NAMEN-Secret.
    ("Personenname", re.compile(
        r"\b(?:Herr|Herrn|Frau)\s+(?:(?:Dr|Prof)\.?\s+)?"
        r"(?:von\s+|van\s+|de\s+)?"
        r"[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?\b")),
]

# --- Generelles Namensverbot (Anordnung 2026-12-15) ---------------------
# Kein Personenname an Gemini, egal in welcher Form. Heuristik:
# 1. Haeufige Vornamen (oeffentliche Liste, keine privaten Namen)
#    als eigenstaendiges grossgeschriebenes Wort blockieren.
#    Mehrdeutige Woerter, die zugleich normale Substantive sind
#    (z. B. Rose, Wolf, Ernst, Mark), sind bewusst ausgelassen.
# 2. Namenspaar: zwei aufeinanderfolgende grossgeschriebene Woerter
#    (Vor- + Nachname, auch mit Bindestrich/Adelspartikel), ausser
#    erlaubten Wendungen und Sach-/Rechtsbegriffen (Allowlist).
# 3. Titel/Rolle + Name, 4. Kontext (heisst/genannt/namens/Name ist),
#    5. Initiale + Nachname.
# Erlaubte Personenform ist nur Anrede + erster Buchstabe
# ("Herr M.", "Frau S.") - diese Form passiert das Gate. Folgt auf
# die Initiale aber ein voller Nachname, bleibt es blockiert.
# Ehrliche Grenze: ein unbekannter einzelner Nachname ohne Kontext
# kann durchrutschen; das DATENSCHUTZ_NAMEN-Secret bleibt die
# private Ergaenzung.

_VORNAMEN = frozenset("""
    Anna Maria Marie Sophie Sophia Emma Mia Hannah Emilia Lina Ella Lea
    Lena Leonie Johanna Clara Laura Julia Lisa Sarah Nina Jana Katharina Christina
    Sabine Susanne Petra Monika Andrea Stefanie Melanie Nicole Sandra Anja Katrin Silke
    Birgit Heike Gabriele Martina Daniela Vanessa Jessica Jennifer Michelle Nadine Simone Alexandra
    Franziska Viktoria Elisabeth Natalie Zoe Alina Amelie Annika Charlotte Elisa Emily Fiona
    Greta Ida Jule Lotta Luisa Magdalena Maja Mara Mathilda Melina Mira Nele
    Nora Paula Pia Ronja Stella Tamara Thea Valentina Elena Lucia Sofia Natalia
    Fatima Zeynep Layla Yasmin Nadia Leila Selin Elif Max Paul Leon Jonas
    Elias Noah Ben Finn Felix Luis Louis Luca Lukas Tim Jan Tom
    David Simon Fabian Tobias Sebastian Alexander Maximilian Philipp Florian Michael Andreas Stefan
    Christian Markus Martin Peter Wolfgang Klaus Jürgen Hans Karl Otto Franz Anton
    Christoph Dominik Erik Ingo Jens Johannes Jonathan Julian Julius Kai Kevin Kilian
    Lars Lennart Leo Leopold Levin Linus Lorenz Malte Manuel Marcel Marco Mario
    Marius Marvin Matthias Moritz Nick Nico Niklas Nils Oliver Oskar Pascal Patrick
    Rafael Rainer Ralf Raphael Rene Richard Robert Robin Ruben Samuel Sascha Silas
    Sven Theodor Theo Till Timo Tristan Ulrich Valentin Viktor Yannick James John
    William Charles Henry Edward Arthur Albert Alfred Andrew Anthony Brian Carl Carlos
    Diego Fernando Francisco Gabriel Giuseppe Giovanni Ivan Javier Jorge Jose Juan Miguel
    Pablo Pedro Pierre Piotr Sergei Vladimir Yuri Ali Mehmet Mustafa Ahmed Mohammed
    Emre Yusuf Ibrahim Hassan Omar Karim Samir Khaled Tariq Bilal Mert Kerem
    Onur Murat Kemal Orhan Cem Efe Arda Eren Kaan
""".split())

_VORNAME_MUSTER = re.compile(
    r"\b(?:" + "|".join(sorted(_VORNAMEN, key=len, reverse=True)) + r")s?\b")

# Sach-/Rechts-/Systembegriffe: ein Namenspaar mit einem dieser
# Woerter ist kein Personenname (z. B. "Buergerliches Gesetzbuch",
# "Kuenstliche Intelligenz", "Google Search").
_SACHBEGRIFFE = frozenset("""
    Datenschutz Grundgesetz Finanzamt Quelle Quellen Intelligenz Recht Rechte
    Gesetz Gesetze Gesetzbuch Artikel Absatz Paragraph Verfassung Gericht
    Gerichte Verfahren Entscheidung Beschluss Urteil Klage Antrag Frist Kosten
    Steuer Steuern Einkommen Rente Versicherung Vertrag Kündigung Wohnung
    Arbeit Gesundheit Krankheit Pflege Familie Kind Kinder Schule Bildung
    Umwelt Klima Energie Wirtschaft Politik Geschichte Wissenschaft Technik
    Internet Computer Software Daten Sicherheit Freiheit Demokratie Staat Bund
    Land Länder Stadt Gemeinde Bürger Bürgerin Mensch Menschen Leben Welt
    Zeit Jahr Jahre Monat Monate Woche Wochen Tag Tage Heute Morgen Abend
    Nacht Wetter Nachrichten Informationen Information Beispiel Beispiele
    Frage Fragen Antwort Antworten Text Texte Buch Bücher Sprache Deutsch
    Englisch Deutschland Berlin Europa Januar Februar März April Mai Juni
    Juli August September Oktober November Dezember Montag Dienstag Mittwoch
    Donnerstag Freitag Samstag Sonntag Frühling Sommer Herbst Winter
    Weihnachten Ostern Neujahr Geburtstag Thema Themen Bereich Art Weise Form
    Fall Fälle Sache Punkt Teil Teile Seite Kapitel Abschnitt Nummer Zahl
    Wert Preis Euro Prozent Meter Kilometer Stunde Stunden Minute Minuten
    Sekunde Sekunden Uhr Datum Termin Termine Ort Orte Strafrecht Zivilrecht
    Verwaltungsrecht Verfassungsrecht Arbeitsrecht Sozialrecht Steuerrecht
    Familienrecht Erbrecht Mietrecht Schadensersatz Schmerzensgeld Unterhalt
    Sorgerecht Betreuung Vollmacht Testament Erbe Eigentum Besitz Forderung
    Anspruch Ansprüche Pflicht Pflichten Grundrechte Menschenrechte
    Rechtsstaat Gewaltenteilung Bundesstaat Föderalismus Parlament Regierung
    Ministerium Behörde Behörden Amt Ämter Polizei Feuerwehr Universität
    Hochschule Bibliothek Archiv Akte Akten Dokument Dokumente Brief Briefe
    Schreiben Mail Code Codes Test Tests Datei Dateien Ordner System Systeme
    Programm Programme Funktion Funktionen Key Token Server Datenbank
    Datenbanken Google Gemini Streamlit Secrets Cloud Search Grounding Gate
    Center Dashboard Notebook Notebooks Register Stahlfurt Anonymisierer
    Prompt Prompts Chat App Apps Website Online Dank Tag Abend Morgen
    Staatsanwaltschaft Generalstaatsanwaltschaft Oberlandesgericht Landgericht
    Amtsgericht Bundesverfassungsgericht Bundesgerichtshof
    Bundesverwaltungsgericht Oberverwaltungsgericht Verwaltungsgericht
    Landessozialgericht Sozialgericht Arbeitsgericht Landesarbeitsgericht
    Polizeipraesidium Polizeipräsidium Künstliche Kuenstliche Öffentliche
    Öffentliches Bürgerliche Bürgerliches Deutsche Deutscher Deutsches
    Europäische Europäisches Internationale Soziale Soziales Allgemeine
    Allgemeines Besondere Besonderes Neue Neues Aktuelle Aktuelles Wichtige
    Wichtiges Große Kleine Erste Zweite Dritte Letzte Nächste Weitere Andere
    Eigene Gesamte Ganze Eins Zwei Drei Vier Fünf Sechs Sieben Acht Neun Zehn
    Elf Zwölf
""".split())

_ERLAUBTE_WENDUNGEN = frozenset({
    "Google Search", "Streamlit Secrets", "Streamlit Cloud",
    "Datenschutz Gate", "Google Gemini", "Künstliche Intelligenz",
    "Bürgerliches Gesetzbuch", "Öffentliches Recht", "Guten Morgen",
    "Guten Tag", "Guten Abend", "Frohe Weihnachten", "Alles Gute",
    "Vielen Dank",
})

# Satzanfang: grossgeschriebene Verben/Fragewoerter/Artikel sind kein
# Name ("Nenne Quellen", "Erklaere Photosynthese").
_SATZANFANG_ERLAUBT = frozenset("""
    Was Wie Warum Weshalb Wann Wo Wer Wen Wem Wessen Welche Welcher Welches
    Erkläre Erklaere Nenne Liste Zeige Schreibe Erstelle Fasse Gib Mache Mach
    Prüfe Pruefe Vergleiche Beschreibe Definiere Übersetze Uebersetze Rechne
    Berechne Suche Finde Sage Sag Hilf Kannst Könntest Koenntest Ist Sind Hat
    Haben Gibt Bitte Danke Hallo Guten Frohe Alles Viel Viele Jeder Jede Kein
    Keine Mein Meine Dein Deine Seine Ihre Unser Unsere Dieser Diese Dieses
    Der Die Das Den Dem Des Ein Eine Einen Einem Einer Und Oder Aber Auch
    Noch Nur Schon Heute Morgen Gestern Jetzt Dann Danach Zuerst Außerdem
    Ausserdem Zum Zur Im Am An In Von Mit Für Fuer Über Ueber Unter Nach Vor
    Bei Aus Durch Gegen Ohne Um Als Wenn Weil Dass Ob So Sehr Mehr Weniger
    Gut Besser Wichtig Aktuell
""".split())

_WORT_MUSTER = re.compile(
    r"[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)*")

_TITEL_ROLLEN_MUSTER = re.compile(
    r"\b(?:Dr|Prof|Doktor|Professor|Professorin|Richter|Richterin|"
    r"Staatsanwalt|Staatsanwältin|Staatsanwaeltin|Anwalt|Anwältin|"
    r"Anwaeltin|Zeuge|Zeugin|Kläger|Klaeger|Klägerin|Beklagte|Beklagter|"
    r"Angeklagte|Angeklagter|Beschuldigte|Beschuldigter|Geschädigte|"
    r"Geschädigter|Antragsteller|Antragstellerin|Beschwerdeführer|"
    r"Beschwerdeführerin|Gutachter|Gutachterin|Sachbearbeiter|"
    r"Sachbearbeiterin|Polizist|Polizistin|Beamter|Beamtin|"
    r"Bürgermeister|Bürgermeisterin|Notar|Notarin|Arzt|Ärztin|Aerztin|"
    r"Vorsitzender|Vorsitzende|Vorsitzenden)\.?\s+"
    r"(?:(?:Dr|Prof)\.?\s+)?(?:med\.?\s+)?"
    r"(?:von\s+|van\s+|de\s+)?"
    r"([A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?)")

_NAMENSKONTEXT_MUSTER = re.compile(
    r"\b(?i:heißt|heisst|genannt|namens|name\s+(?:ist|lautet)|"
    r"vorname\s+(?:ist|lautet)|nachname\s+(?:ist|lautet)|mit\s+namen)\s+"
    r"(?:(?:Herr|Frau|Herrn)\s+)?(?:von\s+|van\s+|de\s+)?"
    r"([A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?)")

_INITIALE_MUSTER = re.compile(
    r"\b[A-ZÄÖÜ]\.\s+([A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?)")


def _ist_sachbegriff(wort):
    return wort in _SACHBEGRIFFE or wort.split("-")[0] in _SACHBEGRIFFE


def _hat_personenname(text):
    """Generelles Namensverbot: True, wenn ein Personenname erkannt wird."""
    if _VORNAME_MUSTER.search(text):
        return True
    for muster in (_TITEL_ROLLEN_MUSTER, _NAMENSKONTEXT_MUSTER):
        for treffer in muster.finditer(text):
            # "heisst Herr M." ist die erlaubte Initialen-Form.
            if treffer.group(1) in ("Herr", "Herrn", "Frau"):
                continue
            if not _ist_sachbegriff(treffer.group(1)):
                return True
    for treffer in _INITIALE_MUSTER.finditer(text):
        # Abkuerzungen wie "z. B. Datenschutz" sind keine Initiale.
        if re.search(r"(?:^|\s)[a-zäöüß]\.\s*$", text[:treffer.start()]):
            continue
        if _ist_sachbegriff(treffer.group(1)):
            continue
        # Erlaubt: Anrede + nur Initiale ("Herr M.", "Frau S."), wenn
        # danach ein neuer Satz/eine Wendung folgt. Folgt ein voller
        # Nachname ("Frau S. Mustermann"), bleibt es blockiert.
        if (re.search(r"\b(?:Herr|Herrn|Frau)\s+$", text[:treffer.start()])
                and treffer.group(1) in _SATZANFANG_ERLAUBT):
            continue
        return True
    woerter = list(_WORT_MUSTER.finditer(text))
    for erstes, zweites in zip(woerter, woerter[1:]):
        dazwischen = text[erstes.end():zweites.start()]
        if not (re.fullmatch(r" +", dazwischen)
                or re.fullmatch(r"\s+(?:von|van|de|zu|ten|ter)\s+",
                                dazwischen)):
            continue
        wort1, wort2 = erstes.group(0), zweites.group(0)
        if f"{wort1} {wort2}" in _ERLAUBTE_WENDUNGEN:
            continue
        if _ist_sachbegriff(wort1) or _ist_sachbegriff(wort2):
            continue
        davor = text[:erstes.start()].rstrip()
        satzanfang = not davor or davor[-1] in ".!?:;\"'„("
        if satzanfang and wort1 in _SATZANFANG_ERLAUBT:
            continue
        return True
    return False


GATE_MAX_ZEICHEN = 2000
GATE_MAX_ZEILEN = 40


def check_datenschutz_gate(prompt, extra_namen=None):
    """Eingabe vor externem API-Call pruefen.

    Rueckgabe: Liste gefundener Kategorien (leer = Durchlass).
    Der sensible Inhalt selbst wird nie zurueckgegeben/geloggt.
    extra_namen: iterable privater Namen (aus Secrets, nicht aus Code).
    """
    text = str(prompt or "")
    kategorien = []
    for kategorie, muster in _GATE_MUSTER:
        if kategorie not in kategorien and muster.search(text):
            kategorien.append(kategorie)
    if "Personenname" not in kategorien and _hat_personenname(text):
        kategorien.append("Personenname")
    for name in extra_namen or []:
        name = str(name).strip()
        if name and re.search(r"\b" + re.escape(name) + r"\b", text, re.I):
            if "Personenname" not in kategorien:
                kategorien.append("Personenname")
            break
    if len(text) > GATE_MAX_ZEICHEN or text.count("\n") + 1 > GATE_MAX_ZEILEN:
        if "Originaldokument" not in kategorien:
            kategorien.append("Originaldokument")
    return kategorien


def gate_namen_aus_secrets(secrets=None, environ=None):
    """Private Namensliste aus Secret DATENSCHUTZ_NAMEN (kommagetrennt)."""
    wert = None
    if secrets is not None:
        try:
            wert = secrets.get("DATENSCHUTZ_NAMEN")
        except Exception:
            wert = None
    if not wert:
        env = os.environ if environ is None else environ
        try:
            wert = env.get("DATENSCHUTZ_NAMEN")
        except Exception:
            wert = None
    if not wert:
        return []
    return [n.strip() for n in str(wert).split(",") if n.strip()]


_WOCHENTAGE = (
    "Montag", "Dienstag", "Mittwoch", "Donnerstag",
    "Freitag", "Samstag", "Sonntag",
)


def current_berlin_stamp(now=None):
    """Echtes aktuelles Datum + Uhrzeit in Europe/Berlin als Text.

    ``now`` ist nur fuer Tests: ein aware datetime wird nach Berlin
    umgerechnet, ein naives datetime als UTC verstanden. Ist die
    Zeitzonen-Datenbank nicht verfuegbar, wird ehrlich UTC ausgewiesen
    statt eine falsche Berlin-Zeit zu behaupten.
    """
    if now is None:
        now_utc = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now_utc = now.replace(tzinfo=timezone.utc)
    else:
        now_utc = now.astimezone(timezone.utc)
    tz = None
    if ZoneInfo is not None:
        try:
            tz = ZoneInfo(BERLIN_TZ_NAME)
        except Exception:
            tz = None
    if tz is None:
        local = now_utc
        zone_label = "UTC (Europe/Berlin nicht verfuegbar)"
    else:
        local = now_utc.astimezone(tz)
        zone_label = BERLIN_TZ_NAME
    offset = local.strftime("%z")
    offset = f"{offset[:3]}:{offset[3:]}" if len(offset) == 5 else offset
    return (
        f"{_WOCHENTAGE[local.weekday()]}, "
        f"{local.strftime('%d.%m.%Y %H:%M:%S')} "
        f"{local.strftime('%Z')} ({zone_label}, UTC{offset})"
    )


def prompt_mit_zeitkontext(prompt, now=None):
    """Prompt mit echtem Berlin-Zeitstempel und Grounding-Anweisung."""
    stamp = current_berlin_stamp(now=now)
    text = (
        f"[Aktueller Zeitpunkt: {stamp}]\n"
        "Nutze dieses Datum und diese Uhrzeit als aktuellen Zeitpunkt. "
        "Fuer aktuelle oder zeitkritische Informationen nutze, falls "
        "verfuegbar, die Google-Search-Grounding-Suche und nenne die "
        "Quellen. Wenn keine Suche verfuegbar ist oder keine Quellen "
        "geliefert werden, sage das offen und rate nicht.\n\n"
        f"{prompt}"
    )
    return text, stamp


def get_api_key(secrets=None, environ=None):
    """Key aus Streamlit Secrets, sonst aus der Umgebung, sonst None.

    secrets: Mapping-artiges Objekt (z. B. st.secrets) oder None.
    Zugriff kann werfen, wenn keine Secrets-Datei existiert -
    das wird hier abgefangen.
    """
    if secrets is not None:
        try:
            value = secrets.get(SECRET_NAME)
        except Exception:
            value = None
        if value and str(value).strip():
            return str(value).strip()
    env = os.environ if environ is None else environ
    try:
        value = env.get(SECRET_NAME)
    except Exception:
        value = None
    if value and str(value).strip():
        return str(value).strip()
    return None


def build_gemini_request(prompt, api_key, model=GEMINI_MODEL,
                         use_google_search=True, now=None):
    """(url, headers, payload) fuer generateContent.

    Der Key steht nur im Header x-goog-api-key, nie in der URL
    (URLs landen in Logs). Der Prompt-Text enthaelt immer den echten
    aktuellen Berlin-Zeitstempel. Mit ``use_google_search`` wird das
    offizielle Grounding-Tool ``google_search`` angefordert.
    """
    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
        "User-Agent": "b6_sys-cockpit/1.0",
    }
    text, _stamp = prompt_mit_zeitkontext(str(prompt), now=now)
    payload = {"contents": [{"parts": [{"text": text}]}]}
    if use_google_search:
        payload["tools"] = [{"google_search": {}}]
    return url, headers, payload


def extract_api_error(payload):
    """Fehlertext aus einem API-Fehlerobjekt, sonst generisch."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            return payload[:500] if payload else "Unbekannter API-Fehler."
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            parts = [str(err.get(k)) for k in ("code", "status", "message")
                     if err.get(k)]
            if parts:
                return " - ".join(parts)
        if isinstance(err, str) and err:
            return err
    return "Unbekannter API-Fehler (kein Fehlerobjekt in der Antwort)."


def parse_gemini_response(payload):
    """(text, fehler) aus der generateContent-Antwort. Genau eines ist None."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            return None, "Antwort ist kein gueltiges JSON."
    if not isinstance(payload, dict):
        return None, "Antwort ist kein JSON-Objekt."
    if "error" in payload:
        return None, extract_api_error(payload)
    feedback = payload.get("promptFeedback") or {}
    if isinstance(feedback, dict) and feedback.get("blockReason"):
        return None, f"Prompt blockiert: {feedback['blockReason']}"
    candidates = payload.get("candidates") or []
    if not candidates:
        return None, "Keine Antwort-Kandidaten in der API-Antwort."
    cand = candidates[0] or {}
    parts = ((cand.get("content") or {}).get("parts")) or []
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    if not text.strip():
        reason = cand.get("finishReason", "unbekannt")
        return None, f"Leere Antwort (finishReason: {reason})."
    return text.strip(), None


def extract_grounding(payload):
    """Grounding-Metadaten ehrlich auswerten.

    Rueckgabe: dict mit ``grounded`` (nur True, wenn die API wirklich
    Grounding-Metadaten geliefert hat), ``sources`` (Titel/URI-Liste),
    ``queries`` und ``search_entry_point_html`` (von Google gelieferte
    Suchvorschlaege, falls vorhanden). CamelCase- und Snake-Case-
    Feldnamen werden beide akzeptiert.
    """
    result = {
        "grounded": False,
        "sources": [],
        "queries": [],
        "search_entry_point_html": None,
    }
    if not isinstance(payload, dict):
        return result
    candidates = payload.get("candidates") or []
    if not candidates or not isinstance(candidates[0], dict):
        return result
    meta = (candidates[0].get("groundingMetadata")
            or candidates[0].get("grounding_metadata"))
    if not isinstance(meta, dict) or not meta:
        return result
    result["grounded"] = True
    queries = (meta.get("webSearchQueries")
               or meta.get("web_search_queries") or [])
    result["queries"] = [str(q) for q in queries if q]
    chunks = (meta.get("groundingChunks")
              or meta.get("grounding_chunks") or [])
    seen = set()
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        web = chunk.get("web") or {}
        if not isinstance(web, dict):
            continue
        uri = str(web.get("uri") or "").strip()
        title = str(web.get("title") or uri).strip()
        if uri and uri not in seen:
            seen.add(uri)
            result["sources"].append({"title": title, "uri": uri})
    entry = (meta.get("searchEntryPoint")
             or meta.get("search_entry_point") or {})
    if isinstance(entry, dict):
        html = entry.get("renderedContent") or entry.get("rendered_content")
        if html:
            result["search_entry_point_html"] = str(html)
    return result


def _grounding_note(grounding, requested, fallback=False, api_fehler=None):
    if fallback:
        return (
            "Fallback ohne Google-Search-Grounding: Der "
            f"Grounding-Versuch fehlgeschlagen ({api_fehler}). Diese Antwort ist "
            "nicht web-geprueft."
        )
    if not requested:
        return "Google-Search-Grounding war nicht aktiviert; nicht web-geprueft."
    if grounding.get("grounded") and grounding.get("sources"):
        return "Google-Search-Grounding aktiv; Quellen unten."
    if grounding.get("grounded"):
        return (
            "Google-Search-Grounding-Metadaten vorhanden, aber keine "
            "Quellen geliefert; Angaben nicht als belegt behandeln."
        )
    return (
        "Google-Search-Grounding war angefordert, aber die Antwort "
        "enthaelt keine Grounding-Metadaten/Quellen; nicht als "
        "web-geprueft behandeln."
    )


def _looks_like_grounding_unsupported(status, fehler):
    """Nur bei klaren Tool-/Grounding-Ablehnungen (HTTP 400) fallbacken."""
    if status not in (400, 403, 429) or not fehler:
        return False
    low = str(fehler).lower()
    markers = (
        "google_search", "google search", "grounding", "tool",
        "not supported", "unsupported", "unknown name",
        "unknown field", "invalid json payload", "quota", "resource_exhausted",
    )
    return any(marker in low for marker in markers)


def _finish(base, started):
    dauer = round(time.time() - started, 2)
    base["dauer_s"] = dauer
    base["ms"] = int(dauer * 1000)
    return base


def _call_once(prompt, api_key, model, timeout, opener,
               use_google_search, now, stamp):
    url, headers, payload = build_gemini_request(
        prompt, api_key, model=model,
        use_google_search=use_google_search, now=now,
    )
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    started = time.time()
    base = {
        "ok": False,
        "status": "FEHLER",
        "text": None,
        "fehler": None,
        "dauer_s": None,
        "ms": None,
        "modell": model,
        "model": model,
        "berlin_time": stamp,
        "grounding_requested": bool(use_google_search),
        "grounding": False,
        "grounding_sources": [],
        "grounding_queries": [],
        "grounding_fallback": False,
        "grounding_note": _grounding_note({}, use_google_search),
        "search_entry_point_html": None,
    }
    try:
        with opener(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", "replace")
            fehler = extract_api_error(json.loads(raw))
        except Exception:
            fehler = f"HTTP {exc.code} {exc.reason}"
        base.update(status=exc.code, fehler=fehler)
        return _finish(base, started)
    except Exception as exc:  # URLError, Timeout, DNS ...
        base.update(fehler=f"{type(exc).__name__}: {exc}")
        return _finish(base, started)
    try:
        data = json.loads(raw)
    except ValueError:
        base.update(status=status,
                    fehler=f"Antwort ist kein JSON: {raw[:200]}")
        return _finish(base, started)
    text, fehler = parse_gemini_response(data)
    grounding = extract_grounding(data)
    base.update(
        ok=fehler is None,
        status=status,
        text=text,
        fehler=fehler,
        grounding=grounding["grounded"],
        grounding_sources=grounding["sources"],
        grounding_queries=grounding["queries"],
        grounding_note=_grounding_note(grounding, use_google_search),
        search_entry_point_html=grounding["search_entry_point_html"],
    )
    return _finish(base, started)


def call_gemini(prompt, api_key, model=GEMINI_MODEL,
                timeout=TIMEOUT_SECONDS, opener=None,
                use_google_search=True, now=None, extra_namen=None):
    """Echter API-Aufruf. Rueckgabe-Dict ohne Key.

    ``opener`` ist injizierbar (Tests ohne Netz): callable(req, timeout=...)
    mit Context-Manager-Response (.status, .read()).

    Ablauf: Prompt mit echtem Berlin-Zeitstempel; zuerst mit
    Google-Search-Grounding-Tool. Lehnt die API das Tool klar ab
    (HTTP 400 mit Tool-/Grounding-Bezug), folgt genau ein Fallback
    ohne Suche, ehrlich als ``grounding_fallback`` gekennzeichnet.
    Andere Fehler (z. B. 403 Key-Problem) werden nicht kaschiert.
    """
    kategorien = check_datenschutz_gate(prompt, extra_namen=extra_namen)
    if kategorien:
        return {"ok": False, "status": "GATE", "ms": 0, "dauer_s": 0,
                "text": None, "model": model, "modell": model,
                "grounding": False, "grounding_fallback": False,
                "gate": kategorien,
                "fehler": ("Datenschutz-Gate: Anfrage blockiert, kein Call "
                           "an Cybrraria. Gefundene Kategorie(n): "
                           + ", ".join(kategorien) + ". Erst durch den "
                           "Stahlfurt-Anonymisierer (B-01..B-13, 001..034) "
                           "laufen lassen, dann erneut senden.")}
    if opener is None:
        opener = urllib.request.urlopen
    now_dt = now if now is not None else datetime.now(timezone.utc)
    stamp = current_berlin_stamp(now=now_dt)
    result = _call_once(prompt, api_key, model, timeout, opener,
                        use_google_search, now_dt, stamp)
    if (use_google_search and not result["ok"]
            and _looks_like_grounding_unsupported(result["status"],
                                                  result["fehler"])):
        api_fehler = result["fehler"]
        fallback = _call_once(prompt, api_key, model, timeout, opener,
                              False, now_dt, stamp)
        fallback["grounding_requested"] = True
        fallback["grounding_fallback"] = True
        fallback["grounding"] = False
        fallback["grounding_sources"] = []
        fallback["grounding_queries"] = []
        fallback["search_entry_point_html"] = None
        fallback["grounding_note"] = _grounding_note(
            {}, True, fallback=True, api_fehler=api_fehler)
        if not fallback["ok"]:
            fallback["fehler"] = (
                f"{fallback['fehler']} "
                f"(Grounding-Versuch vorher abgelehnt: {api_fehler})"
            )
        return fallback
    return result


def render_gemini(st, log_fn=None, honest_fn=None):
    """Streamlit-Ansicht fuer Punkt 25. st wird uebergeben, damit dieses
    Modul ohne Streamlit importier- und testbar bleibt.
    log_fn(kind, msg): optionaler Zeithash-Logger der App.
    honest_fn(text): optionale Ehrlich-Box der App.
    """
    st.markdown("### 🤖 Cybrraria")
    try:
        secrets = st.secrets
    except Exception:
        secrets = None
    api_key = get_api_key(secrets=secrets)
    stamp = current_berlin_stamp()

    c1, c2, c3 = st.columns(3)
    c1.metric("API-Key", "gesetzt" if api_key else "FEHLT")
    c2.metric("Modell", GEMINI_MODEL)
    c3.metric("Grounding", "Google Search")
    st.caption(
        f"Aktueller Zeitpunkt: {stamp} · Dieser Zeitstempel wird bei "
        "jeder Anfrage neu erzeugt und in den Prompt geschrieben. "
        "Google-Search-Grounding wird angefordert; falls die API es "
        "ablehnt, zeigt die App einen ehrlichen Fallback ohne Suche. "
        "Der Key wird nie angezeigt."
    )
    if honest_fn is not None:
        try:
            honest_fn(
                "Cybrraria laeuft ueber Googles Gemini-API: echter REST-Aufruf "
                "an generativelanguage.googleapis.com, "
                "Key nur im Header aus Streamlit Secrets. Prompt mit "
                "echter Berlin-Zeit; Google-Search-Grounding nur dann "
                "als geprueft ausgewiesen, wenn Quellen zurueckkommen. "
                "Datenschutz-Gate aktiv: generelles Namensverbot "
                "(kein Personenname, egal ob Vorname, Namenspaar, "
                "Titel/Rolle + Name oder Herr/Frau + Nachname; "
                "Personen nur als Herr/Frau + erster Buchstabe, "
                "z. B. Herr M. / Frau S.), "
                "Gesundheitsdaten, Behoerden (StA, OLG usw.), "
                "Aktenzeichen und Originaldokumente werden vor jedem "
                "Call blockiert (Stahlfurt-Anonymisierer B-01..B-13, 001..034)."
            )
        except Exception:
            pass

    if not api_key:
        st.error(
            "GOOGLE_API_KEY fehlt. In Streamlit Cloud: App settings → "
            "Secrets → GOOGLE_API_KEY eintragen, dann Reboot. "
            "Ohne Key kein Chat - hier wird nichts simuliert."
        )
        st.text_area("Frage an Cybrraria", key="gemini_prompt",
                     disabled=True,
                     placeholder="Erst GOOGLE_API_KEY in den Secrets setzen.")
        return

    st.success("GOOGLE_API_KEY ist gesetzt (Wert wird nicht angezeigt).")
    prompt = st.text_area(
        "Frage an Cybrraria",
        key="gemini_prompt",
        placeholder="z. B. Was ist heute aktuell wichtig? Nenne Quellen.",
    )
    if st.button("🚀 Cybrraria fragen", key="gemini_send"):
        if not prompt or not prompt.strip():
            st.info("Bitte zuerst eine Frage eingeben.")
            return
        with st.spinner("Cybrraria denkt nach …"):
            result = call_gemini(prompt.strip(), api_key,
                                 extra_namen=gate_namen_aus_secrets(secrets=secrets))
        if log_fn is not None:
            try:
                log_fn(
                    "gemini",
                    f"status={result.get('status')} ms={result.get('ms')} "
                    f"model={result.get('model')} "
                    f"grounding={result.get('grounding')} "
                    f"fallback={result.get('grounding_fallback')}",
                )
            except Exception:
                pass
        st.caption(
            f"Zeitstempel im Prompt: {result.get('berlin_time')} · "
            f"Status: {result.get('status')} · "
            f"Dauer: {result.get('ms')} ms · "
            f"Modell: {result.get('model')}"
        )
        if result.get("grounding") and result.get("grounding_sources"):
            st.success(result.get("grounding_note"))
        elif result.get("grounding_fallback"):
            st.warning(result.get("grounding_note"))
        else:
            st.info(result.get("grounding_note"))
        if result.get("ok"):
            st.markdown(result.get("text") or "")
            sources = result.get("grounding_sources") or []
            if sources:
                st.markdown("**Quellen (Google-Search-Grounding):**")
                for source in sources:
                    title = source.get("title") or source.get("uri")
                    uri = source.get("uri")
                    st.markdown(f"- [{title}]({uri})")
            entry_html = result.get("search_entry_point_html")
            if entry_html:
                try:
                    import streamlit.components.v1 as components
                    components.html(entry_html, height=110, scrolling=True)
                except Exception:
                    st.caption("Google-Suchvorschlaege konnten nicht "
                               "eingebettet werden.")
        else:
            st.error(f"Cybrraria-Fehler: {result.get('fehler')}")


# Alias, falls andere Module den laengeren Namen erwarten.
render_gemini_center = render_gemini
