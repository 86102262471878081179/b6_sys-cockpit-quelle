# -*- coding: utf-8 -*-
"""
CENTER :: b6_sys-cockpit-quelle
25 Navigationspunkte als echte lokale Werkzeuge oder ehrlicher Status.
Keine erfundenen Live-Werte: Backend-/Peer-/eBPF-Angaben werden als
Status, Theater oder Session-Zustand gekennzeichnet.
Zeithash: SHA256(Zeitstempel | Prev-Hash | Art | Nachricht), verkettet.
"""
import colorsys
import csv
import hashlib
import html
import io
import json
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="b6_sys Komponenten", layout="wide", initial_sidebar_state="expanded")

BACKEND_DEFAULT = "https://aragon-backend-api.onrender.com"
REPO_URL = "https://github.com/86102262471878081179/b6_sys-cockpit-quelle"
NAV = [
    "01 Omni-Shooter Archiv", "02 Rat - Abstimmung lokal", "03 Neuro-Core Status",
    "04 DNA Security - Hash-Check", "05 ColorSphere", "06 Rule 30 Automat",
    "07 eBPF Theater", "08 Browser-Links", "09 API-Status", "10 Graph",
    "11 Entitaeten", "12 Codex", "13 Vault (Session)", "14 DeepSeek Booster-Prompt",
    "15 Council - Abstimmung", "16 WORM-Audit", "17 Chronik",
    "18 Feindregister (lokal)", "19 Live-Metriken 79/41", "20 Peer-Swarm Status",
    "21 Kill-Switch (Session)", "22 Export", "23 Architektur-Matrix", "24 Notebook-Register 133/118", "25 Gemini API",
]
RAT = ["Thomas (Vorsitz)", "Sitz A - Recht", "Sitz B - Technik", "Sitz C - Forensik", "Sitz D - Archiv", "Sitz E - Ethik"]

CSS = """
<style>
.stApp{background:#020403;color:#d7ffe0;font-family:ui-monospace,Menlo,Consolas,monospace}
[data-testid="stSidebar"]{background:#050807;border-right:2px solid #00ff41}
h1,h2,h3{color:#00ff41!important;text-shadow:0 0 12px rgba(0,255,65,.55);letter-spacing:.04em}
.center-header{border:2px solid #ff0033;background:linear-gradient(90deg,#120006,#021207);padding:14px 18px;margin-bottom:12px}
.center-header .t{font-size:28px;font-weight:900;color:#fff}.center-header .s{color:#ffb3c1}
.zeithash{border:1px solid #00e5ff;background:#02141a;padding:10px 12px;word-break:break-all;font-size:12px;line-height:1.7}
.zeithash b{color:#00e5ff}.honest{border-left:5px solid #ffcc00;background:#171200;padding:10px 12px;margin:8px 0}
.theater{border:3px dashed #ffcc00;background:#1a1400;color:#ffe082;padding:14px;font-size:20px;font-weight:900;text-align:center}
.swatch{height:86px;border:1px solid #00ff41;padding:6px;font-size:11px;word-break:break-all}
[data-testid="stMetric"]{border:1px solid #00ff41;background:#041007;padding:10px}
.stButton button,.stDownloadButton button{border:1px solid #00ff41!important;color:#00ff41!important;background:#021207!important;font-weight:800}
code{color:#8affc1!important}
[data-testid="stMetricValue"]{color:#00ff41!important}[data-testid="stMetricLabel"],label,p,span{color:#c8ffd6!important}input,textarea{color:#052e12!important;background:#eaffef!important}pre{background:#021207!important}[data-testid="stAlert"] p,[data-testid="stAlert"] span{color:#052e12!important}</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha(text):
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def chain_hash(ts, prev, kind, msg):
    return sha(f"{ts}|{prev}|{kind}|{msg}")


def log(kind, msg):
    chain = st.session_state.chain
    prev = chain[-1]["hash"] if chain else "0" * 64
    ts = now_iso()
    chain.append({"idx": len(chain), "ts": ts, "kind": kind, "msg": str(msg), "prev": prev, "hash": chain_hash(ts, prev, kind, msg)})
    return chain[-1]


def verify_chain(chain):
    prev = "0" * 64
    for i, b in enumerate(chain):
        if b.get("prev") != prev:
            return False, f"Block {i}: Prev-Hash passt nicht."
        if b.get("hash") != chain_hash(b.get("ts", ""), prev, b.get("kind", ""), b.get("msg", "")):
            return False, f"Block {i}: Hash passt nicht zum Inhalt."
        prev = b["hash"]
    return True, f"Kette gueltig: {len(chain)} Bloecke, Kopf {prev[:16]}..."


def init_state():
    s = st.session_state
    s.setdefault("started", time.time())
    s.setdefault("backend_base", BACKEND_DEFAULT)
    s.setdefault("kill", False)
    s.setdefault("chain", [])
    if not s.chain:
        log("GENESIS", "CENTER Session gestartet - Zeithash-Kette initialisiert")
    s.setdefault("api_results", [])
    s.setdefault("last_latency_ms", None)
    s.setdefault("samples", [])
    s.setdefault("entities", [
        {"name": "Thomas", "kategorie": "Person", "rolle": "Vorsitz / Betreiber", "status": "aktiv"},
        {"name": "CENTER", "kategorie": "System", "rolle": "Streamlit Cockpit", "status": "aktiv"},
        {"name": "Aragon Backend", "kategorie": "API", "rolle": "Render Backend", "status": "pruefen"},
        {"name": "Omni-Shooter", "kategorie": "Archiv", "rolle": "HTML/Code-Archiv", "status": "aktiv"},
        {"name": "Rat", "kategorie": "Gremium", "rolle": "Lokale Abstimmung", "status": "lokal"},
        {"name": "Council", "kategorie": "Gremium", "rolle": "Session-Abstimmung", "status": "lokal"},
        {"name": "Vault", "kategorie": "Ablage", "rolle": "Session-Notizen mit Siegel", "status": "lokal"},
        {"name": "Chronik", "kategorie": "Audit", "rolle": "Zeithash-Kette", "status": "aktiv"},
    ])
    s.setdefault("council", [
        {"titel": "CENTER ehrlich statt Fake-Live", "ja": 0, "nein": 0, "enthaltung": 0, "offen": True},
        {"titel": "Zeithash-Kette in Chronik fuehren", "ja": 0, "nein": 0, "enthaltung": 0, "offen": True},
    ])
    s.setdefault("rat_history", [])
    s.setdefault("vault", [])
    s.setdefault("feinde", [])
    s.setdefault("nodes", ["CENTER", "Backend", "GitHub", "Streamlit", "Vault", "Chronik", "Omni-Shooter"])
    s.setdefault("edges", [["CENTER", "Backend"], ["CENTER", "Streamlit"], ["CENTER", "Vault"], ["CENTER", "Chronik"], ["CENTER", "Omni-Shooter"], ["GitHub", "Streamlit"]])


def honest(text):
    st.markdown(f'<div class="honest"><b>EHRLICH:</b> {html.escape(text)}</div>', unsafe_allow_html=True)


def backend_call(method, path, payload=None, timeout=9):
    if st.session_state.kill:
        return {"ok": False, "status": "KILL-SWITCH", "ms": 0, "body": "Backend-Aufrufe in dieser Session blockiert.", "url": path}
    base = st.session_state.backend_base.rstrip("/")
    url = base + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", "User-Agent": "CENTER-Cockpit/24"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(6000).decode("utf-8", "ignore")
            ms = round((time.time() - t0) * 1000)
            st.session_state.last_latency_ms = ms
            return {"ok": 200 <= r.status < 300, "status": r.status, "ms": ms, "body": body, "url": url}
    except urllib.error.HTTPError as e:
        ms = round((time.time() - t0) * 1000)
        st.session_state.last_latency_ms = ms
        return {"ok": False, "status": e.code, "ms": ms, "body": e.read(3000).decode("utf-8", "ignore"), "url": url}
    except Exception as e:
        ms = round((time.time() - t0) * 1000)
        st.session_state.last_latency_ms = ms
        return {"ok": False, "status": "OFFLINE/FEHLER", "ms": ms, "body": f"{type(e).__name__}: {e}", "url": url}


def repo_files(exts=None):
    out = []
    for p in Path(".").rglob("*"):
        if not p.is_file() or ".git" in p.parts or "__pycache__" in p.parts:
            continue
        if exts and p.suffix.lower() not in exts:
            continue
        out.append(p)
    return sorted(out, key=lambda x: str(x).lower())


def csv_bytes(rows, fields):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue().encode("utf-8")


def show_result(res):
    c1, c2, c3 = st.columns(3)
    c1.metric("Status", str(res["status"]))
    c2.metric("Latenz (gemessen)", f"{res['ms']} ms")
    c3.metric("OK", "JA" if res["ok"] else "NEIN")
    st.code(res["url"])
    st.code((res["body"] or "(leer)")[:4000])


init_state()

head = st.session_state.chain[-1]
preview_ts = now_iso()
preview_hash = sha(f"{preview_ts}|{head['hash']}")
st.markdown('<div class="center-header"><div class="t">CENTER :: YGGDRASIL_OS</div><div class="s">25 Punkte - echte lokale Werkzeuge oder ehrlicher Status. Kein Fake-Live.</div></div>', unsafe_allow_html=True)
st.markdown(
    f'<div class="zeithash"><b>ZEITHASH</b> SHA256(Zeitstempel + Prev-Hash + Art + Nachricht)<br>'
    f'Zeit (UTC, Anzeige): <b>{preview_ts}</b><br>Prev-Hash / Kettenkopf: <b>{head["hash"]}</b><br>'
    f'Zeithash-Vorschau: <b>{preview_hash}</b><br>Letzter Block: #{head["idx"]} {html.escape(head["kind"])} - {html.escape(head["msg"])}</div>',
    unsafe_allow_html=True,
)

with st.sidebar:
    st.title("CENTER")
    st.caption("b6_sys-cockpit-quelle - main - app.py")
    st.markdown(f"**Zeithash-Kopf**\n\n`{head['hash'][:24]}...`\n\nBloecke: {len(st.session_state.chain)}")
    if st.button("Zeithash jetzt stempeln"):
        b = log("ZEITHASH", f"Manueller Zeitstempel {now_iso()}")
        st.success(f"Block #{b['idx']} gestempelt: {b['hash'][:16]}...")
        st.rerun()
    st.text_input("Backend-Basis-URL", key="backend_base")
    st.markdown("Kill-Switch: **AKTIV - Backend blockiert**" if st.session_state.kill else "Kill-Switch: aus")
    nav = st.radio("Navigation - 25 Punkte", NAV)
    st.caption("Session-Daten gehen beim Neustart verloren, sofern nicht exportiert.")

st.header(nav)

if nav.startswith("01"):
    honest("Echtes Datei-Archiv aus dem deployten Repo. Kein Schuss, kein Modul-Fake: suchen, lesen, Hash pruefen, herunterladen.")
    files = repo_files({'.html', '.md', '.py', '.json', '.txt', '.toml', '.csv'})
    counts = Counter(p.suffix.lower() or '(ohne)' for p in files)
    c1, c2, c3 = st.columns(3)
    c1.metric("Archivdateien", len(files)); c2.metric("HTML", counts.get('.html', 0)); c3.metric("Python im Repo", counts.get('.py', 0))
    q = st.text_input("Archiv durchsuchen", placeholder="z. B. omni, frontend, README")
    shown = [p for p in files if q.lower() in str(p).lower()] if q else files
    st.dataframe([{"datei": str(p), "bytes": p.stat().st_size, "typ": p.suffix} for p in shown[:300]], use_container_width=True)
    if shown:
        pick = st.selectbox("Datei oeffnen", [str(p) for p in shown])
        p = Path(pick); data = p.read_bytes()
        st.code(f"SHA256: {hashlib.sha256(data).hexdigest()}\nBytes: {len(data)}")
        st.download_button("Datei herunterladen", data, file_name=p.name)
        text = data[:200000].decode('utf-8', 'ignore')
        if p.suffix.lower() == '.html' and st.checkbox("HTML rendern (sandboxed Anzeige)"):
            components.html(text, height=620, scrolling=True)
        else:
            st.code(text[:12000], language='html' if p.suffix == '.html' else 'text')

elif nav.startswith("02"):
    honest("Lokale Abstimmung in dieser Session. Keine Fernsteuerung, keine gespeicherte Rechtswirkung.")
    proposal = st.text_input("Antrag des Rates", "CENTER 25 Punkte ehrlich betreiben")
    votes = [st.selectbox(member, ["Ja", "Nein", "Enthaltung", "Abwesend"], key=f"rat_{i}") for i, member in enumerate(RAT)]
    tally = Counter(votes); present = len(RAT) - tally.get("Abwesend", 0)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Ja", tally.get("Ja", 0)); c2.metric("Nein", tally.get("Nein", 0)); c3.metric("Enthaltung", tally.get("Enthaltung", 0)); c4.metric("Anwesend / Quorum 4", f"{present}/6")
    result = "ANGENOMMEN" if present >= 4 and tally.get("Ja", 0) > tally.get("Nein", 0) else "NICHT ANGENOMMEN / KEIN QUORUM"
    st.subheader(result)
    if st.button("Ratsergebnis in Chronik protokollieren"):
        st.session_state.rat_history.append({"ts": now_iso(), "antrag": proposal, "ergebnis": result, **dict(tally)})
        log("RAT", f"{proposal} -> {result} {dict(tally)}"); st.rerun()
    if st.session_state.rat_history:
        st.dataframe(st.session_state.rat_history, use_container_width=True)

elif nav.startswith("03"):
    honest("Statuspruefung per echtem HTTP-Request ans Backend. Kein direkter Neuro-Core-Zugriff aus Streamlit behauptet.")
    st.code(st.session_state.backend_base + "/health")
    if st.button("Neuro-Core / Backend-Health jetzt pruefen"):
        res = backend_call("GET", "/health"); st.session_state.api_results = [res]; log("NEURO-CORE", f"Health {res['status']} {res['ms']}ms")
    if st.session_state.api_results:
        show_result(st.session_state.api_results[-1])
    else:
        st.info("Noch nicht in dieser Session geprueft - deshalb kein Status behauptet.")

elif nav.startswith("04"):
    honest("Lokale Hash- und Sequenzpruefung. Kein RCE-Test, kein Angriff.")
    seq_raw = st.text_area("DNA-Sequenz oder Text eingeben", "ACGTACGTACGT")
    expected = st.text_input("Erwarteter SHA256-Hash (optional)").strip().lower()
    seq = re.sub(r"\s+", "", seq_raw).upper()
    is_dna = bool(seq) and set(seq) <= set("ACGTN")
    digest = sha(seq_raw)
    c1, c2, c3 = st.columns(3)
    c1.metric("Zeichen", len(seq)); c2.metric("DNA ACGTN", "JA" if is_dna else "NEIN")
    c3.metric("GC-Anteil", f"{(seq.count('G')+seq.count('C'))/len(seq)*100:.1f}%" if seq else "-")
    st.code(f"SHA256(Eingabe exakt): {digest}\nSHA256(normalisiert): {sha(seq)}")
    if expected:
        if expected in (digest, sha(seq)):
            st.success("Hash stimmt ueberein.")
        else:
            st.error("Hash stimmt NICHT ueberein.")
    if is_dna:
        comp = seq.translate(str.maketrans("ACGTN", "TGCAN"))
        st.code(f"Komplement: {comp}\nReverse-Komplement: {comp[::-1]}")
    up = st.file_uploader("Oder Datei hashen")
    if up is not None:
        data = up.getvalue(); st.code(f"{up.name}: {len(data)} Bytes\nSHA256: {hashlib.sha256(data).hexdigest()}")

elif nav.startswith("05"):
    honest("Echter Farbwerkzeug-Kern: Palette deterministisch aus Basisfarbe/Seed berechnen und als CSS exportieren.")
    base = st.color_picker("Basisfarbe", "#00ff41")
    seed = st.text_input("Seed (verschiebt Farbton deterministisch)", "CENTER")
    n = st.slider("Anzahl Farben", 3, 12, 7)
    r, g, b = [int(base[i:i+2], 16) / 255 for i in (1, 3, 5)]
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    offset = int(sha(seed)[:4], 16) / 65535 * 0.25
    palette = []
    cols = st.columns(min(n, 6))
    for i in range(n):
        rr, gg, bb = colorsys.hsv_to_rgb((h + offset + i / n) % 1, max(.35, s), max(.45, v))
        hx = '#%02x%02x%02x' % (int(rr*255), int(gg*255), int(bb*255))
        lum = .2126*rr + .7152*gg + .0722*bb
        palette.append(hx)
        with cols[i % len(cols)]:
            st.markdown(f'<div class="swatch" style="background:{hx};color:{"#000" if lum>.55 else "#fff"}">{hx}<br>RGB {int(rr*255)},{int(gg*255)},{int(bb*255)}</div>', unsafe_allow_html=True)
    css = ":root{\n" + "\n".join(f"  --center-{i+1}:{c};" for i, c in enumerate(palette)) + "\n}"
    st.code(css, language="css"); st.download_button("Palette als CSS", css, file_name="colorsphere.css")

elif nav.startswith("06"):
    honest("Echter zellulaerer Automat, lokal berechnet. Regel 30: links XOR (mitte OR rechts).")
    width = st.slider("Breite", 21, 121, 61, step=2); steps = st.slider("Schritte", 5, 80, 32)
    mode = st.radio("Start", ["Einzelzelle Mitte", "Aus Text-Hash", "Eigene Bits"])
    if mode == "Einzelzelle Mitte":
        row = [0]*width; row[width//2] = 1
    elif mode == "Aus Text-Hash":
        bits = bin(int(sha(st.text_input("Seed-Text", "YGGDRASIL"))[:16], 16))[2:].zfill(64)
        row = [int(bits[i % len(bits)]) for i in range(width)]
    else:
        custom = st.text_input("Bits (0/1)", "0"*(width//2)+"1"+"0"*(width//2))
        bits = re.sub(r"[^01]", "", custom) or "1"
        row = [int(bits[i % len(bits)]) for i in range(width)]
    rows = [row[:]]
    for _ in range(steps-1):
        prev = rows[-1]
        rows.append([prev[(i-1) % width] ^ (prev[i] | prev[(i+1) % width]) for i in range(width)])
    art = "\n".join(''.join('#' if c else '.' for c in r) for r in rows)
    st.code(art)
    center_bits = ''.join(str(r[width//2]) for r in rows)
    c1, c2 = st.columns(2); c1.metric("Aktive Zellen", sum(sum(r) for r in rows)); c2.metric("Mittelspalte", center_bits[:40]+"...")
    st.download_button("Rule-30-Ausgabe TXT", art, file_name="rule30.txt")

elif nav.startswith("07"):
    st.markdown('<div class="theater">THEATER - KEIN eBPF - KEIN KERNEL-ZUGRIFF - NUR SIMULATION</div>', unsafe_allow_html=True)
    honest("Streamlit Cloud laedt keine eBPF-Programme. Hier wird nur eine deterministische Syscall-Tabelle zur Anschauung erzeugt.")
    cmd = st.text_input("Simulierter Befehl (wird NICHT ausgefuehrt)", "ls /")
    seed = int(sha(cmd)[:8], 16)
    calls = ["openat", "read", "write", "mmap", "close", "execve", "socket", "connect", "fstat", "ioctl"]
    rows = [{"nr": i+1, "syscall_simuliert": calls[(seed+i*7) % len(calls)], "dauer_us_simuliert": (seed >> (i % 16)) % 900 + 12, "echt": "NEIN - Theater"} for i in range(14)]
    st.dataframe(rows, use_container_width=True)

elif nav.startswith("08"):
    honest("Link-Werkzeug statt Fake-Browser: viele Seiten verbieten Einbettung (X-Frame-Options), deshalb ehrlich als Link oeffnen.")
    links = [("GitHub Repo CENTER", REPO_URL), ("Backend /health", st.session_state.backend_base.rstrip('/')+'/health'), ("Backend Docs", st.session_state.backend_base.rstrip('/')+'/docs'), ("Streamlit Cloud", "https://share.streamlit.io"), ("Streamlit Doku", "https://docs.streamlit.io")]
    for label, url in links:
        st.link_button(label, url)
    custom = st.text_input("Eigene URL", "https://")
    if re.match(r"^https://[^\s]+\.[^\s]+$", custom):
        st.link_button("Eigene URL oeffnen", custom); st.code(f"URL-SHA256: {sha(custom)}")
    elif custom not in ("", "https://"):
        st.error("Bitte gueltige https-URL eingeben.")

elif nav.startswith("09"):
    honest("Jeder Status ist ein echter Request mit gemessener Latenz. Fehler werden als Fehler gezeigt.")
    st.code(st.session_state.backend_base)
    paths = st.multiselect("Endpunkte", ["/health", "/", "/docs", "/openapi.json", "/api/status"], default=["/health", "/", "/openapi.json"])
    if st.button("Alle gewaehlten Endpunkte pruefen"):
        st.session_state.api_results = [backend_call("GET", p) for p in paths]
        log("API-STATUS", ", ".join(f"{p}={r['status']}/{r['ms']}ms" for p, r in zip(paths, st.session_state.api_results)))
    if st.session_state.api_results:
        st.dataframe([{k: r[k] for k in ("url", "status", "ms", "ok")} for r in st.session_state.api_results], use_container_width=True)
        for r in st.session_state.api_results:
            with st.expander(str(r["url"])):
                st.code((r["body"] or "(leer)")[:3000])

elif nav.startswith("10"):
    honest("Echter lokaler Graph-Editor (Session) mit Graphviz-Rendering und DOT-Export.")
    with st.form("node_form"):
        new_node = st.text_input("Neuer Knoten")
        if st.form_submit_button("Knoten hinzufuegen") and new_node.strip() and new_node.strip() not in st.session_state.nodes:
            st.session_state.nodes.append(new_node.strip()); log("GRAPH", f"Knoten {new_node.strip()}"); st.rerun()
    if len(st.session_state.nodes) >= 2:
        a = st.selectbox("Von", st.session_state.nodes); b = st.selectbox("Nach", st.session_state.nodes, index=1)
        if st.button("Kante hinzufuegen") and [a, b] not in st.session_state.edges:
            st.session_state.edges.append([a, b]); log("GRAPH", f"Kante {a}->{b}"); st.rerun()
    def q(x):
        return '"' + str(x).replace('"', "'") + '"'
    dot = "digraph CENTER { rankdir=LR; node [shape=box, style=filled, fillcolor=\"#041007\", fontcolor=\"#00ff41\", color=\"#00ff41\"]; " + " ".join(f"{q(x)};" for x in st.session_state.nodes) + " " + " ".join(f"{q(a)} -> {q(b)};" for a, b in st.session_state.edges) + " }"
    st.graphviz_chart(dot); st.code(dot); st.download_button("Graph DOT", dot, file_name="center-graph.dot")

elif nav.startswith("11"):
    honest("Lokales Register in der Session. Startliste ist Inventar, keine externe Datenbank.")
    q = st.text_input("Entitaeten suchen")
    rows = [e for e in st.session_state.entities if q.lower() in json.dumps(e).lower()]
    st.dataframe(rows, use_container_width=True)
    with st.form("entity_form"):
        name = st.text_input("Name"); kat = st.text_input("Kategorie", "System"); rolle = st.text_input("Rolle")
        status = st.selectbox("Status", ["aktiv", "lokal", "pruefen", "archiv"])
        if st.form_submit_button("Entitaet hinzufuegen") and name.strip():
            st.session_state.entities.append({"name": name.strip(), "kategorie": kat, "rolle": rolle, "status": status}); log("ENTITAET", name.strip()); st.rerun()
    st.download_button("Entitaeten CSV", csv_bytes(st.session_state.entities, ["name", "kategorie", "rolle", "status"]), file_name="entitaeten.csv")
    up = st.file_uploader("Entitaeten CSV importieren (name,kategorie,rolle,status)", type=["csv"])
    if up is not None and st.button("CSV-Import uebernehmen"):
        imported = list(csv.DictReader(io.StringIO(up.getvalue().decode('utf-8', 'ignore'))))
        st.session_state.entities.extend({k: r.get(k, "") for k in ("name", "kategorie", "rolle", "status")} for r in imported if r.get("name"))
        log("ENTITAET-IMPORT", f"{len(imported)} Zeilen"); st.rerun()

elif nav.startswith("12"):
    lss = Path("core/lss_book.py")
    honest(f"Codex liest echte Repo-Dateien. core/lss_book.py vorhanden: {'JA' if lss.exists() else 'NEIN'} - wird nicht erfunden.")
    docs = repo_files({'.md', '.txt'})
    q = st.text_input("Codex-Volltextsuche in MD/TXT")
    hits = []
    for p in docs:
        try:
            text = p.read_text(encoding='utf-8', errors='ignore')
        except Exception:
            continue
        if not q or q.lower() in text.lower() or q.lower() in str(p).lower():
            hits.append(str(p))
    st.write(f"Treffer/Dateien: {len(hits)} von {len(docs)}")
    if hits:
        pick = st.selectbox("Codex-Datei", hits)
        st.markdown(Path(pick).read_text(encoding='utf-8', errors='ignore')[:20000])

elif nav.startswith("13"):
    honest("Session-Vault mit SHA256-Siegel. KEINE Verschluesselung, KEIN sicherer Tresor, keine Passwoerter ablegen. Export enthaelt nur Siegel.")
    with st.form("vault_form"):
        title = st.text_input("Titel"); content = st.text_area("Inhalt (Session)")
        if st.form_submit_button("Versiegelt ablegen") and title.strip():
            ts = now_iso(); seal = sha(f"{title}|{content}|{ts}")
            st.session_state.vault.append({"titel": title.strip(), "inhalt": content, "ts": ts, "siegel": seal})
            log("VAULT", f"{title.strip()} Siegel {seal[:12]}"); st.rerun()
    for i, e in enumerate(st.session_state.vault):
        with st.expander(f"{e['titel']} - {e['ts']} - Siegel {e['siegel'][:16]}..."):
            if st.checkbox("Inhalt anzeigen", key=f"vault_show_{i}"):
                st.write(e["inhalt"]); st.code(e["siegel"])
            if st.button("Eintrag loeschen", key=f"vault_del_{i}"):
                st.session_state.vault.pop(i); log("VAULT-DELETE", e["titel"]); st.rerun()
    seals = [{k: e[k] for k in ("titel", "ts", "siegel")} for e in st.session_state.vault]
    st.download_button("Vault-Siegel JSON (ohne Inhalte)", json.dumps(seals, indent=2), file_name="vault-siegel.json")

elif nav.startswith("14"):
    honest("Echter Prompt-Generator. Optionaler Backend-Call zeigt die echte Antwort oder den echten Fehler - kein simuliertes DeepSeek.")
    goal = st.text_area("Ziel", "Analysiere dieses System und nenne konkrete naechste Schritte.")
    context = st.text_area("Kontext", "CENTER Cockpit, 25 Punkte, ehrlicher Status statt Fake-Live.")
    depth = st.select_slider("Tiefe", ["kurz", "mittel", "tief", "forensisch"], value="tief")
    fmt = st.selectbox("Ausgabeformat", ["Checkliste", "Tabelle", "Entscheidungsvorlage", "Code-Plan"])
    prompt = (f"Du bist ein praeziser Analyse-Booster. Tiefe: {depth}. Format: {fmt}.\n\n"
              f"ZIEL:\n{goal}\n\nKONTEXT:\n{context}\n\nREGELN:\n1. Trenne Fakt, Annahme und offene Frage.\n"
              "2. Keine erfundenen Zahlen, Links oder Live-Status.\n3. Nenne Risiken und Verifikation.\n"
              "4. Ende mit: NAECHSTER SCHRITT (genau einer).")
    st.code(prompt); st.code(f"Prompt-SHA256: {sha(prompt)}")
    st.download_button("Booster-Prompt TXT", prompt, file_name="deepseek-booster-prompt.txt")
    if st.button("Optional ans Backend senden (POST /api/chat)"):
        res = backend_call("POST", "/api/chat", {"message": prompt}, timeout=25); show_result(res); log("DEEPSEEK-BOOSTER", f"Backend {res['status']}")

elif nav.startswith("15"):
    honest("Session-Abstimmung ohne Identitaetspruefung. Ergebnis gilt nur hier und wird in der Chronik verkettet.")
    with st.form("council_form"):
        title = st.text_input("Neuer Council-Antrag")
        if st.form_submit_button("Antrag stellen") and title.strip():
            st.session_state.council.append({"titel": title.strip(), "ja": 0, "nein": 0, "enthaltung": 0, "offen": True}); log("COUNCIL-ANTRAG", title.strip()); st.rerun()
    for i, p in enumerate(st.session_state.council):
        st.subheader(p["titel"] + (" (offen)" if p["offen"] else " (geschlossen)"))
        c1, c2, c3 = st.columns(3); c1.metric("Ja", p["ja"]); c2.metric("Nein", p["nein"]); c3.metric("Enthaltung", p["enthaltung"])
        if p["offen"]:
            b1, b2, b3, b4 = st.columns(4)
            if b1.button("Ja", key=f"c_ja_{i}"):
                p["ja"] += 1; log("COUNCIL", f"{p['titel']} JA"); st.rerun()
            if b2.button("Nein", key=f"c_nein_{i}"):
                p["nein"] += 1; log("COUNCIL", f"{p['titel']} NEIN"); st.rerun()
            if b3.button("Enthaltung", key=f"c_ent_{i}"):
                p["enthaltung"] += 1; log("COUNCIL", f"{p['titel']} ENTHALTUNG"); st.rerun()
            if b4.button("Schliessen", key=f"c_close_{i}"):
                p["offen"] = False; log("COUNCIL-CLOSE", p["titel"]); st.rerun()

elif nav.startswith("16"):
    honest("WORM hier = append-only Zeithash-Kette in der Session mit echter Nachrechnung. Kein externer WORM-Speicher behauptet.")
    ok, msg = verify_chain(st.session_state.chain)
    if ok:
        st.success(msg)
    else:
        st.error(msg)
    st.dataframe(st.session_state.chain, use_container_width=True)
    if st.button("Manipulationstest auf Kopie (Original bleibt unveraendert)"):
        import copy
        test = copy.deepcopy(st.session_state.chain)
        if len(test) > 1:
            test[1]["msg"] += " MANIPULIERT"
        tok, tmsg = verify_chain(test)
        if not tok:
            st.error(f"Erwartet fehlgeschlagen: {tmsg}")
        else:
            st.warning("Testkette zu kurz.")
    st.download_button("Audit-Kette JSON", json.dumps(st.session_state.chain, indent=2), file_name="worm-audit-kette.json")

elif nav.startswith("17"):
    honest("Jeder Eintrag: Zeitstempel + Prev-Hash -> SHA256. Reihenfolge ist nachrechenbar (siehe WORM-Audit).")
    kinds = sorted({b["kind"] for b in st.session_state.chain})
    filt = st.multiselect("Art filtern", kinds, default=kinds)
    rows = [b for b in st.session_state.chain if b["kind"] in filt]
    st.dataframe(rows, use_container_width=True)
    note = st.text_input("Chronik-Notiz hinzufuegen")
    if st.button("Notiz mit Zeithash stempeln") and note.strip():
        log("NOTIZ", note.strip()); st.rerun()
    st.download_button("Chronik CSV", csv_bytes(st.session_state.chain, ["idx", "ts", "kind", "msg", "prev", "hash"]), file_name="chronik.csv")
    st.download_button("Chronik JSON", json.dumps(st.session_state.chain, indent=2), file_name="chronik.json")

elif nav.startswith("18"):
    honest("Nur lokales Register in der Session. Es wird nichts gesendet, nichts angegriffen, keine E-Mail ausgeloest.")
    with st.form("feind_form"):
        name = st.text_input("Name / Bezeichnung"); grund = st.text_area("Grund / Beobachtung")
        risiko = st.select_slider("Risiko (Einschaetzung)", ["niedrig", "mittel", "hoch", "kritisch"], value="mittel")
        status = st.selectbox("Status", ["beobachten", "klaeren", "geschlossen"])
        if st.form_submit_button("Lokal eintragen") and name.strip():
            st.session_state.feinde.append({"name": name.strip(), "grund": grund, "risiko": risiko, "status": status, "ts": now_iso()})
            log("FEINDREGISTER", f"Lokal eingetragen: {name.strip()}"); st.rerun()
    q = st.text_input("Register suchen")
    rows = [f for f in st.session_state.feinde if q.lower() in json.dumps(f).lower()]
    st.dataframe(rows, use_container_width=True)
    if st.session_state.feinde:
        pick = st.selectbox("Eintrag loeschen", [f["name"] for f in st.session_state.feinde])
        if st.button("Gewaehlen Eintrag loeschen"):
            st.session_state.feinde = [f for f in st.session_state.feinde if f["name"] != pick]; log("FEINDREGISTER-DELETE", pick); st.rerun()
    st.download_button("Feindregister CSV (lokal)", csv_bytes(st.session_state.feinde, ["name", "grund", "risiko", "status", "ts"]), file_name="feindregister-lokal.csv")

elif nav.startswith("19"):
    honest("79 Python / 41 JavaScript = System-Inventar-Vorgabe (Thomas), KEINE Live-Messung. Darunter echte Repo-Zaehlung und echte Session-Werte.")
    c1, c2 = st.columns(2); c1.metric("Python-Module (Inventar)", 79); c2.metric("JavaScript-Module (Inventar)", 41)
    files = repo_files()
    counts = Counter(p.suffix.lower() for p in files)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Repo-Dateien (Scan)", len(files)); c2.metric(".py im Repo (Scan)", counts.get('.py', 0))
    c3.metric(".js/.jsx/.ts im Repo", counts.get('.js', 0)+counts.get('.jsx', 0)+counts.get('.ts', 0)+counts.get('.tsx', 0))
    c4.metric(".html im Repo", counts.get('.html', 0))
    uptime = int(time.time() - st.session_state.started)
    c1, c2, c3 = st.columns(3)
    c1.metric("Session-Uptime", f"{uptime} s"); c2.metric("Zeithash-Bloecke", len(st.session_state.chain))
    c3.metric("Letzte Backend-Latenz", f"{st.session_state.last_latency_ms} ms" if st.session_state.last_latency_ms is not None else "nicht gemessen")
    if st.button("Messpunkt aufnehmen"):
        st.session_state.samples.append({"ts": now_iso(), "uptime_s": uptime, "bloecke": len(st.session_state.chain), "latenz_ms": st.session_state.last_latency_ms or 0})
        log("METRIK", f"Uptime {uptime}s Bloecke {len(st.session_state.chain)}")
    if st.session_state.samples:
        st.dataframe(st.session_state.samples, use_container_width=True)
        st.line_chart(st.session_state.samples, x="ts", y=["uptime_s", "bloecke", "latenz_ms"])

elif nav.startswith("20"):
    honest("Verifizierte Peers aus dieser App: 0. Kein Swarm verbunden, solange kein Backend Peers meldet.")
    c1, c2 = st.columns(2); c1.metric("Verifizierte Peers", 0); c2.metric("Swarm-Status", "NICHT VERBUNDEN")
    st.graphviz_chart('digraph { rankdir=LR; "CENTER (diese App)" -> "Backend (HTTP)"; "CENTER (diese App)" -> "Peers: 0 verifiziert" [style=dashed, label="keine Verbindung"]; }')
    if st.button("Backend fragen, ob es Peers meldet (/health)"):
        res = backend_call("GET", "/health"); show_result(res); log("PEER-SWARM", f"Health {res['status']} - keine Peer-Liste behauptet")

elif nav.startswith("21"):
    honest("Wirkt nur in dieser Session: blockiert Backend-Aufrufe dieser App. Kein systemweiter Not-Aus.")
    st.metric("Kill-Switch", "AKTIV" if st.session_state.kill else "AUS")
    confirm = st.checkbox("Ich bestaetige die Umschaltung")
    if not st.session_state.kill and st.button("KILL-SWITCH AKTIVIEREN", disabled=not confirm):
        st.session_state.kill = True; log("KILL-SWITCH", "Aktiviert - Backend-Aufrufe blockiert"); st.rerun()
    if st.session_state.kill and st.button("Kill-Switch deaktivieren", disabled=not confirm):
        st.session_state.kill = False; log("KILL-SWITCH", "Deaktiviert"); st.rerun()

elif nav.startswith("22"):
    honest("Export der Session. Vault-Inhalte werden bewusst NICHT exportiert, nur ihre Siegel.")
    export = {
        "exportiert": now_iso(), "nav_punkte": NAV, "backend": st.session_state.backend_base,
        "kill_switch": st.session_state.kill, "zeithash_kette": st.session_state.chain,
        "entitaeten": st.session_state.entities, "council": st.session_state.council,
        "rat": st.session_state.rat_history, "feindregister_lokal": st.session_state.feinde,
        "vault_siegel": [{k: e[k] for k in ("titel", "ts", "siegel")} for e in st.session_state.vault],
        "metriken_inventar": {"python": 79, "javascript": 41, "quelle": "Inventar-Vorgabe, keine Live-Messung"},
    }
    data = json.dumps(export, indent=2, ensure_ascii=False)
    st.code(f"Export-SHA256: {sha(data)}\nBytes: {len(data.encode())}")
    st.download_button("CENTER Export JSON", data, file_name="center-export.json")
    st.download_button("Chronik CSV", csv_bytes(st.session_state.chain, ["idx", "ts", "kind", "msg", "prev", "hash"]), file_name="chronik.csv")
    st.download_button("Entitaeten CSV", csv_bytes(st.session_state.entities, ["name", "kategorie", "rolle", "status"]), file_name="entitaeten.csv")
    with st.expander("Export-Vorschau"):
        st.code(data[:8000], language="json")

elif nav.startswith("23"):
    honest("Matrix der 25 Punkte: Was ist Werkzeug, was Status, was Theater - und wo Daten leben.")
    matrix = [
        ("01 Omni-Shooter Archiv", "Werkzeug", "Repo-Dateien", "Repo"),
        ("02 Rat Abstimmung", "Werkzeug", "Eingabe", "Session"),
        ("03 Neuro-Core Status", "Status", "HTTP /health", "keine"),
        ("04 DNA Hash-Check", "Werkzeug", "Eingabe/Datei", "keine"),
        ("05 ColorSphere", "Werkzeug", "Farbe/Seed", "Export CSS"),
        ("06 Rule 30", "Werkzeug", "Berechnung", "Export TXT"),
        ("07 eBPF Theater", "Theater", "Simulation", "keine"),
        ("08 Browser-Links", "Werkzeug", "URLs", "keine"),
        ("09 API-Status", "Status", "HTTP-Requests", "Session"),
        ("10 Graph", "Werkzeug", "Eingabe", "Session/DOT"),
        ("11 Entitaeten", "Werkzeug", "Register/CSV", "Session/CSV"),
        ("12 Codex", "Werkzeug", "Repo MD/TXT", "Repo"),
        ("13 Vault", "Werkzeug", "Notizen+Siegel", "Session"),
        ("14 DeepSeek Booster", "Werkzeug", "Prompt-Generator", "Export/Backend optional"),
        ("15 Council Abstimmung", "Werkzeug", "Eingabe", "Session"),
        ("16 WORM-Audit", "Werkzeug", "Zeithash-Kette", "Session/JSON"),
        ("17 Chronik", "Werkzeug", "Zeithash-Kette", "Session/CSV"),
        ("18 Feindregister", "Werkzeug lokal", "Eingabe", "Session/CSV"),
        ("19 Live-Metriken 79/41", "Status ehrlich", "Inventar+Scan+Session", "Session"),
        ("20 Peer-Swarm Status", "Status", "0 verifiziert", "keine"),
        ("21 Kill-Switch", "Werkzeug", "Session-Flag", "Session"),
        ("22 Export", "Werkzeug", "Session", "JSON/CSV"),
        ("23 Architektur-Matrix", "Status", "Diese Tabelle", "keine"), ("24 Notebook-Register 133/118", "Status live", "Vercel JSON notebook/drive/normen", "Session/Zeithash"), ("25 Gemini API", "Status live / ehrlich fehlend", "GOOGLE_API_KEY Secrets/Env", "Session/Zeithash"), ("25 Gemini API", "Status live / ehrlich fehlend", "GOOGLE_API_KEY Secrets/Env", "Session/Zeithash"),
    ]
    st.dataframe([{"punkt": a, "typ": b, "quelle": c, "persistenz": d} for a, b, c, d in matrix], use_container_width=True)
    st.code("flowchart LR\n  U[Thomas] --> C[CENTER Streamlit 25 Punkte]\n  C --> R[Repo-Archiv/Codex]\n  C --> S[Session: Rat/Council/Vault/Register]\n  C --> Z[Zeithash-Kette Chronik/WORM]\n  C -. HTTP Status .-> B[Backend Render]\n  C -. 0 Peers .-> P[Peer-Swarm nicht verbunden]; C -. API Live JSON .-> V[Vercel Bibliothek notebook/drive/normen]", language="text")  C -. API Live JSON .-> V[Vercel Bibliothek notebook/drive/normen]", language="text")
    st.download_button("Matrix CSV", csv_bytes([{"punkt": a, "typ": b, "quelle": c, "persistenz": d} for a, b, c, d in matrix], ["punkt", "typ", "quelle", "persistenz"]), file_name="architektur-matrix.csv")

# Punkt 24 Notebook-Register und Fusszeile folgen unte
elif nav.startswith("24"):
    honest("Notebook-Register Aggregate 133/118 live von Vercel (notebook/drive/normen JSON). Nur Aggregate: keine privaten Links, keine UUIDs, keine Dateititel, keine Falldetails. Parallel-Fetch, Timeout 6 s, Session-Cache bis Neuabruf.")
    ENDPUNKTE = [
        ("notebook", "bibliothek/notebook-register-aggregate.json"),
        ("drive", "bibliothek/drive-index.json"),
        ("normen", "bibliothek/normen.json"),
    ]

    def _fetch(eintrag):
        name, pfad = eintrag
        url = "https://black-six-matrix.vercel.app/" + pfad
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "CENTER-Cockpit/24 Notebook-Register"})
            with urllib.request.urlopen(req, timeout=6) as r:
                roh = r.read()
                status = r.status
            return {"name": name, "pfad": pfad, "status": status, "ms": round((time.time() - t0) * 1000),
                    "bytes": len(roh), "sha256": hashlib.sha256(roh).hexdigest(),
                    "daten": json.loads(roh.decode("utf-8", "replace")), "fehler": ""}
        except Exception as e:
            return {"name": name, "pfad": pfad, "status": "FEHLER", "ms": round((time.time() - t0) * 1000),
                    "bytes": 0, "sha256": "", "daten": None, "fehler": f"{type(e).__name__}: {e}"[:160]}

    def _auswerten(ergebnisse):
        per_name = {e["name"]: e for e in ergebnisse}
        nb = per_name.get("notebook", {}).get("daten") or {}
        drive = per_name.get("drive", {}).get("daten") or {}
        normen = per_name.get("normen", {}).get("daten") or []
        agg = nb.get("aggregate", {}) if isinstance(nb, dict) else {}
        kontext = nb.get("kontext", {}) if isinstance(nb, dict) else {}
        dagg = drive.get("aggregate", {}) if isinstance(drive, dict) else {}
        register = agg.get("register_eintraege")
        umbenannt = agg.get("umbenannt_gesamt")
        normen_anzahl = len(normen) if isinstance(normen, list) else None
        checks = [
            ("Register Soll 133", register, 133),
            ("Umbenannt Soll 118", umbenannt, 118),
            ("Zonen-Summe = Register", nb.get("zonen_summe") if isinstance(nb, dict) else None, register),
            ("Normen = Kontext", normen_anzahl, kontext.get("normen")),
            ("Drive-Dateien = Kontext", dagg.get("dateien"), kontext.get("drive_dateien")),
        ]
        drift = 0
        fehlend = 0
        check_rows = []
        for label, ist, soll in checks:
            if isinstance(ist, int) and isinstance(soll, int):
                diff = ist - soll
                drift += abs(diff)
            else:
                diff = None
                fehlend += 1
            check_rows.append({"pruefung": label, "ist": ist, "soll": soll, "diff": diff})
        fehler_endpunkte = [e["name"] for e in ergebnisse if e["status"] != 200]
        if fehler_endpunkte or fehlend:
            ampel = "ROT"
        elif drift == 0:
            ampel = "GRUEN"
        elif drift <= 5:
            ampel = "GELB"
        else:
            ampel = "ROT"
        rechtsgebiete = Counter(n.get("rechtsgebiet", "?") for n in normen if isinstance(n, dict)) if isinstance(normen, list) else Counter()
        return {
            "register": register, "umbenannt": umbenannt,
            "luecken": agg.get("luecken_ohne_eintrag", []),
            "zonen": nb.get("zonen", {}) if isinstance(nb, dict) else {},
            "zonen_summe": nb.get("zonen_summe") if isinstance(nb, dict) else None,
            "stand": nb.get("stand") if isinstance(nb, dict) else None,
            "kontext": kontext,
            "drive": dagg,
            "drive_typen": drive.get("haeufigste_typen", []) if isinstance(drive, dict) else [],
            "normen_anzahl": normen_anzahl,
            "rechtsgebiete": [{"rechtsgebiet": k, "anzahl": v} for k, v in rechtsgebiete.most_common()],
            "checks": check_rows, "drift": drift, "ampel": ampel,
            "fehler_endpunkte": fehler_endpunkte,
        }

    def _abrufen():
        from concurrent.futures import ThreadPoolExecutor
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=3) as pool:
            ergebnisse = list(pool.map(_fetch, ENDPUNKTE))
        gesamt_ms = round((time.time() - t0) * 1000)
        auswertung = _auswerten(ergebnisse)
        status_text = ", ".join(f"{e['name']}={e['status']}/{e['ms']}ms" for e in ergebnisse)
        block = log("NOTEBOOK-REGISTER",
                    f"133/118 live={auswertung['register']}/{auswertung['umbenannt']} drift={auswertung['drift']} "
                    f"ampel={auswertung['ampel']} status={status_text} gesamt={gesamt_ms}ms "
                    f"sha_notebook={ergebnisse[0]['sha256'][:16]}")
        st.session_state["notebook_live"] = {
            "zeit": now_iso(), "gesamt_ms": gesamt_ms, "ergebnisse": ergebnisse,
            "auswertung": auswertung, "zeithash": block["hash"], "block_idx": block["idx"],
        }

    if "notebook_live" not in st.session_state:
        with st.spinner("API Live: notebook/drive/normen parallel abrufen ..."):
            _abrufen()
    if st.button("API Live neu abrufen (notebook/drive/normen, parallel)"):
        with st.spinner("API Live: notebook/drive/normen parallel abrufen ..."):
            _abrufen()
        st.rerun()

    live = st.session_state["notebook_live"]
    a = live["auswertung"]
    ampel_symbol = {"GRUEN": "🟢", "GELB": "🟡", "ROT": "🔴"}.get(a["ampel"], "⚪")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Register-Eintraege (Soll 133)", a["register"] if a["register"] is not None else "FEHLT",
              delta=(a["register"] - 133) if isinstance(a["register"], int) else None)
    c2.metric("Umbenannt (Soll 118)", a["umbenannt"] if a["umbenannt"] is not None else "FEHLT",
              delta=(a["umbenannt"] - 118) if isinstance(a["umbenannt"], int) else None)
    c3.metric("Luecken ohne Eintrag", ", ".join(str(x) for x in a["luecken"]) or "keine")
    c4.metric("Drift-Ampel", f"{ampel_symbol} {a['ampel']}", delta=f"Drift {a['drift']}", delta_color="off")
    st.caption(f"Stand Aggregate: {a['stand']} - Abruf (UTC): {live['zeit']} - Gesamtlatenz parallel: {live['gesamt_ms']} ms")
    if a["ampel"] == "GRUEN":
        st.success("Drift 0: Live-Aggregate stimmen mit Soll 133/118, Zonen-Summe, Normen- und Drive-Kontext ueberein.")
    elif a["ampel"] == "GELB":
        st.warning(f"Kleine Drift {a['drift']}: Live-Werte weichen leicht vom Soll/Kontext ab - Checks unten pruefen.")
    else:
        st.error(f"Drift-Ampel ROT: Drift {a['drift']}, Fehler-Endpunkte: {a['fehler_endpunkte'] or 'keine'} - Checks unten pruefen.")

    st.subheader("Status / Latenz / Zeithash")
    st.dataframe([{"endpunkt": e["name"], "pfad": e["pfad"], "status": e["status"], "latenz_ms": e["ms"],
                   "bytes": e["bytes"], "sha256_kurz": e["sha256"][:16], "fehler": e["fehler"]}
                  for e in live["ergebnisse"]], use_container_width=True)
    st.code(f"Zeithash-Block: #{live['block_idx']}\nZeithash: {live['zeithash']}\nKettenkopf jetzt: {st.session_state.chain[-1]['hash']}")
    st.dataframe(a["checks"], use_container_width=True)

    st.subheader("Zonen Z1-Z6 (Aggregate)")
    if a["zonen"]:
        st.dataframe([{"zone": k, "eintraege": v} for k, v in a["zonen"].items()], use_container_width=True)
        st.caption(f"Zonen-Summe live: {a['zonen_summe']} (Register: {a['register']})")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Drive-Dateien", a["drive"].get("dateien", "FEHLT"))
    c2.metric("Drive-Gesamtgroesse GB", a["drive"].get("gesamtgroesse_gb", "FEHLT"))
    c3.metric("Drive-Ordner", a["drive"].get("ordner", "FEHLT"))
    c4.metric("Normen live", a["normen_anzahl"] if a["normen_anzahl"] is not None else "FEHLT")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Quellen (Kontext)", a["kontext"].get("quellen", "-"))
    c2.metric("Tests Python (Kontext)", a["kontext"].get("tests_python", "-"))
    c3.metric("Tests JS (Kontext)", a["kontext"].get("tests_js", "-"))
    c4.metric("Drive-Duplikate", a["drive"].get("duplikate", "-"))
    if a["drive_typen"]:
        st.subheader("Drive: haeufigste Typen (Aggregate)")
        st.dataframe(a["drive_typen"], use_container_width=True)
    if a["rechtsgebiete"]:
        st.subheader("Normen: Rechtsgebiete (Aggregate, keine Fundstellen-Links)")
        st.dataframe(a["rechtsgebiete"], use_container_width=True)
    export = {"zeit": live["zeit"], "gesamt_ms": live["gesamt_ms"], "auswertung": a,
              "endpunkte": [{k: e[k] for k in ("name", "pfad", "status", "ms", "bytes", "sha256")} for e in live["ergebnisse"]],
              "zeithash": live["zeithash"]}
    st.download_button("Notebook-Register Aggregate JSON (ohne private Links)",
                       json.dumps(export, indent=2, ensure_ascii=False),
                       file_name="notebook-register-live-aggregate.json")

# Punkt 25 Gemini API und Fusszeile folgen unten.

elif nav.startswith("25"):
    import os
    honest("Gemini API: GOOGLE_API_KEY wird nur aus Streamlit Secrets oder Umgebungsvariable gelesen. Kein Key im Code, kein Key im Repo, kein Key im Zeithash-Log. Ohne Key: ehrlicher FEHLT-Status, kein Fake-Call.")

    def _gemini_key():
        try:
            wert = st.secrets.get("GOOGLE_API_KEY")
        except Exception:
            wert = None
        if wert and str(wert).strip():
            return str(wert).strip(), "Streamlit Secrets"
        wert = os.environ.get("GOOGLE_API_KEY", "").strip()
        if wert:
            return wert, "Umgebungsvariable (Env)"
        return "", "nicht gesetzt"

    gemini_key, key_quelle = _gemini_key()
    c1, c2, c3 = st.columns(3)
    c1.metric("GOOGLE_API_KEY", "GESETZT" if gemini_key else "FEHLT")
    c2.metric("Key-Quelle", key_quelle)
    modell = c3.selectbox("Gemini-Modell", ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"])
    if not gemini_key:
        st.error("EHRLICHER STATUS: GOOGLE_API_KEY fehlt - Gemini ist noch nicht live. Es wird kein API-Call gesendet und keine Antwort erfunden.")
        st.markdown("**Ready-Signal fuer Thomas:** Key in Google AI Studio erstellen, dann in Streamlit Cloud unter App Settings > Secrets eintragen und App rebooten. Lokal alternativ als Umgebungsvariable `GOOGLE_API_KEY` setzen.")
        st.code('GOOGLE_API_KEY = "HIER_EIGENEN_KEY_EINTRAGEN"', language="toml")
        if not st.session_state.get("gemini_missing_logged"):
            log("GEMINI-API", "status=FEHLT quelle=nicht-gesetzt call=keiner fake=nein")
            st.session_state["gemini_missing_logged"] = True
    else:
        st.success(f"GOOGLE_API_KEY gesetzt (Quelle: {key_quelle}). Key wird nicht angezeigt und nicht geloggt.")
    prompt = st.text_area("Prompt an Gemini", "Antworte in einem kurzen Satz: Bist du live erreichbar?", height=90)
    if st.button("Gemini Live-Test senden"):
        if not gemini_key:
            block = log("GEMINI-API", f"status=FEHLT modell={modell} call=abgelehnt fake=nein")
            st.session_state["gemini_test"] = {"status": "FEHLT", "modell": modell, "ms": 0,
                                               "antwort": "", "fehler": "GOOGLE_API_KEY fehlt (Secrets/Env). Kein Call gesendet.",
                                               "zeithash": block["hash"], "block_idx": block["idx"], "zeit": now_iso()}
        else:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{modell}:generateContent"
            payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                                  "generationConfig": {"temperature": 0.2, "maxOutputTokens": 512}}).encode("utf-8")
            req = urllib.request.Request(url, data=payload, method="POST",
                                         headers={"Content-Type": "application/json", "x-goog-api-key": gemini_key})
            t0 = time.time()
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    daten = json.loads(r.read().decode("utf-8", "replace"))
                    status = r.status
                teile = daten.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                antwort = "".join(t.get("text", "") for t in teile if isinstance(t, dict)).strip()
                usage = daten.get("usageMetadata", {})
                ms = round((time.time() - t0) * 1000)
                block = log("GEMINI-API", f"status={status} modell={modell} latenz={ms}ms tokens={usage.get('totalTokenCount')} prompt_sha={hashlib.sha256(prompt.encode('utf-8')).hexdigest()[:16]}")
                st.session_state["gemini_test"] = {"status": status, "modell": modell, "ms": ms, "antwort": antwort,
                                                   "fehler": "" if antwort else "Leere Antwort von Gemini.", "usage": usage,
                                                   "zeithash": block["hash"], "block_idx": block["idx"], "zeit": now_iso()}
            except urllib.error.HTTPError as e:
                ms = round((time.time() - t0) * 1000)
                try:
                    fehler_daten = json.loads(e.read().decode("utf-8", "replace"))
                    fehler = str(fehler_daten.get("error", {}).get("message", e))[:300]
                except Exception:
                    fehler = f"HTTP {e.code}: {e.reason}"[:300]
                block = log("GEMINI-API", f"status=HTTP{e.code} modell={modell} latenz={ms}ms fehler={fehler[:120]}")
                st.session_state["gemini_test"] = {"status": f"HTTP {e.code}", "modell": modell, "ms": ms, "antwort": "",
                                                   "fehler": fehler, "zeithash": block["hash"], "block_idx": block["idx"], "zeit": now_iso()}
            except Exception as e:
                ms = round((time.time() - t0) * 1000)
                fehler = f"{type(e).__name__}: {e}"[:300]
                block = log("GEMINI-API", f"status=FEHLER modell={modell} latenz={ms}ms fehler={fehler[:120]}")
                st.session_state["gemini_test"] = {"status": "FEHLER", "modell": modell, "ms": ms, "antwort": "",
                                                   "fehler": fehler, "zeithash": block["hash"], "block_idx": block["idx"], "zeit": now_iso()}
        st.rerun()
    test = st.session_state.get("gemini_test")
    if test:
        st.subheader("Gemini-Test-Ergebnis")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Status", test["status"])
        c2.metric("Modell", test["modell"])
        c3.metric("Latenz ms", test["ms"])
        c4.metric("Zeit (UTC)", test["zeit"])
        if test.get("antwort"):
            st.markdown(test["antwort"])
        if test.get("fehler"):
            st.error(test["fehler"])
        if test.get("usage"):
            st.json(test["usage"])
        st.code(f"Zeithash-Block: #{test['block_idx']}\nZeithash: {test['zeithash']}\nKettenkopf jetzt: {st.session_state.chain[-1]['hash']}")

st.caption("CENTER - ehrlich statt Fake-Live - Zeithash-Kopf: " + st.session_state.chain[-1]["hash"][:24] + "...")
