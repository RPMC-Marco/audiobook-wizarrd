# RD Inventory — audio file matching and multi-file compatibility

**Date:** 10 December 2026 (local) / 11 December 2026 (UTC)  
**Working directory:** `D:\Cursor\projects\audiobook-wizarrd`  
**Commit:** `dev` @ **`72904ff6398f78656c4b317f7c86851334bd68a0`**  
**Production deploy:** **Not performed** (awaiting review and explicit approval)

---

## 1. Executive summary

| Item | Result |
|------|--------|
| Root cause (Beware of Chicken 6) | **Confirmed** — search required `len(selected) == len(links)`; M4B + JPG with **one** RD link → **silent `continue`** (no hit, no error) |
| Fix | Map **audio files to links in torrent order**; supplementary selected files **do not consume links**; explicit errors when mapping is incomplete |
| Matching | Internal **audio paths** used for candidate filter and **single-book hit titles**; **parent torrent title** kept for multi-book collections |
| Bundles | Unchanged **native** `scoring.score` / `bundle` pipeline; plugin only supplies correct **title**, **size**, and **downloadable audio files** |
| Scope | **`plugins/rdinventory.py`** + tests only |
| Linux regression | **670 passed** (Extension CI backend job @ `72904ff`) |

---

## 2. Diagnosis — why «Beware of Chicken 6» was missing

### 2.1 Observed production pattern (from prior live diagnostics and owner report)

| Aspect | Typical RD torrent |
|--------|-------------------|
| Contents | One **M4B** + **cover JPG** (both often still **selected**) |
| `links` array | **One** unrestricted link (audio only) |
| List/detail | `len(files selected) == 2`, `len(links) == 1` |

### 2.2 Plugin behaviour before this fix

| Step | Location | Behaviour |
|------|----------|-----------|
| Inventory list | `_matches_summary` | Could still match on torrent list title |
| Detail gate | `RDInventory.search()` ~577–580 | If `len(selected) != len(links)` → **`continue`** |
| User impact | Guided search | **No RD hit**; **no error** explaining mapping failure |
| Grab path | `_pair_files()` | Same length check → **`Dateizuordnung unklar`** if ever adopted |

**Conclusion:** Exclusion was **not** native scoring and **not** summary filtering alone; it was the **strict positional assumption** that every selected row (including JPG/TXT/NFO) has a matching link. That matches «Beware of Chicken 6» with cover + single M4B link.

«The Commander» at **100/100** fits the path where **one audio file** and **one link** already satisfied the old check.

---

## 3. Implementation (plugin only)

### 3.1 Audio ↔ link mapping — `_map_audio_links()`

1. **Equal counts** (`len(links) == len(selected)`): zip in order; keep **audio** pairs only (covers/NFO may share indices but are ignored for download).
2. **Fewer links than selected** (typical M4B + JPG): walk **selected in order**; for each **audio** file take the **next** link; **supplementary** extensions (jpg, txt, nfo, cue, pdf, …) **skip without consuming** a link.
3. **Validation:** missing link for any required audio, or leftover links → **`str` error** (not silent empty).
4. **`_pair_files()`** uses the same map, then existing **unrestrict + filename compatibility** checks (unchanged safety).

### 3.2 Candidate discovery

| Function | Role |
|----------|------|
| `_worth_detail_lookup()` | Avoids blind `/torrents/info` on every row; still probes **generic/short list titles** and token matches |
| `_matches_audio_paths()` | Applies `_matches_summary` to **selected audio basenames** |
| `_matches_candidate()` | List row **or** internal audio name |

### 3.3 Hit title for native scoring (no scoring engine changes)

| `_hit_title()` rule | `release["title"]` used by `scoring.score()` |
|---------------------|-----------------------------------------------|
| Multi-book collection (`_looks_like_collection`) | **Parent torrent name** (span / «Books 1–8» preserved) |
| Single audiobook, one mapped audio file | Prefer **descriptive audio stem** when richer than list name (e.g. Commander / compact M4B names) |
| Multi-part **one** book (several MP3s) | **Parent torrent name** |

### 3.4 Search errors vs silence

Ambiguous torrents now append errors such as:

`Real-Debrid Inventory: «…» (tid): fehlender Link für …`

instead of dropping the candidate without feedback.

### 3.5 Unchanged

- Duplicate / reservation / hash checks (`_download_blocks`, `_reserve`, `_adopted`)
- No new dependencies, scheduler, DB, frontend, or core `bundle.split` logic
- No archive extraction; no RD account mutations
- Automation settings untouched

---

## 4. Files modified

| File | Action |
|------|--------|
| `plugins/rdinventory.py` | Audio/link mapping, supplementary handling, matching, hit titles, search errors |
| `backend/tests/test_rdinventory_audio_mapping.py` | **Added** — 14 regression tests |
| `backend/tests/test_rdinventory_plugin.py` | Mock unrestrict path for audio-only link indexing; ambiguous case expects error |

**Upstream `backend/abw/**` modifications: 0**

---

## 5. Commit identifier

```
72904ff6398f78656c4b317f7c86851334bd68a0
Fix RD inventory audio-to-link mapping and multi-file matching.
```

Pushed to **`origin/dev`**.

---

## 6. Test results

### 6.1 RD Inventory suites (Windows, Python 3.13)

```text
pytest tests/test_rdinventory_plugin.py \
       tests/test_rdinventory_hardening.py \
       tests/test_rdinventory_pagination.py \
       tests/test_rdinventory_audio_mapping.py -q
64 passed
```

### 6.2 New coverage highlights (`test_rdinventory_audio_mapping.py`)

| Scenario | Asserted |
|----------|----------|
| Single M4B | Map OK |
| M4B + JPG, **one** link | Map OK; search hit; `_pair_files` OK |
| M4B + TXT/NFO/JPG, equal links | Only audio paired |
| Multiple MP3s (one book) | All audio files mapped |
| Eight M4Bs (books 1–8) | Eight pairs; **parent title**; native **`bundle` [1,8]** via `scoring.score` |
| Missing / extra links | Clear error strings |
| Internal audio filename | Hit when list name generic (`xyz`) |
| Mapping failure in search | User-visible error, not silent |
| Active download on same `client_id` | `submit()` still blocked |

### 6.3 Full Linux regression (Extension CI)

| Job | Result |
|-----|--------|
| **backend** | **670 passed**, 5 warnings |
| **baseline** | **580 passed**, 5 warnings |
| Run | [48704144461](https://github.com/RPMC-Marco/audiobook-wizarrd/actions/runs/48704144461) |

---

## 7. Plugin checksum (post-fix artifact)

**SHA-256:** `d0b6c77871a91fb227b9b231e7ef40d5d7be964d9d4d4e57142c57c444566e27`  
**File:** `plugins/rdinventory.py`

*(Production NAS still on prior deploy `76d545bb…` from pagination fix until approved.)*

---

## 8. Deployment status

| Action | Status |
|--------|--------|
| Implement + test locally | **Done** |
| Commit + CI on `dev` | **Done** |
| NAS plugin replace / ABW restart | **Not done** — per task instructions |

**Recommended post-approval check (read-only):** Guided search for catalogue **Beware of Chicken 6** — expect **one** RD inventory hit and **no** «Dateizuordnung» error; confirm scoring separately (native engine unchanged).

---

## 9. Remaining limitations

| Topic | Notes |
|-------|--------|
| **Supplementary files on RD** | JPG/NFO are **not** downloaded from RD (no link); ABS/ABW may still pick up covers from other import paths |
| **Link order edge cases** | Mapping assumes RD delivers links in **selected-file order** with non-downloadables omitted — matches live M4B+JPG behaviour; exotic hoster order may still surface as explicit mapping errors |
| **Generic list titles** | Short/generic torrent names trigger extra `/torrents/info` calls (bounded by existing inventory cap) |
| **Collections without span in parent title** | Heuristic uses numbered audio stems; very ambiguous packs may still need manual guided pick |
| **Archives (RAR/ZIP)** | Not supported without separate approval |

---

## 10. Confirmation — boundaries respected

- **No** upstream core, frontend, database, or scoring changes  
- **No** new bundle processor — multi-book flows still use native **`bundle`** after download  
- **No** production deploy or RD inventory mutations in this task  
- **No** change to automation flags on NAS  

---

## 11. Discovery and rejection policy (`dev` after `72904ff`)

Further plugin-only tuning so Guided search **sees** candidates and native scoring (plus **«Trotzdem herunterladen»**) decide action:

| Policy | Implementation |
|--------|----------------|
| Discovery over rejection | `_potentially_relevant()` + broader `_worth_detail_lookup()` |
| Unsafe mapping | Hit still listed; `errors[]` gets **`Abruf unsicher — …`**; `_pair_files()` unchanged at fetch |
| No silent mapping drops | Removed `continue` after `map_err` in `search()` |
| Scoring / manual grab | Unchanged ABW `scoring.score()` and verworfen download path |
| Safeguards | Unrestrict name check, duplicate protection, verify/import untouched |

---

## 12. Next step

Review this report. After approval, deploy the latest **`dev`** plugin to the existing NAS mount (same image pin as `RD-INVENTORY-COMPATIBILITY-FIX.md`) and run read-only Guided search acceptance for **Beware of Chicken 6** before any live grab authorization.