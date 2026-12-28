"""Texte sammeln: Oberfläche (t('…') in frontend/src) und Meldungen des Backends (raise …, HTTPException, setup-Texte).
Aufruf: python3 extract.py <repo> [<ziel>] -> schreibt ui-keys.json und py-keys.json neben dieses Skript (oder nach <ziel>)."""
import ast
import json
import re
import sys
from pathlib import Path

repo = Path(sys.argv[1])
out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).parent

ui = set()
pat = re.compile(r"""\bt\(\s*'((?:[^'\\]|\\.)*)'""")
# t(n === 1 ? '1 Tag' : '{{n}} Tage', …): beide Fassungen
pat_if = re.compile(r"""\bt\(\s*[^'()]*?\?\s*'((?:[^'\\]|\\.)*)'\s*:\s*'((?:[^'\\]|\\.)*)'""")
for f in (repo / "frontend/src").rglob("*.ts*"):
    src = f.read_text(encoding="utf-8")
    for key in [m.group(1) for m in pat.finditer(src)] + [g for m in pat_if.finditer(src) for g in m.groups()]:
        ui.add(key.encode().decode("unicode_escape").encode("latin-1").decode("utf-8") if "\\" in key else key)


def template(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        s, i = "", 0
        for v in node.values:
            if isinstance(v, ast.Constant):
                s += v.value
            else:
                s += "{%d}" % i
                i += 1
        return s
    return None


def wanted(s: str | None) -> bool:
    return bool(s) and bool(re.search(r"[A-Za-zÄÖÜäöüß]{3}", s)) and not re.fullmatch(r"[a-z_0-9.{}\- ]+", s)


py = set()
for f in (repo / "backend/abw").glob("*.py"):
    tree = ast.parse(f.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            c = node.exc
            name = c.func.id if isinstance(c.func, ast.Name) else c.func.attr if isinstance(c.func, ast.Attribute) else ""
            args = c.args[1:] if name == "HTTPException" else c.args
            for a in [x.value if isinstance(x, ast.Subscript) else x for x in args[:1]]:
                s = template(a)
                if wanted(s):
                    py.add(s)
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if isinstance(k, ast.Constant) and k.value in ("text", "detail"):
                    s = template(v)
                    if wanted(s):
                        py.add(s)
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "NO_PASSWORD" for t in node.targets):
            py.add(template(node.value))
py |= {"Bitte anmelden.", "Das darf nur ein Administrator."}

# Weitere Meldungen an die Oberfläche: Aufgaben (Name, Beschreibung, Ergebnis), Fortschritt, Prüfgründe, Treffer-Gründe,
# Hinweise. Gesammelt wird jeder deutsch aussehende Text in Rückgaben, Aufrufen, Tupeln und Wörterbüchern, ausser
# Protokoll, SQL und Pfaden. Übersetzt wird beim Ausliefern (abw/i18n.py, Middleware in api.py).
GERMAN = re.compile(r"[äöüÄÖÜß]|\b(und|oder|nicht|mit|der|die|das|den|dem|ein|eine|einen|ist|sind|von|für|auf|aus|bei|noch|schon|kein|keine|"
                    r"Band|Bände|Bänden|Buch|Bücher|Serie|Serien|Datei|Dateien|Ordner|Laufzeit|Treffer|Titel|Sprecher|Autor|gefunden|geprüft|"
                    r"gelesen|abgelegt|passt|fehlt|gesetzt|lesbar|nennt|KW|Tags|Kapitel|Sitzungen|Konten|Meldungen|neu|Bestand|Bibliothek|Sterne|Stern|"
                    r"einlesen|gehört|Woche|Stunden|Minuten|Vorgemerkt|Kopiert|Verbunden|Fortschritt|Benutzer|Seite|Sprache|Meldung|Wird|Lädt)\b")
# Dazu jedes Wort, das in den deutschen Schlüsseln der Wörterbücher vorkommt, in den englischen Fassungen aber nie
# («verfolgen», «einlesen»). So lernt die Erkennung mit jeder Übersetzung dazu.
_dicts = {}
for _p in ("frontend/src/locales/en.json", "backend/abw/locales/en.json"):
    if (repo / _p).is_file():
        _dicts.update(json.loads((repo / _p).read_text(encoding="utf-8")))
_word = re.compile(r"[A-Za-zÄÖÜäöüß]{4,}")
LEARNED = {w.lower() for k in _dicts for w in _word.findall(re.sub(r"\{\{?\w+\}?\}", "", k))} \
    - {w.lower() for v in _dicts.values() for w in _word.findall(v or "")}
SKIP_CALLS = {"info", "warning", "error", "debug", "exception", "execute", "executemany", "print", "compile", "search", "sub", "match",
              "fullmatch", "findall", "split", "join", "replace", "startswith", "endswith", "get", "Path", "strftime", "format"}


def variants(node) -> list[str]:
    """Wie template(), aber Bedingungen aus zwei Texten im f-String ergeben beide Fassungen
    (f"{n} {'Datei' if n == 1 else 'Dateien'}" -> "{0} Datei", "{0} Dateien"), und «a + f"…"» wird zusammengesetzt."""
    def raw(n) -> list[str]:
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return [n.value.replace("{", "{{").replace("}", "}}")]
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            return [x + y for x in raw(n.left) for y in raw(n.right)]
        if isinstance(n, ast.IfExp) and all(isinstance(x, (ast.Constant, ast.JoinedStr)) for x in (n.body, n.orelse)):
            return raw(n.body) + raw(n.orelse)  # «f"{n} gematcht" + (f", {k} ohne Treffer" if k else "")»: mit und ohne Zusatz
        if isinstance(n, ast.JoinedStr):
            outs = [""]
            for v in n.values:
                if isinstance(v, ast.Constant):
                    outs = [o + v.value for o in outs]
                elif isinstance(v, ast.FormattedValue) and isinstance(v.value, ast.IfExp) and all(
                        isinstance(x, ast.Constant) and isinstance(x.value, str) for x in (v.value.body, v.value.orelse)):
                    outs = [o + x for o in outs for x in (v.value.body.value, v.value.orelse.value)]
                else:
                    outs = [o + "\0" for o in outs]
            return outs
        return ["\0"]
    if not isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp)):
        return []
    out = []
    for r in raw(node):
        if r.replace("\0", "").strip() == "":
            continue
        i = iter(range(100))
        out.append(re.sub("\0", lambda m: "{%d}" % next(i), r.replace("{{", "{").replace("}}", "}")))
    return out


def branches(node) -> list:
    """Jeder mögliche Text eines Ausdrucks: «a if x else b if y else c» und «a or b» ergeben a, b und c."""
    if isinstance(node, ast.IfExp):
        return branches(node.body) + branches(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [x for v in node.values for x in branches(v)]
    if isinstance(node, ast.Subscript):  # gekürzt: f"Ersetzen nicht möglich: {exc}"[:300]
        return branches(node.value)
    return [node]


# Meldungen, die eine SQL-Anweisung selbst setzt: "UPDATE download SET error='Die Serie …'"
IN_SQL = re.compile(r"\b(?:error|message|reason|note)\s*=\s*'([^'{}]+)'")


def ui_text(s: str | None) -> bool:
    return (wanted(s) and " " in s.strip() or s in WORDS) \
        and (bool(GERMAN.search(s or "")) or any(w.lower() in LEARNED for w in _word.findall(s or ""))) \
        and not re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE|WITH|CREATE|ALTER|PRAGMA)\b", s) and not s.startswith(("/", "http", "<", "(", "\\b")) \
        and not re.search(r"\b[a-z]\.[a-z_]{2,}\b", s)  # SQL-Spalten wie «b.title»


WORDS = {"Dateien", "Laufzeit", "Tags", "Ansage", "Sprecher", "Sammelband", "Kapitel", "Sprache", "Vergleich mit Bestand", "Titel", "Autor",
         "Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag", "Aufräumen", "Ankunftsprüfung", "Benachrichtigungen",
         "Unbekannt", "Qualitäts-Upgrade", "Handimport", "Aufteilen", "Usenet-Ziel", "Torrent-Ziel", "gestartet", "Doppelt", "übernommen"}
for f in (repo / "backend/abw").glob("*.py"):
    tree = ast.parse(f.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        cands = []
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            py |= {s for s in IN_SQL.findall(node.value) if ui_text(s)}
        if isinstance(node, ast.Return) and node.value is not None:
            cands.append(node.value)
            if isinstance(node.value, ast.Tuple):
                cands += node.value.elts
        elif isinstance(node, ast.Call):
            fn = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
            if fn not in SKIP_CALLS:
                cands += list(node.args) + [k.value for k in node.keywords]
        elif isinstance(node, (ast.Tuple, ast.List)):
            cands += node.elts
        elif isinstance(node, ast.ListComp):  # errors += [f"{name(i)} ist … gesperrt" for i in …]
            cands.append(node.elt)
        elif isinstance(node, ast.Dict):
            cands += [v for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant) and isinstance(k.value, str)
                      and k.value in ("name", "text", "why", "hint", "error", "message", "reason", "note", "label", "description", "title")]
        elif isinstance(node, ast.Assign):
            cands.append(node.value)
            if isinstance(node.value, ast.Dict):  # Meldungstabellen wie NO_SERIES = {"single": "…"}
                cands += node.value.values
        for c in cands:
            for x in branches(c):
                for s in variants(x):
                    if s and ui_text(s):
                        py.add(s)

(out / "ui-keys.json").write_text(json.dumps(sorted(ui), ensure_ascii=False, indent=1), encoding="utf-8")
(out / "py-keys.json").write_text(json.dumps(sorted(py), ensure_ascii=False, indent=1), encoding="utf-8")
print("Oberfläche", len(ui), "Zeichen", sum(map(len, ui)))
print("Backend", len(py), "Zeichen", sum(map(len, py)))
