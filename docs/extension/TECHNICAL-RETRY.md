# Shelved technical-retry patch

Until **ext-v0.3.4** this fork treated a download that failed **before audio checks** as retryable by hand, without the upstream `retry=True` flag. Automatic search still skipped those GUIDs. Verification failures, explicit rejections, and “no longer at the indexer” (HTTP 404/410) stayed blocked.

That core patch is **shelved** from **ext-v0.3.5**. Live behaviour is upstream 0.36.0.

## Where the old code lives

It is not deleted from Git. Look at annotated tag **`ext-v0.3.4`** (`fd231ab`):

```text
git show ext-v0.3.4:backend/abw/search.py
git show ext-v0.3.4:backend/tests/test_technical_retry.py
git log -S technical_failure -- backend/abw/search.py
```

Do not copy it back into the fork as a permanent patch. If the native flow is not enough in real use, prefer a small upstream contribution.

## Native 0.36.0 behaviour (what we run now)

| Situation | Native result |
|---|---|
| Technical transfer failure (`state=failed`, no `checks`) | GUID is in `rejected_reasons`. Listed as **verworfen**. `grab()` raises `AlreadyRejected` unless `retry=True`. Automatic search will not start it. |
| Content verification failure (`failed`/`rejected` with `checks`) | Same block. |
| Manual retry | UI **Trotzdem herunterladen** / API `retry=true`. History row is kept; a new download row is created. |
| Hand-rejected hit (`book_reject`) | Score penalty; never auto-started. |
| HTTP 404/410 at submit | Stored as `failed` and blocked like any other failure. |
| Transient HTTP 503 at submit | No download row; the GUID is not blocked. |
| Automatic retry loop | None. Failed GUIDs stay blocked until a person uses `retry=True` or a different GUID is chosen. |

RD Inventory still has its **own** adopt-layer rule: a technical fetch failure for that torrent/book may be submitted again from the plugin. That is not the shelved `search.py` patch. Core search still requires `retry=True` for a GUID already stored as `failed`.
