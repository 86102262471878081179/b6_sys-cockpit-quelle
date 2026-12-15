# -*- coding: utf-8 -*-
"""
CENTER PIN-Schloss (Anordnung Thomas, 2026-12-15: oeffentlich ja,
vorerst mit PIN).

Ehrlich statt Fake:
- PIN nur aus Streamlit Secret CENTER_PIN, Fallback os.environ.
- Kein PIN-Wert in Code, Tests, Logs oder Anzeigen. Tests nutzen
  ausschliesslich eine synthetische Test-PIN in der Testumgebung.
- Ohne korrekte PIN zeigt app.py nur die Schloss-Seite und stoppt,
  bevor Navigation, Inhalte oder Cybrraria erreichbar sind.
- Ist CENTER_PIN nicht gesetzt, bleibt die App zu und zeigt den
  ehrlichen Hinweis, das Secret zu setzen. Kein Standard-PIN,
  kein Hintertuerchen.
- Fehlversuche werden in der Session gezaehlt; nach mehreren
  Fehlversuchen gilt eine kurze Wartezeit vor dem naechsten Versuch
  (Bremse gegen Raten, kein hartes Aussperren des Besitzers).

Die Kernfunktionen (get_center_pin, pin_status, try_unlock, lock)
brauchen kein Streamlit und sind ohne echte PIN testbar.
"""
import hmac
import os
import time

SECRET_NAME = "CENTER_PIN"
SESSION_KEY = "center_unlocked"
ATTEMPTS_KEY = "center_pin_attempts"
LAST_FAIL_KEY = "center_pin_last_fail"
# Ab so vielen Fehlversuchen greift die Wartezeit-Bremse.
WAIT_AFTER_ATTEMPTS = 3
# Wartezeit in Sekunden je weiterem Fehlversuch, gedeckelt.
WAIT_STEP_SECONDS = 10
WAIT_MAX_SECONDS = 60


def get_center_pin(secrets=None, environ=None):
    """PIN aus Secrets lesen, sonst aus der Umgebung. None = fehlt.

    secrets: Mapping-artiges Objekt (z. B. st.secrets) oder None.
    Leere oder Nur-Leerzeichen-Werte zaehlen als nicht gesetzt.
    Der Wert wird nie geloggt oder angezeigt.
    """
    value = None
    if secrets is not None:
        try:
            value = secrets.get(SECRET_NAME)
        except Exception:
            try:
                value = secrets[SECRET_NAME]
            except Exception:
                value = None
    if value is None:
        env = os.environ if environ is None else environ
        value = env.get(SECRET_NAME)
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def is_unlocked(session):
    """True nur, wenn diese Session ausdruecklich entsperrt wurde."""
    return bool(session.get(SESSION_KEY))


def pin_status(session, secrets=None, environ=None):
    """'offen' (entsperrt), 'schloss' (PIN gesetzt, zu) oder
    'fehlt' (CENTER_PIN nicht gesetzt, App bleibt zu)."""
    if is_unlocked(session):
        return "offen"
    if get_center_pin(secrets=secrets, environ=environ) is None:
        return "fehlt"
    return "schloss"


def wait_seconds(session, now=None):
    """Verbleibende Wartezeit nach Fehlversuchen, 0 = Versuch frei."""
    attempts = int(session.get(ATTEMPTS_KEY, 0) or 0)
    if attempts < WAIT_AFTER_ATTEMPTS:
        return 0
    last_fail = session.get(LAST_FAIL_KEY)
    if not last_fail:
        return 0
    wait = min(WAIT_MAX_SECONDS,
               WAIT_STEP_SECONDS * (attempts - WAIT_AFTER_ATTEMPTS + 1))
    now = time.time() if now is None else now
    remaining = wait - (now - float(last_fail))
    return max(0, int(remaining + 0.999)) if remaining > 0 else 0


def try_unlock(session, entered, secrets=None, environ=None, now=None):
    """PIN-Versuch pruefen. Rueckgabe: (ok, Meldung ohne PIN-Hinweis).

    Bei Erfolg wird die Session entsperrt und der Zaehler zurueck-
    gesetzt. Bei Misserfolg steigt der Versuchszahler; die Meldung
    verraet nichts ueber die echte PIN.
    """
    pin = get_center_pin(secrets=secrets, environ=environ)
    if pin is None:
        return False, ("CENTER_PIN ist nicht gesetzt. Bitte CENTER_PIN "
                       "in Streamlit Secrets setzen.")
    remaining = wait_seconds(session, now=now)
    if remaining > 0:
        return False, ("Zu viele Fehlversuche. Bitte %d Sekunden "
                       "warten und dann erneut versuchen." % remaining)
    entered = "" if entered is None else str(entered).strip()
    if entered and hmac.compare_digest(entered, pin):
        session[SESSION_KEY] = True
        session[ATTEMPTS_KEY] = 0
        session.pop(LAST_FAIL_KEY, None)
        return True, "Entsperrt."
    attempts = int(session.get(ATTEMPTS_KEY, 0) or 0) + 1
    session[ATTEMPTS_KEY] = attempts
    session[LAST_FAIL_KEY] = time.time() if now is None else now
    msg = "PIN falsch. Versuch %d." % attempts
    if attempts >= WAIT_AFTER_ATTEMPTS:
        msg += " Bitte kurz warten, bevor du es erneut versuchst."
    return False, msg


def lock(session):
    """Session wieder sperren (Schloss-Seite beim naechsten Lauf)."""
    session[SESSION_KEY] = False
    session[ATTEMPTS_KEY] = 0
    session.pop(LAST_FAIL_KEY, None)
