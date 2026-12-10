"""Rank Audible candidates. Does not call Quick Match and does not write."""
from __future__ import annotations

import re
from pathlib import Path

from abw import asinmatch, config, db

# Preferred shop first. Other regions may identify a recording; they are not forced onto a different one.
REGIONS = ("ca", "us", "uk", "au", "de", "fr")


def _abridged_text(text: str | None) -> bool | None:
    t = (text or "").casefold()
    if any(w in t for w in ("unabridged", "ungekürzt", "ungekurzt")):
        return False
    if any(w in t for w in ("abridged", "gekürzt", "gekurzt")):
        return True
    return None


def _people(text: str | None) -> set[str]:
    return {db.norm(p) for p in re.split(r"[,&;/]", text or "") if db.norm(p)}


def folder_note(rel_path: str | None, cand: dict) -> str | None:
    """Last path segment only. A hint, never extra points."""
    if not rel_path:
        return None
    base = Path(rel_path).name
    tokens = {db.norm(w) for w in re.split(r"[^\w]+", base) if db.norm(w)}
    series = db.norm((cand.get("series") or [{}])[0].get("title") if cand.get("series") else "")
    title = db.norm(cand.get("title"))
    if tokens & ({series, title} - {""}):
        return "folder name agrees"
    return None


def classify(book: dict, cand: dict, points: int, why: list[str], second_points: int | None, abridged: bool | None) -> dict:
    reasons = list(why)
    book_abr = _abridged_text(f"{book.get('title') or ''} {book.get('subtitle') or ''}")
    if abridged is not None and book_abr is not None and abridged != book_abr:
        reasons.append("abridgement differs")
        return {"verdict": "reject", "equivalent": False, "reasons": reasons}
    if points <= -99 or "Titel anders" in why:
        return {"verdict": "reject", "equivalent": False, "reasons": reasons}
    diff = asinmatch.duration_diff(book.get("runtime_min"), cand.get("runtime_length_min"))
    if diff is not None and diff > 0.10:
        return {"verdict": "reject", "equivalent": False, "reasons": reasons}
    title_ok = "Titel gleich" in why
    narr_conflict = "Sprecher anders" in why
    duration_tight = diff is not None and diff <= 0.02
    # Title equality is required. A close runtime by itself is not a match.
    equivalent = title_ok and not narr_conflict and duration_tight and points >= asinmatch.SURE
    if book.get("narrator") and not (cand.get("narrators") or []):
        equivalent = False
    margin_ok = second_points is None or points - second_points >= asinmatch.MARGIN
    if equivalent and margin_ok:
        verdict = "high"
    elif equivalent and not margin_ok:
        verdict = "ambiguous"
        equivalent = False
    elif points >= asinmatch.HINT and "Titel anders" not in why and (diff is None or diff <= 0.10):
        verdict = "review"
    else:
        verdict = "reject"
    return {"verdict": verdict, "equivalent": equivalent and verdict == "high", "reasons": reasons}


def rank(book: dict, found: list[dict]) -> list[dict]:
    scored = []
    for item in found:
        product = item["product"]
        pts, why = asinmatch.score(book, product)
        scored.append((pts, why, item, product))
    scored.sort(key=lambda row: -row[0])
    out = []
    for i, (pts, why, item, product) in enumerate(scored):
        second = scored[i + 1][0] if i + 1 < len(scored) else None
        # Margin is against the next candidate overall, not only the same region.
        decision = classify(book, product, pts, why, second, item.get("abridged"))
        hint = folder_note(book.get("rel_path"), product)
        if hint:
            decision["reasons"] = decision["reasons"] + [hint]
        series = (product.get("series") or [{}])[0]
        out.append({
            "region": item.get("region"),
            "asin": product.get("asin"),
            "title": product.get("title"),
            "author": ", ".join(a.get("name") or "" for a in product.get("authors") or []),
            "narrator": ", ".join(n.get("name") or "" for n in product.get("narrators") or []),
            "language": product.get("language"),
            "publisher": item.get("publisher"),
            "runtime_min": product.get("runtime_length_min"),
            "series": series.get("title"),
            "sequence": series.get("sequence"),
            "abridged": item.get("abridged"),
            "points": pts,
            **decision,
            "original_asin": book.get("asin"),
        })
    return out


def proposal(book: dict, ranked: list[dict]) -> dict:
    original = book.get("asin")
    ca_good = [r for r in ranked if r["region"] == "ca" and r["equivalent"]]
    ca_other = [r for r in ranked if r["region"] == "ca" and not r["equivalent"]]
    other_good = [r for r in ranked if r["region"] != "ca" and r["equivalent"]]
    base = {"original_asin": original, "apply": False, "mode": "preview"}
    if ca_good:
        top = ca_good[0]
        action = "propose_canadian" if top["asin"] != original else "keep"
        return {**base, "action": action, "proposed_asin": top["asin"], "candidate": top,
                "note": "Canadian recording matches. Replacement still requires a later approval."}
    if ca_other and other_good:
        return {**base, "action": "canadian_recording_differs", "proposed_asin": None, "candidate": other_good[0],
                "note": "A Canadian listing was found and it is not the same recording. The original identifier is unchanged."}
    if other_good:
        return {**base, "action": "review_other_region", "proposed_asin": None, "candidate": other_good[0],
                "note": "An equivalent recording was found outside Canada. No Canadian replacement is proposed."}
    return {**base, "action": "no_equivalent", "proposed_asin": None, "candidate": ranked[0] if ranked else None,
            "note": "No equivalent recording."}


def changes(book: dict, cand: dict | None) -> list[dict]:
    if not cand:
        return []
    fields = (
        ("asin", book.get("asin"), cand.get("asin")),
        ("title", book.get("title"), cand.get("title")),
        ("author", book.get("author"), cand.get("author")),
        ("narrator", book.get("narrator"), cand.get("narrator")),
        ("series", book.get("series"), cand.get("series")),
        ("sequence", book.get("sequence"), cand.get("sequence")),
        ("runtime_min", book.get("runtime_min"), cand.get("runtime_min")),
        ("publisher", None, cand.get("publisher")),
        ("language", config.AUDIBLE_LANG.get(book.get("lang") or "", ""), cand.get("language")),
    )
    out = []
    for name, old, new in fields:
        if new is None or old == new:
            continue
        out.append({"field": name, "from": old, "to": new})
    return out


def catalogue(book: dict) -> list[dict]:
    """Cross-region product search. Tests replace this. It does not select a first hit for writing."""
    import httpx
    from abw import audible
    author = book.get("author") or ""
    query = " ".join(x for x in (book.get("title"), author) if x)[:120]
    found: list[dict] = []
    seen = set()
    asins = [book["asin"]] if book.get("asin") and len(str(book["asin"])) == 10 else []
    for region in REGIONS:
        site = config.REGIONS[region][0]
        base = f"https://api.{site}/1.0/catalog/products"
        try:
            resp = httpx.get(base, params={"keywords": query, "num_results": 10, "response_groups": audible.GROUPS}, timeout=30)
            products = resp.json().get("products") or [] if resp.status_code == 200 else []
        except httpx.HTTPError:
            products = []
        for asin in asins:
            try:
                one = httpx.get(f"{base}/{asin}", params={"response_groups": audible.GROUPS}, timeout=30)
                if one.status_code == 200 and one.json().get("product"):
                    products.append(one.json()["product"])
            except httpx.HTTPError:
                pass
        for p in products:
            key = (region, p.get("asin"))
            if not p.get("asin") or key in seen:
                continue
            seen.add(key)
            fmt = (p.get("format_type") or "").casefold()
            found.append({
                "region": region,
                "publisher": p.get("publisher_name") or p.get("publisher"),
                "abridged": True if "abridged" in fmt and "unabridged" not in fmt else False if "unabridged" in fmt else None,
                "product": p,
            })
    return found
