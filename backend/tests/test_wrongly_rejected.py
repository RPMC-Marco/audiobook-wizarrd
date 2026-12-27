"""Fälschlich verworfene Downloads: E-Books mit gleichem Untertitel je Band oder nur dem Untertitel, Hörbücher mit eigener Nummer im Titel."""
from abw import ebook, scoring, verify


def _book(title, series, seq, author, lang="en"):
    return {"id": 1, "title": title, "series": series, "sequence": seq, "author": author, "lang": lang}


def _meta(title, author, lang="en"):
    return {"title": title, "authors": [author], "language": lang}


def test_nachbarband_mit_gleichem_untertitel():
    b = _book("The Primal Hunter 3", "The Primal Hunter", "3", "Zogarth")
    sib = ["The Primal Hunter 9: A LitRPG Adventure", "The Primal Hunter 2"]
    assert ebook.mismatch(b, _meta("The Primal Hunter 3: A LitRPG Adventure", "Zogarth"), sib) is None
    assert "anderer Band" in ebook.mismatch(b, _meta("The Primal Hunter 9: A LitRPG Adventure", "Zogarth"), sib)
    assert "anderer Band" in ebook.mismatch(b, _meta("The Primal Hunter: A LitRPG Adventure", "Zogarth"), sib)


def test_erster_band_ohne_nummer():
    b = _book("Magus Reborn", "Magus Reborn", "1", "Extra26")
    sib = ["Magus Reborn 2: A Progression Fantasy Adventure"]
    ok = _meta("Magus Reborn: A Progression Fantasy Adventure", "Extra26")
    assert ebook.mismatch(b, ok, sib, seq_ok=True) is None
    assert ebook.mismatch(b, ok, sib, seq_ok=False)  # der Treffer nannte die Nummer nicht: bleibt offen
    assert ebook.mismatch({**b, "title": "Magus Reborn 3", "sequence": "3"}, ok, sib, seq_ok=True)


def test_epub_nennt_nur_den_untertitel():
    b = _book("Overlord, Vol. 1 (light novel)", "Overlord", "1", "Kugane Maruyama")
    m = _meta("The Undead King", "Kugane Maruyama")
    rel = "Kugane Maruyama - [Overlord 01] - The Undead King (epub)"
    sib = ["Overlord, Vol. 2 (light novel)"]
    assert ebook.mismatch(b, m, sib, True, rel) is None
    assert "Titel" in ebook.mismatch(b, m, sib, True)  # ohne Treffername kein Beleg
    assert "Titel" in ebook.mismatch(b, m, sib, True, rel.replace("01", "02"))
    assert "Titel" in ebook.mismatch(b, _meta("The Dark Warrior", "Kugane Maruyama"), sib, True, rel)
    assert "Titel" in ebook.mismatch(b, _meta("The Undead King", "Jemand Anders"), sib, True, rel)
    assert "Titel" in ebook.mismatch(b, m, ["Overlord: The Undead King"], True, rel)
    assert "Titel" in ebook.mismatch(b, m, sib, True, "Kugane Maruyama - [Overlord 01-03] - The Undead King (epub)")


def _nums(book, tag, siblings=()):
    return verify._own_numbers(book, tag, scoring.numbers(tag, book["series"]), book["sequence"], siblings)


def test_nummer_im_eigenen_titel_ist_keine_bandnummer():
    b = _book("The End of Insanity: Part 2", "Outcast In Another World Series", "7", "KamikazePotato")
    assert not _nums(b, "The End of Insanity: Part 2 (Unabridged)")
    assert _nums(b, "The End of Insanity: Part 1") == {"1"}
    c = _book("Classroom of the Elite: Year 3, Vol. 1", "Classroom of the Elite", "30", "Syougo Kinugasa")
    assert not _nums(c, "Classroom of the Elite Year 3, Vol. 01")
    assert _nums(c, "Classroom of the Elite Year 2, Vol. 01") == {"1"}


def test_andere_zaehlung_bei_einmaligem_titel():
    b = _book("Das Schwert der Vorsehung", "The Witcher Prequel", "3", "Andrzej Sapkowski", "de")
    assert not _nums(b, "Das Schwert der Vorsehung (The Witcher Prequel 2)", ["Der letzte Wunsch"])
    assert _nums(b, "Der letzte Wunsch (The Witcher Prequel 2)", ["Der letzte Wunsch"]) == {"2"}
    assert _nums(b, "Das Schwert der Vorsehung (The Witcher Prequel 2)", ["Das Schwert der Vorsehung 2"]) == {"2"}


def test_tag_nummer_bei_mehrtaegigem_hoerspiel():
    b = _book("Das Sherlock Holmes Ostern-Spezial", "Spinalonga", "2", "Arthur Conan Doyle", "de")
    assert not _nums(b, "Die Judasmorde - Das Sherlock Holmes Ostern-Spezial, Tag 2 (Teil 1)", [b["title"]])
    assert _nums(b, "Die Judasmorde - Das Sherlock Holmes Ostern-Spezial, Tag 3 (Teil 1)", [b["title"]]) == {"1"}
