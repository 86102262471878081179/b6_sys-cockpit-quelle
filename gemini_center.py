# -*- coding: utf-8 -*-
"""
CENTER Punkt 25: Gemini-Anbindung ueber Streamlit Secrets.

Ehrlich statt Fake:
- Kein API-Key im Code, kein Key in der URL, kein Key in Logs/Anzeigen.
- Key nur aus st.secrets["GOOGLE_API_KEY"], Fallback os.environ.
- Ohne Key: klarer Fehlt-Status + Anleitung, kein simulierter Chat.
- Mit Key: echter REST-Aufruf an die offizielle Google-API
  (generativelanguage.googleapis.com), Key im Header x-goog-api-key.
- Nur Standardbibliothek (urllib) - keine neue Abhaengigkeit noetig.
  requests steht nicht in requirements.txt; httpx/google-genai schon,
  werden hier aber bewusst nicht gebraucht.

Die Kernfunktionen (get_api_key, build_gemini_request,
parse_gemini_response, extract_api_error, call_gemini) brauchen kein
Streamlit und sind ohne echten API-Aufruf testbar.
"""
import json
import os
import time
import urllib.error
import urllib.request

GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
SECRET_NAME = "GOOGLE_API_KEY"
TIMEOUT_SECONDS = 60


def get_api_key(secrets=None, environ=None):
    """Key aus Streamlit Secrets, sonst aus der Umgebung, sonst None.

    secrets: Mapping-artiges Objekt (z. B. st.secrets) oder None.
             Zugriff kann werfen, wenn keine Secrets-Datei existiert -
             das wird hier abgefangen.
    environ: Mapping (Standard: os.environ).
    Leere/Whitespace-Werte zaehlen als fehlend.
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


def build_gemini_request(prompt, api_key, model=GEMINI_MODEL):
    """(url, headers, payload_dict) fuer generateContent bauen.

    Der Key steht nur im Header x-goog-api-key, niemals in der URL.
    """
    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
        "User-Agent": "CENTER-Cockpit/25 Gemini-Anbindung",
    }
    payload = {"contents": [{"parts": [{"text": str(prompt)}]}]}
    return url, headers, payload


def parse_gemini_response(payload):
    """Antworttext aus einer generateContent-Antwort ziehen.

    Rueckgabe: (text, fehler). Genau einer von beiden ist gesetzt.
    Blockierte/leere Antworten werden ehrlich als Fehler gemeldet,
    nicht als erfundener Erfolg.
    """
    if not isinstance(payload, dict):
        return None, "Antwort ist kein JSON-Objekt."
    if "error" in payload:
        return None, extract_api_error(payload)
    feedback = payload.get("promptFeedback") or {}
    block_reason = feedback.get("blockReason")
    candidates = payload.get("candidates") or []
    if not candidates:
        if block_reason:
            return None, f"Anfrage von der API blockiert (blockReason: {block_reason})."
        return None, "API-Antwort ohne Kandidaten (leer)."
    candidate = candidates[0] or {}
    finish = candidate.get("finishReason")
    parts = ((candidate.get("content") or {}).get("parts")) or []
    text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
    if not text:
        if finish and finish != "STOP":
            return None, f"API-Antwort ohne Text (finishReason: {finish})."
        return None, "API-Antwort ohne Text."
    return text, None


def extract_api_error(payload):
    """Fehlermeldung aus einem Google-API-Fehlerobjekt, ohne Key."""
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            status = err.get("status", "")
            message = err.get("message", "")
            code = err.get("code", "")
            bits = [str(b) for b in (code, status, message) if b]
            if bits:
                return " - ".join(bits)
        if isinstance(err, str) and err:
            return err
    return "Unbekannter API-Fehler (keine Fehlermeldung in der Antwort)."


def call_gemini(prompt, api_key, model=GEMINI_MODEL, timeout=TIMEOUT_SECONDS, opener=None):
    """Echter Gemini-Aufruf. Rueckgabe-Dict, wirft nicht.

    {"ok": bool, "status": HTTP-Status oder "FEHLER", "ms": int,
     "text": Antworttext oder None, "fehler": Meldung oder None,
     "model": Modellname}
    Der Key taucht in keiner Rueckgabe auf.
    opener: fuer Tests injizierbar (Callable wie urllib.request.urlopen).
    """
    url, headers, payload = build_gemini_request(prompt, api_key, model=model)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers=headers)
    open_fn = opener or urllib.request.urlopen
    t0 = time.time()
    try:
        with open_fn(req, timeout=timeout) as response:
            status = response.status
            body = response.read().decode("utf-8", "replace")
        ms = round((time.time() - t0) * 1000)
        try:
            parsed = json.loads(body)
        except ValueError:
            return {"ok": False, "status": status, "ms": ms, "text": None,
                    "fehler": "API-Antwort ist kein gueltiges JSON.", "model": model}
        text, fehler = parse_gemini_response(parsed)
        return {"ok": text is not None, "status": status, "ms": ms,
                "text": text, "fehler": fehler, "model": model}
    except urllib.error.HTTPError as e:
        ms = round((time.time() - t0) * 1000)
        try:
            parsed = json.loads(e.read().decode("utf-8", "replace"))
            fehler = extract_api_error(parsed)
        except Exception:
            fehler = f"HTTP {e.code} ohne lesbare API-Fehlermeldung."
        return {"ok": False, "status": e.code, "ms": ms, "text": None,
                "fehler": fehler, "model": model}
    except Exception as e:  # Netzwerk, Timeout, DNS - ehrlich melden
        ms = round((time.time() - t0) * 1000)
        return {"ok": False, "status": "FEHLER", "ms": ms, "text": None,
                "fehler": f"{type(e).__name__}: {e}", "model": model}


def render_gemini(st, log_fn=None, honest_fn=None):
    """Streamlit-Ansicht fuer Punkt 25. st wird uebergeben, damit dieses
    Modul ohne Streamlit importier- und testbar bleibt.
    log_fn(kind, msg): optionaler Zeithash-Logger der App.
    honest_fn(text): optionale EHRLICH-Box der App.
    """
    if honest_fn is not None:
        honest_fn(
            "Echte Gemini-Anbindung ueber die offizielle Google-API. "
            "Der Key kommt nur aus den Streamlit Secrets (GOOGLE_API_KEY), "
            "steht nie im Code und wird nie angezeigt. Ohne Key gibt es "
            "keinen Chat und keinen simulierten Erfolg."
        )
    st.write(f"Modell: `{GEMINI_MODEL}` (REST, generativelanguage.googleapis.com)")
    try:
        secrets = st.secrets
    except Exception:
        secrets = None
    api_key = get_api_key(secrets=secrets)
    if not api_key:
        st.error("GOOGLE_API_KEY fehlt in den Streamlit Secrets.")
        st.markdown(
            "**So traegt Thomas den Key selbst ein (nicht in den Chat, nicht in den Code):**\n\n"
            "1. Streamlit Cloud oeffnen und diese App auswaehlen.\n"
            "2. Rechts oben auf **⋮ / Manage app** klicken.\n"
            "3. **Settings → Secrets** oeffnen.\n"
            "4. Diese Zeile eintragen (eigenen Key zwischen die Anfuehrungszeichen setzen):\n"
        )
        st.code('GOOGLE_API_KEY = "..."', language="toml")
        st.markdown(
            "5. **Save** klicken - die App startet danach neu.\n"
            "6. Diese Seite neu laden: Punkt 25 zeigt dann das Eingabefeld."
        )
        st.text_area("Frage an Gemini", value="", disabled=True,
                     placeholder="Deaktiviert: erst GOOGLE_API_KEY in den Streamlit Secrets eintragen.")
        st.button("An Gemini senden", disabled=True)
        return
    st.success("GOOGLE_API_KEY ist in den Streamlit Secrets gesetzt (Wert wird nicht angezeigt).")
    prompt = st.text_area("Frage an Gemini", placeholder="Frage eingeben ...")
    if st.button("An Gemini senden"):
        if not prompt.strip():
            st.warning("Bitte erst eine Frage eingeben.")
            return
        with st.spinner(f"Gemini ({GEMINI_MODEL}) wird aufgerufen ..."):
            result = call_gemini(prompt.strip(), api_key)
        if log_fn is not None:
            log_fn("GEMINI", f"Modell {result['model']} Status {result['status']} "
                             f"{result['ms']}ms ok={result['ok']}")
        c1, c2, c3 = st.columns(3)
        c1.metric("HTTP-Status", str(result["status"]))
        c2.metric("Latenz (gemessen)", f"{result['ms']} ms")
        c3.metric("Modell", result["model"])
        if result["ok"]:
            st.markdown(result["text"])
        else:
            st.error(f"Gemini-Aufruf fehlgeschlagen (HTTP {result['status']}): {result['fehler']}")
