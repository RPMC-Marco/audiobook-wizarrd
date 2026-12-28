"""Ankunftsprüfung: Ist das heruntergeladene Hörbuch das richtige, vollständig und in der richtigen Sprache?"""
import json
import os
import re
import sqlite3
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, db, scoring

PARALLEL = 6  # gleichzeitige ffprobe-Aufrufe
FILE_PART = re.compile(r"[(\[]\s*(?:teil|part|partie|piste|track|cd|disc|kapitel|chapter|chapitre)\s*\d+\s*[)\]]", re.I)
PLAIN_PART = re.compile(r"\b(?:teil|part|partie|piste|track|cd|disc|kapitel|chapter|chapitre)\s*(\d+)\b", re.I)
FILLER = {"folge", "band", "buch", "teil", "book", "volume", "vol", "part", "episode", "chapter", "kapitel",
          "tome", "livre", "partie", "chapitre"}

AUDIO = {".m4b", ".m4a", ".mp3", ".flac", ".ogg", ".opus", ".aac", ".wma", ".mp4"}
LEFTOVER = {".rar", ".par2", ".zip", ".7z", ".r00", ".001"}
LANG_NAME = config.LANG_NAME
_model = None
_model_lock = threading.Lock()


def audio_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO)


def want_minutes(book: dict) -> tuple[int, str]:
    """Soll-Laufzeit und ihre Quelle. Bei Büchern im Bestand ist `runtime_min` die Dauer aus Audiobookshelf (ein doppelter
    Ordner verdoppelt sie), daher zuerst die Laufzeit laut Audible. Fehlt sie, gilt der Bestand und heisst auch so."""
    if book.get("audible_min"):
        return book["audible_min"], "Audible"
    return book.get("runtime_min") or 0, "Bestand" if book.get("owned") else "Audible"


FORMAT = {".m4b": "M4B", ".m4a": "M4B", ".aac": "M4B", ".mp4": "M4B", ".mp3": "MP3", ".flac": "FLAC",
          ".ogg": "OGG", ".opus": "OGG", ".wma": "WMA"}


def duplicate_sets(files: list[Path], seconds=None) -> dict | None:
    """Liegt dasselbe Buch in zwei Formaten im Ordner (z. B. 3 M4B und 28 MP3, beide 15 h)? Dann zählt nur eine Fassung,
    bevorzugt M4B. Auch zweimal M4B, einmal AAC-LC und einmal xHE-AAC (Loopbreaker 15.12.): xHE-AAC spielen ffmpeg und viele
    Player nicht ab, es bleibt die AAC-LC-Fassung. Liefert {'keep', 'drop', 'text'} oder None. seconds: Datei -> Dauer."""
    seconds = seconds or (lambda f: probe(f)["duration"])
    groups: dict[str, list[Path]] = {}
    for f in files:
        kind = FORMAT.get(f.suffix.lower(), f.suffix.lower())
        try:
            kind += " xHE-AAC" if probe(f).get("profile") == "xHE-AAC" else ""
        except Exception:
            pass  # unlesbare Datei: das meldet die Prüfung selbst
        groups.setdefault(kind, []).append(f)
    if len(groups) < 2:
        return None
    dur = {}
    for k, fs in groups.items():
        try:
            dur[k] = sum(seconds(f) for f in fs)
        except Exception:
            return None  # unlesbare Datei: das meldet die Prüfung selbst
    keep = sorted(groups, key=lambda k: (k != "M4B", -dur[k]))[0]
    twins = [k for k in groups if k != keep and dur[keep] >= 1800 and abs(dur[k] - dur[keep]) <= max(300, dur[keep] * 0.05)]
    if not twins:
        return None
    hm = lambda s: f"{round(s / 60) // 60} h {round(s / 60) % 60:02d} min"
    parts = " und ".join(f"{len(groups[k])} {k} ({hm(dur[k])})" for k in [keep, *twins])
    return {"keep": [f for k, fs in groups.items() if k not in twins for f in fs],
            "drop": [f for k in twins for f in groups[k]],
            "text": f"Das Buch liegt doppelt im Ordner: {parts}. Gezählt und abgelegt wird nur {keep}."}


_probed: dict[tuple, dict] = {}  # (Pfad, Grösse, Änderungszeit) -> Ergebnis; Sammelband-Erkennung und Prüfung messen jede Datei nur einmal
PROBE_KEEP_DAYS = 180  # gespeicherte Ergebnisse, die so lange nicht neu gemessen wurden, fallen weg
_pruned = False


def probe(path: Path) -> dict:
    """ffprobe-Ergebnis, zuerst aus dem Speicher, dann aus der Datenbank. Ohne die Datenbank misst nach jedem Neustart die
    erste Downloadliste alle Dateien wartender Downloads neu, auf einem Netzlaufwerk dauerte das bis 30 s (GitHub #43)."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _probed:
        if len(_probed) > 20000:
            _probed.clear()
        _probed[key] = _stored(key) or _store(key, _probe(path))
    return _probed[key]


def _stored(key: tuple) -> dict | None:
    try:
        row = db.conn().execute("SELECT data FROM probe WHERE path=? AND size=? AND mtime_ns=?", key).fetchone()
        return json.loads(row[0]) if row else None
    except (sqlite3.Error, ValueError):
        return None  # Tabelle fehlt (Datenbank noch nicht eingerichtet) oder Eintrag kaputt: neu messen


def _store(key: tuple, result: dict) -> dict:
    global _pruned
    try:
        c = db.conn()
        now = datetime.now(timezone.utc)
        if not _pruned:
            _pruned = True
            c.execute("DELETE FROM probe WHERE at < ?", ((now - timedelta(days=PROBE_KEEP_DAYS)).isoformat(),))
        c.execute("INSERT OR REPLACE INTO probe(path, size, mtime_ns, data, at) VALUES(?,?,?,?,?)",
                  (*key, json.dumps(result), now.isoformat()))
    except sqlite3.Error:
        pass  # nur ein Zwischenspeicher
    return result


def _probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", "-select_streams", "a:0", str(path)],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise ValueError(out.stderr.strip()[:200] or "nicht lesbar")
    data = json.loads(out.stdout)
    fmt = data.get("format", {})
    duration = float(fmt.get("duration") or 0)
    stream = (data.get("streams") or [{}])[0]
    lies = implausible(duration, path.stat().st_size, stream.get("bit_rate"))
    if lies:
        duration = decoded_seconds(path) or duration
    return {"duration": duration, "tags": {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}, "header_lies": lies,
            "profile": stream.get("profile") or ""}


def implausible(duration: float, size: int, bit_rate) -> bool:
    """Länge aus dem Kopf passt nicht zur Dateigrösse: Rad der Zeit 9 (14.12.) hatte MP3s mit 10 min Ton,
    deren Kopf 5 h 50 min nannte (128 kbit/s, 9,6 MB). Das Release galt als 37 h statt 19 h."""
    try:
        rate = float(bit_rate)
    except (TypeError, ValueError):
        return False
    return rate > 0 and size > 0 and duration > 1.5 * size * 8 / rate


def remux(src: Path, dst: Path) -> bool:
    """Datei verlustfrei neu verpacken (ffmpeg -c copy): schreibt einen Kopf mit der richtigen Länge, Ton und Tags bleiben.
    Audiobookshelf liest die Länge aus dem Kopf und zeigte Rad der Zeit 9 sonst mit 37 h statt 19 h (14.12.)."""
    tmp = dst.with_name(dst.name + ".abw-neu.mp3")
    try:
        out = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-map", "0", "-c", "copy", "-map_metadata", "0",
                              "-id3v2_version", "3", str(tmp)], capture_output=True, timeout=600)
        if out.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 0.9 * src.stat().st_size:
            raise ValueError("ffmpeg")
        os.replace(tmp, dst)
        return True
    except (ValueError, OSError, subprocess.TimeoutExpired):
        tmp.unlink(missing_ok=True)
        return False


def decoded_seconds(path: Path) -> float | None:
    """Echte Länge durch Dekodieren (schnell, ohne Ausgabe); nur für Dateien mit unglaubwürdigem Kopf."""
    try:
        out = subprocess.run(["ffmpeg", "-i", str(path), "-f", "null", "-"], capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return None
    hits = re.findall(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", out.stderr)
    if not hits:
        return None
    h, m, sec = hits[-1]
    return int(h) * 3600 + int(m) * 60 + float(sec)


# Meldungen über kaputte ID3-Felder (Jahr, Kommentar, Zeichensatz): betreffen die Tags, nicht den Ton
TAG_NOISE = re.compile(r"Cannot read BOM value|Incorrect BOM value|Error reading (?:comment )?frame|Discarding ID3 tags", re.I)


PCM_RATE = 8000  # Dekodieren nach 8 kHz mono, 16 Bit: 16000 Byte je Sekunde Ton
BAD_FRAMES = 6  # so viele Fehlermeldungen in 30 s gelten noch als einzelne ungültige Rahmen (oft direkt nach dem ID3-Tag)


def decodes(path: Path, from_end: bool) -> bool:
    """30 Sekunden vom Anfang oder Ende dekodieren: findet abgeschnittene und defekte Dateien. Ein paar ungültige Rahmen
    (Header missing) sind kein Schaden, solange der Ton im Fenster trotzdem vollständig herauskommt: Die drei ??? (21.11.)
    und viele MP3-Hörbücher (14.12.) wurden sonst verworfen, obwohl sie sich ganz abspielen liessen."""
    pos = ["-sseof", "-30"] if from_end else ["-t", "30"]
    out = subprocess.run(["ffmpeg", "-v", "error", "-nostats", *pos, "-i", str(path), "-ac", "1", "-ar", str(PCM_RATE), "-f", "s16le", "-"],
                         capture_output=True, timeout=300)
    if out.returncode != 0:
        return False
    errors = [l for l in out.stderr.decode(errors="replace").splitlines() if l.strip() and not TAG_NOISE.search(l)]
    if not any("Error" in l or "missing" in l for l in errors):
        return True
    if len(errors) > BAD_FRAMES or any("Not yet implemented" in l for l in errors):
        return False
    try:
        whole = probe(path)["duration"]
    except Exception:
        return False
    return len(out.stdout) / (2 * PCM_RATE) >= min(30.0, whole) - 1


def codec_gap(path: Path) -> bool:
    """ffmpeg kennt den Codec nicht ganz (xHE-AAC von Audible): Die Datei ist meist in Ordnung, nur hier nicht prüfbar."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-nostats", "-t", "5", "-i", str(path), "-f", "null", "-"],
                         capture_output=True, text=True, timeout=120)
    return "Not yet implemented" in out.stderr


def speech_available() -> bool:
    """Spracherkennung ist optional: das schlanke Image kommt ohne faster-whisper."""
    import importlib.util
    return importlib.util.find_spec("faster_whisper") is not None


def intro(path: Path, seconds: int = 75) -> dict:
    """Gesprochene Ansage am Anfang erkennen: Sprache und Wortlaut."""
    global _model
    wav = Path("/tmp") / f"abw-intro-{threading.get_ident()}.wav"
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-t", str(seconds), "-i", str(path), "-ac", "1", "-ar", "16000", str(wav)],
                       check=True, capture_output=True, timeout=300)
        with _model_lock:
            if _model is None:
                from faster_whisper import WhisperModel
                _model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8", cpu_threads=4,
                                      download_root=config.WHISPER_CACHE or None)
            import wave

            import numpy as np
            with wave.open(str(wav), "rb") as w:  # roh einlesen, ohne den Umweg über PyAV
                samples = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
            segments, info = _model.transcribe(samples, beam_size=1, vad_filter=True)
            text = " ".join(s.text.strip() for s in segments)
        return {"language": info.language, "probability": info.language_probability, "text": text}
    finally:
        wav.unlink(missing_ok=True)


def _counts_files(title: str, files: list[Path]) -> bool:
    """Zählt die Nummer im Titel der ersten Datei die Dateien? Dann heisst die zweite gleich, nur mit einer anderen Nummer
    (nicht unbedingt der nächsten: auf «part 1» folgt nach Namen sortiert «part 10»)."""
    m = PLAIN_PART.search(title or "")
    if not m or len(files) < 2:
        return False
    try:
        after = probe(files[1])["tags"].get("title", "")
    except Exception:  # noqa: BLE001 — nicht lesbar: im Zweifel zählt die Nummer als Bandnummer
        return False
    n = PLAIN_PART.search(after)
    same = lambda t: scoring.words(PLAIN_PART.sub(" ", FILE_PART.sub(" ", t)))
    return bool(n) and int(n[1]) != int(m[1]) and same(after) == same(title)


def _own_numbers(book: dict, named: str, nums: set[str], want: str, siblings) -> set[str]:
    """Bandnummern in den Tags, die der gesuchten widersprechen. Kein Widerspruch ist eine Nummer, die
    - zum eigenen Titel gehört («The End of Insanity: Part 2» ist Band 7) und dort vollständig in den Tags steht,
    - neben «Tag 2» steht, wenn Band 2 gesucht ist (mehrtägige Hörspiele, «Teil 1» ist dann der Dateiteil),
    - nur anders zählt, während der eigene, in der Serie einmalige Titel ganz in den Tags steht."""
    series = book.get("series") or ""
    plainly = lambda t: {w.lstrip("0") or "0" if w.isdigit() else w for w in scoring.words(t)}
    have = plainly(named)
    if plainly(book["title"]) - scoring.STOP <= have:
        nums = nums - scoring.numbers(book["title"], series)
    if re.search(rf"\b(?:tag|day)\s*0*{re.escape(want)}\b", named, re.I):
        return set()
    # Nur Titel aus mindestens zwei eigenen Kennwörtern, die kein anderer Band trägt
    own = scoring.significant(re.sub(r"\([^)]*\)", " ", book["title"])) - scoring.significant(series)
    own = {w for w in own if not w.isdigit()}
    if len(own) >= 2 and own <= have and not scoring.numbers(book["title"], series) \
            and not any(own <= scoring.significant(s) for s in siblings):
        return set()
    return nums


def verify(book: dict, folder: Path, speech: bool = True, release: str = "", siblings: list[str] = ()) -> dict:
    """Liefert {'verdict': passed|review|rejected, 'checks': [{name, status ok|warn|fail, text}], 'files': n}."""
    checks: list[dict] = []
    add = lambda name, status, text: checks.append({"name": name, "status": status, "text": text})
    if not folder.is_dir():
        add("Dateien", "fail", "Der Download-Ordner ist nicht vorhanden")
        return _result(checks, 0)
    files = audio_files(folder)
    if not files:
        add("Dateien", "fail", "Keine Audiodateien im Download")
        return _result(checks, 0)
    if any(p.suffix.lower() in LEFTOVER for p in folder.rglob("*") if p.is_file()):
        add("Dateien", "warn", "Im Ordner liegen noch Archivteile, der Download ist vielleicht nicht vollständig entpackt")

    total, tags, broken = 0.0, {}, []

    def _try(f: Path):
        try:
            return probe(f)
        except Exception as exc:
            return exc
    # Das NAS antwortet langsam auf einzelne Zugriffe: parallel ist ffprobe bei vielen Dateien rund fünfmal schneller (18.11.)
    with ThreadPoolExecutor(PARALLEL) as ex:
        for f, info in zip(files, ex.map(_try, files)):
            if isinstance(info, Exception):
                broken.append(f"{f.name}: {info}")
            else:
                total += info["duration"]
                tags = tags or info["tags"]
    dup = None if broken else duplicate_sets(files)
    play = dup["keep"] if dup else files  # die doppelte Fassung wird weder gezählt noch abgelegt
    if broken:
        add("Dateien", "fail", f"{len(broken)} von {len(files)} Dateien sind nicht lesbar ({broken[0][:120]})")
    elif not decodes(play[0], False) or not decodes(play[-1], True):
        if codec_gap(play[0]):
            add("Dateien", "warn", "ffmpeg kann diesen Codec (meist xHE-AAC) nicht dekodieren, Anfang und Ende sind darum ungeprüft. Bitte kurz anhören")
        else:
            add("Dateien", "fail", "Anfang oder Ende lässt sich nicht abspielen, die Datei ist beschädigt oder abgeschnitten")
    elif holes := _holes(files):
        add("Dateien", "fail", f"{holes} enthält Lücken aus Null-Bytes, der Download ist unvollständig")
    else:
        add("Dateien", "ok", f"{len(files)} {'Datei' if len(files) == 1 else 'Dateien'}, alle lesbar")
    if dup:
        total = sum(probe(f)["duration"] for f in dup["keep"])
        add("Doppelt", "warn", dup["text"])

    minutes, (want, source) = round(total / 60), want_minutes(book)
    if want:
        from . import diagnose
        f = diagnose.runtime_finding(minutes, want, release, list((book.get("seq_runtimes") or {}).values()), source)
        checks.append({"name": "Laufzeit", "status": f["status"], "text": f["text"], "kind": f["kind"], "volumes": f["volumes"]})
    else:
        add("Laufzeit", "warn", f"{minutes // 60} h {minutes % 60:02d} min, bei Audible ist keine Laufzeit hinterlegt")

    tagged = " ".join(tags.get(k, "") for k in ("title", "album", "artist", "album_artist"))
    import re
    title = scoring.significant(re.split(r"[:(]| - ", book["title"])[0])
    surnames = {w[-1] for a in (book.get("author") or "").split(",") if (w := scoring.words(a))}
    have = set(scoring.words(tagged))
    want = scoring.seq_key(book.get("sequence"))
    # Nummer, die zum Titel gehört («Dungeon Diving 103» ist Band 3), ist kein Widerspruch
    from . import variants
    tags = {**tags, **{k: variants.PART.sub(" ", tags.get(k, "")) for k in ("title", "album")}}  # «(1 of 3)» ist keine Bandnummer
    if len(files) > 1:  # «173 - Dämon der Rache (Teil 01)» im Titel der ersten Datei ist der Dateiteil, nicht Band 1 (21.11.)
        tags["title"] = FILE_PART.sub(" ", tags.get("title", ""))
        # Ohne Klammern («part 1», «Voyager - Part 001») nur, wenn die nächste Datei denselben Titel mit anderer Nummer trägt
        # (Diskussion #46): «Teil 1» allein könnte sonst auch der Band sein
        if _counts_files(tags["title"], files):
            tags["title"] = PLAIN_PART.sub(" ", tags["title"])
    tag_nums = scoring.numbers(" ".join(tags.get(k, "") for k in ("title", "album")), book.get("series") or "") \
        - scoring.title_numbers(book["title"], book.get("series") or "")
    tag_span = scoring.span(" ".join(tags.get(k, "") for k in ("title", "album")), book.get("series") or "")
    if tag_span and want and want.isdigit() and tag_span[0] <= int(want) <= tag_span[1]:
        tag_nums = set()  # Datei aus einem Sammelband: "Serie 14-16" in den Tags ist kein Widerspruch
    if want and "." in want and want.split(".")[0] in tag_nums and tag_nums <= {want, *want.split(".")}:
        tag_nums = set()  # Band 5.1 ist «Black Witch 5, Teil 1»: Band- und Teilnummer getrennt genannt (19.12.)
    elif want and "." in want and tag_nums == {want.split(".")[1]} and re.search(
            rf"\b(teil|part|partie)\s*0*{want.split('.')[1]}\b", " ".join(tags.get(k, "") for k in ("title", "album")), re.I):
        tag_nums = set()  # nur die Teilnummer genannt («Offenbarung - Teil 1» für Band 5.1)
    named = " ".join(tags.get(k, "") for k in ("title", "album"))
    if want and "." not in want and tag_nums and want not in tag_nums:
        tag_nums = _own_numbers(book, named, tag_nums, want, siblings)
    # Titel eines anderen Bandes der Serie in Titel/Album, der eigene fehlt («Origin (Disc 02)» im Ordner von «The Lost Symbol», 17.11.)
    # Klammern zählen nicht: «(Das Große Spiel 6)» ist die Serie, nicht der gleichnamige Band 1
    named_tags = set(scoring.words(re.sub(r"[(\[][^)\]]*[)\]]", " ", " ".join(tags.get(k, "") for k in ("title", "album")))))
    plain_own = title | scoring.significant(book.get("series") or "")
    # ganzer Titel ohne Klammern und Füllwörter: «Folge 240: und die schwarze Rose» ist nicht bloss «Folge»
    key = lambda s: scoring.significant(re.sub(r"\([^)]*\)", " ", s)) - FILLER
    other = next((s for s in siblings if (h := key(s)) and not h <= plain_own and h <= named_tags), None)
    if want and tag_nums and want not in tag_nums:
        add("Tags", "fail", f"Die Datei nennt Band {', '.join(sorted(tag_nums))}, gesucht ist Band {want} ({(tags.get('album') or tags.get('title') or '')[:60]})")
        checks[-1]["kind"] = "band"
    elif other and scoring.coverage(title, named_tags) < 0.8:
        add("Tags", "fail", f"Die Tags nennen einen anderen Band der Serie («{other[:60]}»): {(tags.get('album') or tags.get('title') or '')[:60]}")
    elif not tagged.strip():
        add("Tags", "warn", "Die Datei trägt weder Titel noch Autor")
    elif scoring.coverage(title, have) >= 0.8 and (not surnames or surnames & have):
        add("Tags", "ok", f"Titel und Autor in den Tags passen ({(tags.get('album') or tags.get('title') or '')[:60]})")
    elif scoring.coverage(title, have) >= 0.8 or surnames & have:
        add("Tags", "warn", f"Tags passen nur teilweise: {tagged.strip()[:100]}")
    else:
        add("Tags", "warn", f"Tags nennen etwas anderes: {tagged.strip()[:100]}")

    heard_text = ""
    if speech and not broken and not speech_available():
        add("Ansage", "ok", "Spracherkennung nicht installiert, Ansage nicht geprüft")
    elif speech and not broken:
        try:
            sp = intro(files[0])
            heard_text = sp["text"]
            lang, wanted = sp["language"], book["lang"]
            heard = set(scoring.words(sp["text"]))
            named = scoring.coverage(title, heard) >= 0.6 or bool(surnames & heard)
            quote = sp["text"].strip()[:140]
            sure = sp["probability"] >= 0.8 or spoken_lang(sp["text"]) == lang
            if lang != wanted and sure:
                add("Ansage", "fail", f"Gesprochen wird {LANG_NAME.get(lang, lang)}, gesucht ist {LANG_NAME[wanted]}. Gehört: «{quote}»")
            elif lang != wanted:
                add("Ansage", "warn", f"Sprache unsicher erkannt ({LANG_NAME.get(lang, lang)}). Gehört: «{quote}»")
            elif named:
                add("Ansage", "ok", f"{LANG_NAME[wanted]}, Titel oder Autor werden genannt. Gehört: «{quote}»")
            else:
                add("Ansage", "ok", f"{LANG_NAME[wanted]}; Titel wird in den ersten 75 Sekunden nicht genannt. Gehört: «{quote}»")
        except Exception as exc:
            add("Ansage", "warn", f"Spracherkennung nicht möglich: {str(exc)[:120]}")
    if (sib := other_volume(book, checks, minutes, " ".join((tags.get("title", ""), tags.get("album", ""), heard_text)))):
        add("Anderer Band", "fail", f"Laufzeit und Titel passen zu Band {sib[0]} der Serie («{sib[1][:60]}», {sib[2]} min bei Audible)")
        checks[-1]["kind"] = "band"
    # Falscher Band im Tag, aber Ansage nennt den gesuchten Band und die Laufzeit passt: der Tag irrt
    # («Judicator Jane 5» mit Album-Tag «Judicator Jane 4», Ansage «Book 5», Laufzeit auf die Minute, 20.11.)
    tag_fail = next((c for c in checks if c["name"] == "Tags" and c.get("kind") == "band"), None)
    runtime_ok = any(c["name"] == "Laufzeit" and c["status"] == "ok" for c in checks)
    if tag_fail and runtime_ok and heard_text:
        spoken = spoken_numbers(heard_text, book.get("series") or "")
        if want in spoken and not spoken & tag_nums:
            tag_fail["status"] = "warn"
            tag_fail["text"] += f". Die Ansage nennt aber Band {want} und die Laufzeit passt, der Tag ist falsch"
    opf_check(book, folder, checks, tag_fail)
    # Sprecher aus Ansage, Tags und Releasename gegen die gesuchte Fassung bzw. den Audible-Sprecher
    from . import variants
    tagged_narr = " ".join(tags.get(k, "") for k in ("artist", "album_artist", "composer", "comment", "description", "narrator", "performer"))
    if (nf := variants.narrator_check(book, [("Ansage", heard_text), ("Tags", tagged_narr), ("Releasename", release)])):
        add("Sprecher", nf["status"], nf["text"])
    # Anderer Sprecher oder andere Laufzeit, aber Audible führt eine Ausgabe desselben Buches, zu der beides passt: kein
    # Zweifelsfall, abgelegt wird mit deren ASIN und Sprecher. Nicht bei einer Fassung, die an einen Sprecher gebunden ist.
    off = any(c["name"] == "Laufzeit" and c.get("kind") in ("close", "other", "short") or c["name"] == "Sprecher" and c["status"] == "warn"
              for c in checks)
    if off and not broken and not book.get("want_narr") and (alt := other_edition(book, minutes, " ".join((heard_text, tagged_narr, release)))):
        use_edition(checks, alt, minutes)
    return _result(checks, len(files), minutes)


OPF_ASIN = re.compile(r"<dc:identifier[^>]*scheme=[\"']ASIN[\"'][^>]*>\s*([A-Z0-9]{10})\s*<", re.I)


def opf_asins(folder: Path) -> set[str]:
    """ASINs aus beiliegenden OPF-Dateien (Release-Gruppen legen eine «metadata.opf» für Audiobookshelf bei). OPF aus
    E-Books (Calibre) nennen meist nur eine ISBN und liefern deshalb nichts."""
    out: set[str] = set()
    for f in [*folder.glob("*.opf"), *folder.glob("*/*.opf")][:5]:
        try:
            out |= {m.upper() for m in OPF_ASIN.findall(f.read_text(encoding="utf-8", errors="replace")[:200_000])}
        except OSError:
            continue
    return out


def opf_check(book: dict, folder: Path, checks: list[dict], tag_fail: dict | None) -> None:
    """Nennt eine beiliegende OPF die gesuchte ASIN, ist das ein starker Beleg: Teilweise passende Tags werden ok,
    ein falscher Band im Tag nur noch ein Zweifel. Nennt sie einen anderen Band derselben Serie, fällt der Download durch."""
    asins = opf_asins(folder)
    want = (book.get("asin") or "").upper()
    if not asins or not want:
        return
    tag = next((c for c in checks if c["name"] == "Tags"), None)
    if want in asins:
        checks.append({"name": "OPF", "status": "ok", "text": f"Die beiliegende OPF-Datei nennt die gesuchte ASIN {want}"})
        if tag_fail:
            tag_fail["status"] = "warn"
            tag_fail["text"] += ". Die beiliegende OPF-Datei nennt aber die gesuchte ASIN"
        elif tag and tag["status"] == "warn":
            tag["status"] = "ok"
            tag["text"] += ". Die beiliegende OPF-Datei nennt die gesuchte ASIN"
        return
    from . import db
    for a in sorted(asins):
        o = db.conn().execute("SELECT title, sequence, edition_id FROM book WHERE asin=? AND id<>? LIMIT 1", (a, book.get("id") or 0)).fetchone()
        if o and book.get("edition_id") and o["edition_id"] == book["edition_id"] and o["sequence"] != book.get("sequence"):
            checks.append({"name": "OPF", "status": "fail", "kind": "band",
                           "text": f"Die beiliegende OPF-Datei nennt Band {o['sequence']} der Serie («{o['title'][:60]}», ASIN {a})"})
            return
    checks.append({"name": "OPF", "status": "ok", "text": f"Die beiliegende OPF-Datei nennt eine andere ASIN ({', '.join(sorted(asins))}), ohne Wirkung auf die Prüfung"})


def spoken_lang(text: str) -> str | None:
    """Sprache, die eine typische Wendung der Ansage nennt («gelesen von», «read by»); None ohne oder bei mehreren."""
    from . import langs
    p = scoring.plain(text)
    hits = {x.code for x in langs.LANGS if any(f in p for f in x.spoken)}
    return hits.pop() if len(hits) == 1 else None


def other_volume(book: dict, checks: list[dict], minutes: int, heard: str) -> tuple[str, str, int] | None:
    """Download ist ein anderer Band derselben Serie: Laufzeit weicht vom gesuchten ab, trifft aber einen anderen Band auf
    wenige Minuten, und Tags oder Ansage nennen dessen Titel («Star Wars: Thrawn» statt «Thrawn Ascendancy: Lesser Evil»,
    «Book Two» statt Band 1). Die Laufzeit allein reicht nicht: in grossen Serien liegen viele Bände nahe beieinander."""
    if not any(c["name"] == "Laufzeit" and c.get("kind") in ("short", "other", "long_unnamed") for c in checks):
        return None
    own_seq = scoring.seq_key(book.get("sequence"))
    have = set(scoring.words(heard)) | set(scoring.words(" ".join(SPOKEN.get(w, w) for w in scoring.words(heard))))
    import re
    own = scoring.significant(re.split(r"[:(]| - ", book["title"])[0]) | scoring.significant(book["title"])
    titles = book.get("seq_titles") or {}
    for seq, rt in (book.get("seq_runtimes") or {}).items():
        if seq == own_seq or seq not in titles or abs(rt - minutes) > max(3, rt * 0.005):
            continue
        key = scoring.significant(re.split(r"[:(]| - ", titles[seq])[0])
        # Name des anderen Bandes vollständig gehört, und er ist mehr als der eigene oder der eigene fehlt weitgehend
        if key and key <= have and (key - own or scoring.coverage(own, have) < 0.8):
            return seq, titles[seq], rt
    return None


def other_edition(book: dict, minutes: int, text: str) -> dict | None:
    from . import asinmatch
    return asinmatch.other_edition(book, minutes, text)


def use_edition(checks: list[dict], alt: dict, minutes: int) -> None:
    """Prüfpunkte auf die gefundene Ausgabe umstellen; der Punkt «Ausgabe» trägt ASIN und Sprecher für die Ablage."""
    from .diagnose import hm
    narr = ", ".join(alt["narrators"][:3]) or "?"
    for c in checks:
        if c["name"] == "Laufzeit":
            c.update(status="ok", kind="ok", text=f"{hm(minutes)}, die Ausgabe von {narr} bei Audible dauert {hm(alt['minutes'])}")
        elif c["name"] == "Sprecher" and c["status"] == "warn":
            c.update(status="ok", text=f"Sprecher passt zur Audible-Ausgabe {alt['asin']} ({narr})")
    checks.append({"name": "Ausgabe", "status": "ok", "kind": "edition", "asin": alt["asin"], "narrator": ", ".join(alt["narrators"]),
                   "minutes": alt["minutes"], "year": alt["year"], "text": f"Andere Audible-Ausgabe: {', '.join(x for x in (narr, alt['publisher'], alt['year']) if x)} ({alt['asin']}). "
                   "Abgelegt wird mit ihrer ASIN und ihrem Sprecher"})


SPOKEN = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                         "sixteen seventeen eighteen nineteen twenty".split())}
SPOKEN |= {w: str(i) for i, w in enumerate("null eins zwei drei vier funf sechs sieben acht neun zehn elf zwolf".split())}
SPOKEN |= {"ein": "1", "erster": "1", "erste": "1", "zweiter": "2", "zweite": "2", "dritter": "3", "dritte": "3"}
# Französisch, ohne Akzente wie in scoring.words() («Tome deux», «Livre premier»); «un» und «neuf» zählen nur nach
# einem Bandwort, weil numbers() nur solche Stellen liest
SPOKEN |= {w: str(i) for i, w in enumerate("zero un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze "
                                          "seize".split()) if i}
SPOKEN |= {"premier": "1", "premiere": "1", "second": "2", "seconde": "2", "deuxieme": "2", "troisieme": "3"}


def spoken_numbers(text: str, series: str = "") -> set[str]:
    """Bandnummern aus der Ansage; Whisper schreibt sie mal als Ziffer («Book 5»), mal als Wort («Book Two», «Band drei»)."""
    t = " ".join(SPOKEN.get(w, w) for w in scoring.words(text))
    return scoring.numbers(t, series)


def _holes(files: list[Path]) -> str:
    """Name der ersten Datei mit einer Null-Strecke (unfertiger Torrent), sonst leer."""
    from . import integrity
    if len(files) == 1:
        return files[0].name if integrity.zero_runs(files[0])["longest"] >= integrity.MIN_RUN else ""
    # mehrere Leser zugleich holen vom NAS gut dreimal so viel (10 → 33 MB/s, 18.11.)
    with ThreadPoolExecutor(4) as ex:
        for f, z in zip(files, ex.map(integrity.zero_runs, files)):
            if z["longest"] >= integrity.MIN_RUN:
                return f.name
    return ""


def _result(checks: list[dict], files: int, minutes: int = 0) -> dict:
    states = {c["status"] for c in checks}
    verdict = "rejected" if "fail" in states else "review" if "warn" in states else "passed"
    # Tags allein sind kein Grund für die Prüfliste, wenn alles andere stimmt
    if verdict == "review" and all(c["status"] == "ok" or c["name"] == "Tags" for c in checks) \
            and any(c["name"] == "Ansage" and "genannt." in c["text"] and c["status"] == "ok" for c in checks):
        verdict = "passed"
    return {"verdict": verdict, "checks": checks, "files": files, "minutes": minutes}
