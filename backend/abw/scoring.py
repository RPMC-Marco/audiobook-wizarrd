"""Bewertung eines Suchtreffers gegen ein gesuchtes Buch: Punktzahl 0-100 mit Begründung."""
import re
import unicodedata
from collections import Counter
from functools import lru_cache

from . import langs

STOP = frozenset("the a an of and in to for at on der die das des dem den ein eine und von zu im am book band volume vol teil "
                 "le la les un une du et au aux tome livre".split())
JOIN = ("and", "und", "et")  # verbindet Bandtitel in einer Aufzählung
# Englische Angaben im Releasenamen einer Übersetzung (dort hiesse es Band, Teil, Folge, ungekürzt). Kennzeichen der
# übrigen Sprachen stehen in langs.py
ENGLISH = frozenset("book books unabridged abridged narrated adventure novel".split())
FOREIGN = {"svensk": "Schwedisch", "se": "Schwedisch", "espanol": "Spanisch", "spanish": "Spanisch", "es": "Spanisch",
           "french": "Französisch", "francais": "Französisch", "fr": "Französisch", "italian": "Italienisch",
           "italiano": "Italienisch", "dutch": "Niederländisch", "nl": "Niederländisch", "polish": "Polnisch",
           "pl": "Polnisch", "utgaava": "Schwedisch", "neutro": "Spanisch"}
NOT_AUDIO = re.compile(r"\b(epub|pdf|mobi|azw3?|ebook|cbz|cbr|retail epub)\b", re.I)
DRAMA = re.compile(r"\b(graphic ?audio|immersion tunnel|dramati[sz]ed|dramati[sz]ation|horspiel|hoerspiel|full cast|bbc|radio (?:drama|play)|drama|adapted"
                   r"|fiction (?:audio|sonore)|piece radiophonique)\b", re.I)
COUNT_WORD = r"(?:\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|zwei|drei|vier|funf|sechs|sieben|acht|neun|zehn" \
             r"|deux|trois|quatre|cinq|sept|huit|neuf|dix)"
# Begriffe, die auf mehrere Bände in einem Download deuten (Auswertung der Downloads 11.-17.11.2026)
MULTI_WORD = re.compile(
    r"\b(complete|collection|box ?set|boxed set|omnibus|sammlung|gesamtausgabe|"
    r"trilog(?:y|ie)|tetralog(?:y|ie)|quadrilog(?:y|ie)|pentalog(?:y|ie)|hexalog(?:y|ie)|duolog(?:y|ie)|dilogy|"
    r"sammelpack|sammelband|sammelbox|gesamtpaket|komplettpaket|komplettausgabe|"
    r"(?:complete|full|entire|whole) series|series complete|gesamte serie|komplette serie|komplette reihe|"
    r"batch|bundle|anthology|anthologie|compilation|"
    r"all " + COUNT_WORD + r" (?:books|novels|volumes|parts)|alle " + COUNT_WORD + r" (?:bande|bucher|teile|folgen)|"
    # Französisch: «Coffret», «les trois tomes»; nicht «intégrale», das meint meist «version intégrale» (ungekürzt)
    r"coffret|(?:les|tous les) " + COUNT_WORD + r" (?:tomes|livres)|"
    r"\d{1,2}[ -]in[ -]1)\b", re.I)
MULTI_RANGE = re.compile(r"\b(?:books?|band|bande|vol(?:ume)?s?|folgen?|tomes?|livres?)\s*0*(\d{1,3})\s*(?:-|to|bis|a|&)\s*0*(\d{1,3})\b", re.I)
# Ende der Kurzform eines Titels: «Star Wars: Convergence» wird «Star Wars»
HEAD_END = re.compile(r"[:(\[]| - ")
# «T01» ist in französischen Releases üblich
NUMBER = re.compile(r"(?:\b(?:book|bk|band|vol(?:ume)?|teil|bd|part|folge|tome|livre|t)\.?\s*|#\s*)0*(\d{1,3}(?:\.\d)?)\b", re.I)


NO_SEED_COUNT = {"AudioBookBay"}
# Bandangaben in Audible-Untertiteln («Chaos Rising, Book 1», «(Book II: Greater Good)»): zählen nicht als Name
SUB_NOISE = re.compile(r"\b(?:book|band|vol(?:ume)?|part|teil|folge)\s+[0-9ivxlc]+\b|[()\[\]]", re.I)
# Anzahl Bände, die ein Sammelwort nennt: eine «Duology» enthält Band 17 einer Serie nicht
PACK_SIZE = re.compile(r"\b(duolog(?:y|ie)|dilogy|trilog(?:y|ie)|tetralog(?:y|ie)|quadrilog(?:y|ie)|pentalog(?:y|ie)|hexalog(?:y|ie))\b")
PACK_COUNT = {"duo": 2, "dil": 2, "tri": 3, "tet": 4, "qua": 4, "pen": 5, "hex": 6}


def multi_range(p: str) -> bool:
    """'Books 1-5', 'Vol 6 - 8'; nicht 'Book 2 - 1-800-Starship' oder 'Book 9 - 86 Eighty-Six' (dort folgt nach dem Strich der Titel)."""
    return any(0 < int(a) < int(b) <= int(a) + 50 for a, b in MULTI_RANGE.findall(p))


def is_multi(p: str) -> bool:
    return multi_range(p) or bool(MULTI_WORD.search(p))


def title_numbers(title: str, series: str = "") -> set[str]:
    """Nummern, die zum Titel gehören ('Dungeon Diving 101'): ab drei Stellen, keine Jahreszahl, nicht aus dem Seriennamen."""
    return set(_title_numbers(title, series))


@lru_cache(maxsize=1 << 14)
def _title_numbers(title: str, series: str) -> frozenset[str]:
    own = set(re.findall(r"\d+", plain(series)))
    t = re.sub(r"\b\d+\s*(?:kbps|kbit|k|cd|mb|gb|hrs?|h|min)\b", " ", plain(re.sub(r"\(.*?\)", "", title)))
    return frozenset(n.lstrip("0") or "0" for n in re.findall(r"(?<![\d.])\d{3,4}(?![\d.])", t) if n not in own and not re.fullmatch(r"(?:19|20)\d{2}", n))


_DOTS = re.compile(r"(?<!\d)\.|\.(?!\d)|_")
_NOT_PLAIN = re.compile(r"[^a-z0-9.#&-]+")
_NOT_WORD = re.compile(r"[^a-z0-9]+")


# Zwischenspeicher: score() normalisiert dieselben Titel (Buch, Serie, andere Bände, Treffer) tausendfach
@lru_cache(maxsize=1 << 14)
def plain(text: str | None) -> str:
    t = unicodedata.normalize("NFKD", (text or "").lower().replace("ß", "ss"))
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = _DOTS.sub(" ", t)  # Punkte trennen Wörter, Dezimalnummern bleiben
    return _NOT_PLAIN.sub(" ", t.replace("’", "").replace("'", "")).strip()


@lru_cache(maxsize=1 << 14)
def _words(text: str | None) -> tuple[str, ...]:
    return tuple(w for w in _NOT_WORD.split(plain(text)) if w)


def words(text: str | None) -> list[str]:
    return list(_words(text))


def marked(lang: str, name: str, have: set[str]) -> bool:
    """Releasename als Sprache «lang» gekennzeichnet: Wörter («German», «VF»), Wortfolgen («Livre audio») oder Szene-Kürzel
    («-DE-», gross geschrieben, damit «de» als spanisches oder französisches Wort nicht zählt). Siehe langs.py."""
    x = langs.BY_CODE.get(lang)
    return bool(x) and (bool(x.words & have) or any(p in plain(name) for p in x.phrases)
                        or bool(x.tag and re.search(rf"[-.\[(]{x.tag}[-.\])]", name or "")))


@lru_cache(maxsize=1 << 14)
def _significant(text: str | None) -> frozenset[str]:
    return frozenset(w for w in _words(text) if w not in STOP and not w.isdigit())


def significant(text: str | None) -> set[str]:
    return set(_significant(text))


def coverage(wanted: set[str], have: set[str]) -> float:
    return len(wanted & have) / len(wanted) if wanted else 0.0


def num_key(n: str) -> str:
    """'03' wird '3', '0.5' bleibt '0.5' (nicht '.5'), '2.0' wird '2' wie bei seq_key."""
    whole, dot, frac = n.partition(".")
    return ((whole.lstrip("0") or "0") + dot + frac).removesuffix(".0")


NUM_WORD = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split()) if i}
NUM_WORD |= {w: str(i) for i, w in enumerate("null eins zwei drei vier funf sechs sieben acht neun zehn elf zwolf".split()) if i}
NUM_WORD |= {w: str(i) for i, w in enumerate("zero un deux trois quatre cinq six sept huit neuf dix onze douze".split()) if i}
# Ausgeschriebene Nummer nach einem Bandwort: «Book Two», «Band drei», «Tome deux»
WORD_NUMBER = re.compile(r"\b(book|band|vol(?:ume)?|teil|part|folge|tome|livre)\s+(" + "|".join(NUM_WORD) + r")\b")


def numbers(release: str, series: str = "") -> set[str]:
    """Ausdrückliche Bandnummern: 'Book 8', 'Book Two', '#4', 'Band 03' und zweistellige '02' direkt nach dem Seriennamen."""
    p = WORD_NUMBER.sub(lambda m: f"{m.group(1)} {NUM_WORD[m.group(2)]}", plain(release))
    found = {num_key(n) for n in NUMBER.findall(p)}
    key = " ".join(words(series))
    if key:
        m = re.search(re.escape(key) + r"\s+0*(\d{1,3}(?:\.\d)?)\b(?!\s*(?:kbps|k|cd|mb|gb))", " ".join(re.split(r"[^a-z0-9.]+", p)))
        if m:
            found.add(num_key(m.group(1)))
    return found


RANGE_TAIL = frozenset("mp3 m4b m4a flac audiobook audio abook ddc unabr unabridged ungekurzt german deutsch de en complete wav "
                       "french francais fr integral".split())
SPAN = r"0*(\d{1,3})\s*(?:-|to|bis|a|&)\s*0*(\d{1,3})\b(?!\s*(?:kbps|kbit|k|cd|mb|gb|hrs?|h|min))"


def span(release: str, series: str = "") -> tuple[int, int] | None:
    """Sammelband: 'Books 1-3', 'Vol 14 to 16' oder 'Serie 14-16' ergibt (14, 16)."""
    p = plain((release or "").replace("–", "-").replace("—", "-"))
    pats = [r"(?:\b(?:books?|bande?|vol(?:ume)?s?|teile?|bd|parts?|folgen?|tomes?|livres?)\.?\s*|#\s*)" + SPAN]
    key = words(series)
    if key:
        pats.append(r"\b" + r"[\s-]+".join(map(re.escape, key)) + r"[\s,-]+" + SPAN)
    for pat in pats:
        m = re.search(pat, p)
        if m and 0 < int(m.group(1)) < int(m.group(2)) <= int(m.group(1)) + 20:
            return int(m.group(1)), int(m.group(2))
    # Bereich ohne Stichwort: «Planetfall.1-4.2015», «Primal Hunter 01 - 07-AUDiOBOOK», «Series 1-9»; nicht «Resident Evil 2 - 3 Wishes»
    for m in re.finditer(r"\b[a-z]{3,}[\s,-]+0*(\d{1,2})\s*(?:-|to|bis)\s*0*(\d{1,2})\b(?!\s*(?:kbps|kbit|k|cd|mb|gb|hrs?|h|min))", p):
        a, b = int(m.group(1)), int(m.group(2))
        rest = p[m.end():].lstrip(" -")
        nxt = re.match(r"[a-z]+", rest)
        if 0 < a < b <= a + 30 and (not nxt or nxt.group(0) in RANGE_TAIL):
            return a, b
    # «The complete Set (12 books)»: Band 1 bis 12
    m = re.search(r"\b(\d{1,2})\s*(?:books|bande|bucher|novels|tomes|livres)\b", p)
    if m and 2 <= int(m.group(1)) <= 20 and MULTI_WORD.search(p):
        return 1, int(m.group(1))
    return None


def titled_span(release: str, seq_titles: dict[str, str], series: str = "") -> tuple[int, int] | None:
    """Sammelband, der seine Bände nur mit Titeln nennt («Worlds of Exile and Illusion: Rocannon's World; Planet of Exile;
    City of Illusions»): stehen die Titel von mindestens zwei aufeinanderfolgenden Bänden vollständig im Treffer, ist das
    der Bereich. Es zählen nur unverwechselbare Titel: mindestens zwei eigene Wörter (ohne Seriennamen und Zahlen), und
    kein anderer Band der Serie enthält dieselben Wörter («Rift Magus Reborn» steckt in «Rift Magus Reborn 2»,
    «Apocalypse: Quest System» und «Apocalypse: Dungeon System» teilen sich zu viel). Liefert nichts bei Lücken."""
    have = set(words(release))
    found = set()
    for k, sig, last in _distinct_titles(tuple((seq_titles or {}).items()), series):
        if re.search(rf"\b{re.escape(last)}\s+0*\d{{1,3}}\b", plain(release)):
            continue  # «[Pillars of the Earth 02]», «Weirdest Noob 02»: der Titel von Band 1 steht hier als Serienname
        if sig <= have:
            found.add(int(k))
    if len(found) < 2 or max(found) - min(found) + 1 != len(found):
        return None
    return min(found), max(found)


def subtitle_span(release: str, seq_titles: dict[str, str], series: str = "", author: str = "") -> tuple[tuple[int, int] | None, bool]:
    """Sammelband, der seine Bände nur mit Untertiteln nennt («Example Saga: Ember + Tide»): (Bereich, zählt mehrere Bände auf).
    Zählt nur für Bände mit gemeinsamem Titelanfang, der auch im Treffer steht, ohne Überschneidung der Untertitel und als Aufzählung,
    siehe _joined(): «Example Saga, Book 3: Tide (sequel to Ember)» ist Band 3 allein. Bandnummern dürfen unvollständig sein («Book 2:
    Ember + Tide»). Nennen sie einen anderen Band, oder fehlt einer dazwischen, gibt es keinen Bereich, aber auch keinen sicheren Einzelband."""
    for name in (author or "").split(","):
        if len(parts := name.split()) >= 2:  # «Tide, Ember Jones»: die Autorin ist kein Band
            release = re.sub(r"[\W_]+".join(map(re.escape, parts)), " ", release, flags=re.I)
    have = set(words(release))
    known = {k: t for k, t in (seq_titles or {}).items() if k.isdigit()}
    # Auch «Example Saga - Ember» und «Example Saga Ember» zählen als Aufzählung, einen Bereich ergeben nur Titel mit Doppelpunkt
    titles = {k: t if ":" in t else re.sub(rf"^({re.escape(series)})\s+(?:-\s+)?|\s+-\s+", lambda m: (m[1] or "") + ": ", t, count=1, flags=re.I)
              for k, t in known.items()} if series else known
    subs = shared_subtitles(tuple(titles.items()), series)
    found = {k for k, (head, sig) in subs.items() if sig <= have and head <= have and not any(
        o != k and head == h and sig & other and (sig <= other or len(sig & other) * 2 >= len(sig)) for o, (h, other) in subs.items())}
    if len(found) < 2:
        return None, False
    listed, vols = [(titles[k], *subs[k]) for k in found], sorted(map(int, found))
    nums = numbers(release, series).union(*(numbers(release, titles[k].split(":")[0]) for k in found))
    if all(_joined(release, listed, series)) and nums <= found and vols[-1] - vols[0] + 1 == len(vols) and all(titles[k] == known[k] for k in found):
        return (vols[0], vols[-1]), True
    return None, any(_joined(re.sub(r"\s[-–]\s", " + ", release), listed, series))  # auch «Book 2: Ember - Tide» ist kein sicherer Einzelband


@lru_cache(maxsize=1024)
def subtitle_volumes(titles: tuple[tuple[str, str], ...], series: str = "") -> frozenset[str]:
    """Bände, die erst der Untertitel unterscheidet: Der Anfang ist nur der Serienname oder gehört auch einem anderen Band
    («Example Saga: Blood and Tide»), nicht «Winter Lantern: A LitRPG Story» neben «Summer Bridge»."""
    ser = _significant(series)

    def head(title: str) -> frozenset[str]:
        sig = _significant(title)
        first = frozenset([w for w in _words(title) if w in sig][:len(ser)])
        return ser if ser and first == ser else _significant(HEAD_END.split(title)[0])  # auch «Example Saga Blood and Tide»

    heads = {k: head(t) for k, t in titles}
    count = Counter(heads.values())
    return frozenset(k for k, h in heads.items() if h and (count[h] > 1 or h <= ser))


def _joined(release: str, vols: list[tuple[str, frozenset, frozenset]], series: str) -> list[bool]:
    """Je Paar benachbarter Untertitel: Stehen sie als Aufzählung hintereinander («Ember + Tide», «Ember and Tide»)? Dazwischen sind nur
    Titelanfang, Serie, Füllwörter und Nummern erlaubt: nicht «Tide - Jane Ember» (Autorin) und nicht «Tide (sequel to Ember)»."""
    skip = significant(series).union(*(head for _, head, _ in vols))
    line = " ".join(w for w in _words(re.sub(r"[+&/;,]", " und ", release)) if w in JOIN or w not in STOP | skip and not w.isdigit())
    line = re.sub(rf"\b(?:{'|'.join(JOIN)})\b(?: (?:{'|'.join(JOIN)})\b)*", "+", line)
    spans = sorted(m.span() if (m := re.search(r"(?<!\S)" + r"(?: \+)? ".join(w for w in _words(t) if w in sig) + r"(?!\S)", line)) else (-1, -1)
                   for t, _, sig in vols)
    return [line[e:a] == " + " for (_, e), (a, _) in zip(spans, spans[1:])]


@lru_cache(maxsize=1024)
def shared_subtitles(titles: tuple[tuple, ...], series: str = "") -> dict:
    """Untertitel der Bände, deren Titel vor dem Doppelpunkt gleich heissen: Schlüssel -> (Wörter davor, eigene Wörter danach)."""
    heads = {k: _significant(re.split(r"[:(\[]", t)[0]) for k, t in titles}
    count = Counter(heads.values())
    out = {}
    for k, t in titles:
        sig = _significant(re.split(r"[(\[]", t.partition(":")[2])[0]) - heads[k] - _significant(series)
        if heads[k] and count[heads[k]] > 1 and sig:
            out[k] = (heads[k], sig)
    return out


@lru_cache(maxsize=1024)
def _distinct_titles(seq_titles: tuple[tuple[str, str], ...], series: str) -> tuple[tuple[str, frozenset[str], str], ...]:
    """Die unverwechselbaren Bandtitel für titled_span() mit ihren eigenen Wörtern und dem letzten Wort. Hängt nicht vom
    Treffer ab: einmal je Serie statt für jeden Treffer neu."""
    ser = significant(series)
    sigs = {k: significant(t) - ser for k, t in seq_titles if k.isdigit()}
    titles = dict(seq_titles)
    return tuple((k, frozenset(sig), (words(titles[k]) or [""])[-1]) for k, sig in sigs.items()
                 if not (len(sig) < 2 or any(o != k and sig & other and (sig <= other or len(sig & other) * 2 >= len(sig))
                                             for o, other in sigs.items())))


def bare_numbers(release: str, known: str) -> set[str]:
    """Allein stehende kleine Zahlen im Release ("LitRPG 1 - Autor"), die nicht schon zu Titel oder Serie gehören."""
    own = set(re.findall(r"\d+", plain(known)))
    p = re.sub(r"\b\d+\s*(?:kbps|kbit|k|cd|mb|gb|hrs?|h|min)\b|\b(?:19|20)\d{2}\b|\bmp3\b|\bm4[ab]\b", " ", plain(release))
    return {n.lstrip("0") or "0" for n in re.findall(r"(?<![\d.#])\b0*(\d{1,2})\b(?![\d.])", p)} - {n.lstrip("0") or "0" for n in own}


def seq_key(sequence: str | None) -> str | None:
    if not sequence:
        return None
    m = re.match(r"^\s*0*(\d+(?:\.\d)?)\s*$", sequence)
    return (m.group(1).removesuffix(".0")) if m else None


def edition_marker(series: str | None) -> str | None:
    """Serie, die eine bestimmte Fassung meint: «Harry Potter (Narrated by Stephen Fry)», «… (gelesen von X)», «… (lu par X)»,
    «BBC Radio's …». Liefert den Zusatz, der im Treffer stehen muss (Sprecher oder «BBC»), sonst None."""
    m = re.search(r"\((?:narrated|read|performed) by ([^)]+)\)|\((?:gelesen von|lu par) ([^)]+)\)", series or "", re.I)
    if m:
        return (m.group(1) or m.group(2)).strip()
    return "BBC" if re.search(r"\bBBC\b", series or "") else None


@lru_cache(maxsize=1 << 14)
def _ident(title: str, series: str) -> frozenset[str]:
    return frozenset(significant(re.sub(r"\(.*?\)", "", title)) | title_numbers(title, series))


def score(book: dict, release: dict, siblings: list[str] = ()) -> dict:
    """book: title, author, series, sequence, lang, runtime_min. release: title, size."""
    name = release["title"]
    marker = edition_marker(book.get("series"))
    book = {**book, "series": re.sub(r"\s*(?:\([^)]*\)|\[[^\]]*\])", "", book.get("series") or "").strip()}
    # Teil eines mehrteiligen Bandes («Light Bringer (1 of 3)»): die Teilnummer ist keine Bandnummer, sie zählt unten für sich
    from . import variants
    bpart, rpart = variants.part_of(book["title"]), variants.part_of(name)
    if bpart is not None or rpart is not None:
        name = variants.PART.sub(" ", name)
        book["title"] = variants.PART.sub(" ", book["title"]).strip()
    have = set(words(name))
    reasons: list[tuple[int, str]] = []
    add = lambda pts, text: reasons.append((pts, text))

    if NOT_AUDIO.search(plain(name)):
        return {"score": 0, "verdict": "verworfen", "reasons": [{"points": -100, "text": "Kein Hörbuch (E-Book oder Comic)"}]}

    full, head = significant(book["title"]), significant(HEAD_END.split(book["title"])[0])
    series = significant(book.get("series"))
    surnames = {w[-1] for a in (book.get("author") or "").split(",") if (w := words(a))}
    author_ok = bool(surnames & have)
    # Kurzform vor dem Doppelpunkt zählt nur, wenn sie mehr ist als der Serienname ("Star Wars: Convergence"),
    # kein anderer Band genauso beginnt ("Apocalypse: Fairy System") und sie nicht nur ein einzelnes Wort ohne Autor ist
    sib_heads = {frozenset(significant(HEAD_END.split(s)[0])) for s in siblings if s != book["title"]}
    head_ok = bool(head - series) and frozenset(head) not in sib_heads and (len(head) >= 2 or author_ok)
    cov = max(coverage(full, have), coverage(head, have) if head_ok else 0)
    title_is_series = bool(full) and full <= series
    if cov >= 0.5:
        add(round(40 * cov), "Titel passt" if cov >= 0.8 else "Titel passt teilweise")
    else:
        add(0, "Titel passt nicht")

    add(20 if author_ok else -15, "Autor genannt" if author_ok else "Autor nicht genannt")

    # Teilreihen («Star Wars: The Ascendancy Trilogy» Band 3 zu «Star Wars» Band 17), die der Treffer nennt
    # Es zählen die eigenen Wörter der Teilreihe, ohne Seriennamen und Sammelwort: «Ascendancy»
    subs = [(m, w, seq_key(m.get("seq"))) for m in book.get("series_more") or []
            if (w := significant(MULTI_WORD.sub(" ", plain(m["name"]))) - series) and coverage(w, have) >= 0.8]
    if series and coverage(series, have) >= 0.8:
        add(10, "Serienname genannt")
    elif subs:
        add(10, f"Teilreihe genannt ({subs[0][0]['name'][:40]})")
    want = seq_key(book.get("sequence"))
    nums = numbers(name, book.get("series") or "")
    # Sammelband "Serie 14-16": enthält er den gesuchten Band, lässt er sich nach dem Download aufteilen
    sp = span(name, book.get("series") or "")
    by_titles = False
    if not sp and (sp := titled_span(name, book.get("seq_titles") or {}, book.get("series") or "")):
        by_titles = True
    several = False  # zählt mehrere Bände auf, ohne dass sich ein Bereich ergibt
    if not sp:
        sp, several = subtitle_span(name, book.get("seq_titles") or {}, book.get("series") or "", book.get("author") or "")
        by_titles, several = bool(sp), several and not sp
    by_subtitles = False
    if by_titles:
        # Braucht die Erkennung einen Untertitel und nennt der Treffer nicht alle Bandnummern: Auswahl von Hand, nie automatisch
        vols, known = {str(n) for n in range(sp[0], sp[1] + 1)}, book["seq_titles"]
        by_subtitles = bool(vols & subtitle_volumes(tuple((k, t) for k, t in known.items() if k.isdigit()), book.get("series") or "")) \
            and not vols <= nums | bare_numbers(name, " ".join([book.get("series") or "", *known.values()]))
    bundle = sp if sp and want and want.isdigit() and sp[0] <= int(want) <= sp[1] else None
    sub_span = None
    if sp and not bundle and want:
        # «Thrawn Ascendancy Books 1-3» zählt in der Teilreihe: deren Bände 1–3 sind hier Band 15–17
        for m, _, k in subs:
            mapped = [m["map"].get(str(n)) for n in range(sp[0], sp[1] + 1)]
            if k and k.isdigit() and sp[0] <= int(k) <= sp[1] and all(x and x.isdigit() for x in mapped) \
                    and [int(x) for x in mapped] == list(range(int(mapped[0]), int(mapped[0]) + len(mapped))):
                sub_span, sp = (m["name"], sp), (int(mapped[0]), int(mapped[-1]))
                bundle = sp if sp[0] <= int(want) <= sp[1] else None
                break
    known = book.get("seq_runtimes")
    unsplittable = bool(bundle) and known is not None and not all(known.get(str(n)) for n in range(sp[0], sp[1] + 1))
    if unsplittable:
        bundle = None  # nicht alle Bände im Katalog bekannt: liesse sich nach dem Download nicht aufteilen
    # Nummer im Titel ('Dungeon Diving 101' ist Band 1): eigene zählt wie der Titel, die eines anderen Bandes verrät ihn
    tnums = title_numbers(book["title"], book.get("series") or "")
    sib_tnums = {n: s for s in siblings if s != book["title"] for n in title_numbers(s, book.get("series") or "") - tnums}
    in_release = title_numbers(name)
    title_num_ok = bool(tnums) and tnums <= in_release
    other_tnum = next((sib_tnums[n] for n in sorted(in_release) if n in sib_tnums), None)
    nums -= tnums | set(sib_tnums)
    if want and sp:
        nums = set()
    elif want and not nums:
        # Keine ausdrückliche Angabe wie "Book 2": dann zählen allein stehende Zahlen
        nums = bare_numbers(name, f"{book['title'].replace('(Book ' + want + ')', '')} {book.get('series') or ''}")
    # Gleich heissen Bände auch mit verschiedener kleiner Zahl («Narr 3», «Narr 4»), nicht mit eigener Titelnummer («Dungeon Diving 101», «102»)
    ident = lambda t: _ident(t, book.get("series") or "")
    own_ident = ident(book["title"])
    twins = [s for s in siblings if ident(s) == own_ident]
    number_ok = False
    if other_tnum:
        add(-40, f"Titel eines anderen Bandes: {other_tnum[:40]}")
    elif bundle:
        number_ok = True
        how = "nennt die Titel der Bände" if by_titles else "Band"
        if sub_span:
            add(10, f"Sammelband Band {sub_span[1][0]}–{sub_span[1][1]} der Teilreihe {sub_span[0][:40]} (hier Band {sp[0]}–{sp[1]}), "
                    f"enthält Band {want}: wird nach dem Download in Einzelbände aufgeteilt")
        else:
            add(10, f"Sammelband {how} {sp[0]}–{sp[1]}, enthält Band {want}: wird nach dem Download in Einzelbände aufgeteilt")
        if by_subtitles:
            add(0, "Nur an den Untertiteln erkannt: wird nie automatisch geladen")
    elif unsplittable:
        add(-50, f"Sammelband Band {sp[0]}–{sp[1]}: nicht alle Bände sind im Katalog bekannt, Aufteilen wäre nicht möglich")
    elif want and sp:
        add(-40, f"Sammelband Band {sp[0]}–{sp[1]}, Band {want} ist nicht dabei")
    elif want and nums:
        if want in nums:
            number_ok = True
            add(20, f"Bandnummer {want} passt")
        elif sub := next(((m, k) for m, _, k in subs if k in nums), None):
            number_ok = True
            add(20, f"Bandnummer {sub[1]} der Teilreihe {sub[0]['name'][:40]} passt")
        elif "." in want and nums == set(want.split(".")):
            # Band 5.1 heisst im Release oft «Black Witch 05 - Offenbarung - Teil 1»: Band- und Teilnummer getrennt
            number_ok = True
            add(20, f"Bandnummer {want} passt (Band {want.split('.')[0]}, Teil {want.split('.')[1]})")
        else:
            add(-40, f"Andere Bandnummer ({', '.join(sorted(nums))} statt {want})")
    elif title_num_ok:
        number_ok = True
        add(20, f"Nummer im Titel passt ({', '.join(sorted(tnums))})")
    if bundle and cov < 0.8 and (sub_span or series and coverage(series, have) >= 0.8) and author_ok:
        # Sammelband nennt Einzeltitel selten: Serie, Autor und Bereich mit dem Band bestimmen ihn eindeutig
        cov = 1.0
        reasons[0] = (40, "Serie und Autor passen, der Bereich enthält den Band")
    # Nur wenn mehr als der Serienname passt oder die Serie selbst genannt ist: «Legends of Dune, Bk 1» ist nicht «Dune: House Atreides»
    if cov < 0.8 and number_ok and head and coverage(head, have) == 1 \
            and (head - series or not series or coverage(series, have) >= 0.8) \
            and (author_ok or full <= head or want in words(HEAD_END.split(book["title"])[0])):
        # "Serie, Book 2": Serientitel plus passende Bandnummer benennt den Band eindeutig
        cov = 1.0
        reasons[0] = (40, "Serientitel und Bandnummer passen")
    other = next((s for s in siblings if s != book["title"] and (sig := significant(HEAD_END.split(s)[0]) - series - head)
                  and len(sig) >= 2 and len(sig & have) == len(sig)), None)
    if not other:
        # ganzer Titel eines anderen Bandes steht im Treffer und nennt Wörter, die der gesuchte Titel nicht hat
        other = next((s for s in siblings if s != book["title"] and (sig := significant(s)) and sig <= have and sig - series - full), None)
    if not other:
        # Name eines anderen Bandes nur im Untertitel bei Audible («Star Wars: Thrawn Ascendancy» mit «Chaos Rising, Book 1»)
        own_sub = significant(SUB_NOISE.sub(" ", book.get("subtitle") or ""))
        other = next((t for t, sub in (book.get("sib_subtitles") or {}).items() if (sig := significant(SUB_NOISE.sub(" ", sub)) - series - full - own_sub)
                      and (len(sig) >= 2 or len(next(iter(sig))) >= 6) and sig <= have), None)
    if other and not number_ok:
        add(-40, f"Titel eines anderen Bandes: {other[:40]}")
    elif twins and not number_ok:
        add(-30, "Die Bände dieser Serie heissen gleich, und die Bandnummer ist im Treffer nicht erkennbar")
    elif title_is_series and not number_ok and want not in (None, "1"):
        add(-15, "Titel gleich Serienname, Bandnummer nicht erkennbar")

    # Gekennzeichnete Sprachen des Treffers. Englisch ist der Normalfall und hat kein Kennzeichen; nennt die Quelle Englisch,
    # zieht das weiter unten ab
    tagged = [x for x in langs.LANGS if x.code != "en" and (marked(x.code, name, have) or release.get("language") == x.code)]
    joined = " ".join(sorted(have))
    me = langs.BY_CODE.get(book["lang"])
    # die gesuchte Sprache ist keine «andere Sprache» (französische Bücher: «French», «FR» im Namen)
    own = me.name if me else None
    foreign = next((v for k, v in FOREIGN.items() if v != own and k not in full and (k in have or (len(k) >= 6 and k in joined))), None)
    other_lang = next((x for x in tagged if x is not me), None)
    if foreign:
        add(-60, f"Andere Sprache: {foreign}")
    elif not me:
        pass
    elif other_lang:
        add(-40, f"{other_lang.name}e Ausgabe, gesucht ist {me.name}")
    elif me.code == "en":
        context = set(words(" ".join(str(book.get(k) or "") for k in ("title", "series", "author"))))
        small = next(((x, hits) for x in langs.LANGS if (hits := sorted(x.small & have - context))), None)
        if small:
            add(-40, f"{small[0].name}e Wörter im Namen ({', '.join(small[1])}), gesucht ist Englisch")
    elif me in tagged:
        add(10, f"Als {me.adj} gekennzeichnet")
    elif book.get("same_title_other_lang"):
        add(-30, f"Titel wie in der englischen Fassung und nicht als {me.adj} gekennzeichnet")
    elif eng := sorted(ENGLISH & have - set(words(book["title"] + " " + (book.get("series") or "")))):
        # «Syl: Diffusion, Book 3 - Lunadea [M4B]» für die deutsche Ausgabe: die Serien beider Sprachen sind nicht immer verknüpft
        add(-30, f"Englische Angaben im Namen ({', '.join(eng)}) und nicht als {me.adj} gekennzeichnet")
    else:
        add(-5, "Sprache nicht gekennzeichnet")

    p = plain(name)
    if DRAMA.search(p) and not book.get("drama_series") and not DRAMA.search(plain(book["title"] + " " + (book.get("series") or ""))):
        add(-25, "Hörspiel- oder Sonderfassung")
    if book.get("want_narr"):
        # Sprecher-Fassung: Sprecher genannt gibt Punkte, ein Sprecher einer anderen Fassung zieht ab
        last = lambda n: (words(n) or [""])[-1]
        other = next((o for o in book.get("other_narrs") or [] if last(o) and last(o) in have and last(o) != last(book["want_narr"])), None)
        if last(book["want_narr"]) in have:
            add(10, f"Sprecher genannt ({book['want_narr']})")
        elif other:
            add(-30, f"Andere Fassung: gelesen von {other}, gesucht ist {book['want_narr']}")
        elif book.get("variant") or book.get("other_narrs"):
            # auch die Hauptfassung, wenn es Fassungen anderer Sprecher gibt (Harry Potter 19.11.: «(English Audiobook)
            # (book 2)» war Stephen Fry statt Jim Dale): ohne Sprecher nie automatisch, nur unter «Treffer wählen»
            add(-25, f"Gesucht ist die Fassung von {book['want_narr']}, der Sprecher ist im Treffer nicht genannt")
        marker = None
    if marker:
        # bestimmte Fassung gesucht: ohne Sprecher bzw. «BBC» im Treffer ist es vermutlich eine andere
        if words(marker)[-1] in have:
            add(10, f"Fassung genannt ({marker})")
        else:
            add(-25, f"Gesucht ist die Fassung «{marker}», sie ist im Treffer nicht genannt")
    if re.search(r"(?<!un)\babridged\b|(?<!un)\bgek(?:ue|u)?rzt\b|\babregee?\b", p):
        # nie automatisch: höchstens «unsicher», auch wenn sonst alles passt
        add(-25, "Gekürzte Fassung")
    # «The Complete Story … Book 5 - Order of the Phoenix» ist ein Einzelband aus einer Reihe: nur das Wort zählt dann nicht
    single = number_ok and cov >= 0.8 and not sp and not multi_range(p)
    # Gesamtausgabe dieser Serie ohne Bandangabe («Complete Series», Autor genannt): enthält den Band vermutlich.
    # Bewusst unsicher statt verworfen, nie automatisch; die Ankunftsprüfung erkennt den Sammelband an der Laufzeit
    # Gilt für die Serie selbst und jede Teilreihe des Buches, wenn der Band in den Umfang passt, den der Treffer nennt:
    # eine «Trilogy» der Teilreihe enthält deren Band 3, aber nicht Band 17 der ganzen Serie
    size = (m := PACK_SIZE.search(p)) and PACK_COUNT[m.group(1)[:3]]
    named = ([want] if series and coverage(series, have) >= 0.8 else []) + [k for _, _, k in subs]
    whole = any(not (size and n and n.isdigit() and int(n) > size) for n in named)
    # Eine andere Reihe desselben Autors im Namen («The Hand of Thrawn Duology» bei der «Ascendancy Trilogy»): nicht dieser Band.
    # Mindestens zwei eigene Wörter: Audible führt manche Serie unter zweitem Namen («A Hercule Poirot Mystery»)
    own_words = series | {w for _, ws, _ in subs for w in ws} | {w for m in book.get("series_more") or [] for w in significant(m["name"])}
    foreign_pack = next((n for n in book.get("other_series") or [] if (d := significant(re.sub(r"\(.*?\)", " ", n.split(" - ")[0])) - own_words)
                         and len(d) >= 2 and d <= have and d - full), None) if is_multi(p) and not bundle else None
    gesamt = not bundle and not sp and not multi_range(p) and bool(MULTI_WORD.search(p)) and not is_multi(plain(book["title"])) \
        and not single and whole and author_ok and not other and not foreign_pack \
        and not (want and nums and want not in nums and not number_ok)
    if foreign_pack:
        add(-40, f"Gesamtausgabe einer anderen Reihe des Autors: {foreign_pack[:50]}")
    elif gesamt:
        if reasons[0][0] < 30:
            reasons[0] = (30, "Gesamtausgabe der Serie, der Titel des Bandes steht nicht im Treffer")
        add(0, "Gesamtausgabe ohne Bandangabe: wird nach dem Download an der Laufzeit erkannt und aufgeteilt, nie automatisch geladen")
    elif not bundle and is_multi(p) and not is_multi(plain(book["title"])) and not single:
        add(-40, "Sammelband mit mehreren Büchern")

    size, runtime = release.get("size") or 0, book.get("runtime_min") or 0
    if bundle:
        # Grösse und Laufzeit gelten für alle Bände des Sammelbands zusammen
        parts = [(book.get("seq_runtimes") or {}).get(str(n)) for n in range(sp[0], sp[1] + 1)]
        runtime = sum(parts) if all(parts) else 0
    whole = runtime
    if size and runtime:
        rate = size / 1e6 / runtime
        if rate < 0.15:
            add(-40, f"Zu klein für {runtime // 60} h Laufzeit ({round(size / 1e6)} MB)")
        elif rate < 0.25 or rate > 4:
            add(-10, "Grösse ungewöhnlich für die Laufzeit")
        else:
            add(10, "Grösse passt zur Laufzeit")

    if release.get("language") == "en" and book["lang"] != "en":
        add(-60, "Die Quelle nennt Englisch als Sprache")
    if release.get("runtime_min") and whole:
        diff = release["runtime_min"] - whole
        if abs(diff) <= max(5, whole * 0.03):
            add(10, "Laufzeit laut Quelle passt zu Audible")
        elif abs(diff) > 60:
            add(-40, f"Laufzeit laut Quelle weicht um {abs(diff)} Minuten ab")
    if release.get("links_unclear"):
        add(-30, "Mehrere Download-Links, Zuordnung unklar")

    # Manche Indexer melden über Prowlarr immer "1 Seeder" (AudioBookBay): die Zahl sagt nichts und zählt nicht
    if "seeders" in release and release.get("indexer") not in NO_SEED_COUNT:
        if not release["seeders"]:
            add(-40, "Keine Seeder, der Torrent ist wahrscheinlich tot")
        elif release["seeders"] < 3:
            add(-5, f"Nur {release['seeders']} Seeder")

    if bpart is not None:
        if rpart == bpart:
            add(10, f"Teil {bpart} passt")
        elif rpart is not None:
            add(-40, f"Anderer Teil ({rpart} statt {bpart})")
        else:
            add(-15, f"Teil {bpart} ist im Treffer nicht genannt")
    elif rpart is not None:
        add(-30, f"Nur Teil {rpart} eines Bandes")
    if book.get("variant") in variants.DRAMA_LABELS and not DRAMA.search(p):
        add(-30, f"Gesucht ist die Fassung «{book['variant']}», der Treffer ist nicht als Hörspiel gekennzeichnet")

    if several:
        add(0, "Zählt mehrere Bände auf, aber Untertitel und Bandnummern ergeben keinen klaren Bereich: wird nie automatisch geladen")
    total = max(0, min(100, sum(pts for pts, _ in reasons)))
    heavy = any(pts <= -25 for pts, _ in reasons)
    if total >= 70 and cov >= 0.8 and not heavy and (author_ok or number_ok) and not gesamt and not by_subtitles and not several:
        verdict = "sicher"  # gilt auch für Sammelbände: sie werden nach dem Download aufgeteilt
    elif total >= 40 and not any(pts <= -40 for pts, _ in reasons):
        verdict = "unsicher"
    else:
        verdict = "verworfen"
    return {"score": total, "verdict": verdict, "bundle": list(bundle) if bundle else None,
            "reasons": [{"points": pts, "text": text} for pts, text in reasons]}
