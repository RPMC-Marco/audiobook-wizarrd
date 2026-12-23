# AudioBook Wizarrd for Android

A small native app around the ABW web interface. The interface itself is loaded from **your own ABW server**, so most new
features arrive with a server update, without a new APK. The native part does what a browser tab can't: playback in the
background, offline downloads, notifications, read-along and self-updates.

Download the signed APK from the [releases](https://github.com/moritzfrey95-beep/audiobook-wizarrd/releases?q=Android-App&expanded=true)
(tags `app-v…`). Signing certificate SHA-256:
`4c7589b7db6fb76ef68991820dd683d2b15eb58f68dfacfee52367905e3a7d01`.

## What the app does

- **Server address on first start.** HTTPS, or plain HTTP only for private network addresses (10/8, 172.16/12, 192.168/16).
  Certificate errors are never ignored. Sign-in happens on your ABW server; the APK contains no credentials, and the app never
  receives an Audiobookshelf token (the server plays on behalf of the signed-in user's own Audiobookshelf account).
- **Playback** in a Media3 service (`PlaybackService`): continues with the screen locked, lock-screen and headset controls,
  speed per book, rewind after a pause, sleep timer (minutes, end of chapter, smart, fade-out, warning tone, shake to extend,
  +5 min in the notification, automatic at night), seconds back/forward and the current chapter as progress bar in the notification, and the next
  book after the end. The web interface talks to it through a
  JavaScript bridge (`window.ABWAndroid`, versioned; older apps fall back to playback in the WebView).
- **Android Auto** (`PlaybackService` as Media3 `MediaLibraryService`, `CarLibrary`, `CarShelf`): three tabs – Continue listening
  (books in progress), Next (next volume of your series, from the server's `/api/player/shelf`) and Offline (books on the
  phone). Playback screen: chapter back, seconds back/forward, play/pause and speed (1.0–2.0×). Voice search ("play … on
  AudioBook Wizarrd") looks through the three tabs. Covers come through a non-exported `CoverProvider` that grants read access
  to Android Auto only. Android Auto shows apps that are not from the Play Store only after enabling *Unknown sources*: open
  Android Auto's settings, tap the version ten times, then developer settings → *Unknown sources*.
- **Home screen widget** (`PlayerWidget`, 4 × 1): cover, title, chapter with time left and progress, seconds back, play/pause,
  seconds forward. Narrower than about 3 cells it keeps only cover and play. While playback isn't running it shows the last book,
  and play opens the app, which continues it.
- **Offline** (`OfflineStore`, `OfflineRules`): network (Wi-Fi only or also mobile data) and storage limit (3–10 GB) are asked
  once. The app asks the server for a plan (current book, then the next 3 volumes of the series, at the end of a series the first
  volume of the next one) and downloads the files with Android's DownloadManager. A book becomes "current" after 10 minutes of
  listening; follow-up volumes are added once a fifth of the current book is heard. Clean-up: finished books right away, other
  books 4 weeks after they were last played, and when the limit is full the one not played for longest – never the current
  book, planned volumes, books played in the last week or pinned books. Downloaded books play from the files, also when the
  network drops mid-stream; listening time is sent to Audiobookshelf as a local session, and waits on the device without network.
  Every finished file is checked against the size from the server, and resuming after a network drop only continues while the
  file on the server is unchanged (`ETag`/`If-Match`); otherwise, and when the server reports a new version of a book, the app
  downloads it again. If a book was listened to offline here and somewhere else in the meantime (more than 2 minutes apart),
  the interface asks where to continue.
  The app keeps its own copy of the interface, the *Listen* data and the covers of downloaded books (`ShellCache`), so
  the normal interface and player open without network. If nothing is stored yet, it shows its own list of the downloaded
  books instead; tap one to play it. When the network comes back, the app loads the interface again.
- **Backup of listening progress:** *Settings → Listening & player → Back up listening progress* saves position, finished state
  and bookmarks of all books plus listening that has not been sent yet as a JSON file in *Downloads*. Restoring happens in the
  interface, with a preview, and only takes progress that is newer than in Audiobookshelf.
- **Notifications** (`Notifier`, `NotifyJob`): WebView can't do Web Push, so the app registers its own device key with the
  server (only its hash is stored) and fetches a per-device inbox about every 15 minutes with JobScheduler. No Google services needed.
- **Nightly refresh** (`NightRefresh`): once a night after 2 a.m. the app fetches the series overview, so it is there right away in
  the morning and after a server update. Android may delay this while the phone is in deep sleep; the app then loads it when opened.
- **Read-along** (`Whisper`, `ReadAlong`, `Aligner`, `BookText`): [whisper.cpp](https://github.com/ggml-org/whisper.cpp) 1.9.5,
  arm64 with ARMv8.2 (most phones from about 2018). While the view is open, the app transcribes the audio in 30-second pieces
  ahead of the playback position, finds the spoken words in the EPUB text from the server (word triples, then word by word) and
  stores the alignment per book. Models tiny / base / small (about 32 / 60 / 190 MB) are downloaded once from Hugging Face and
  checked against a fixed SHA-256. Nothing leaves the device.
- **Updates** (`Updater`): looks for GitHub releases tagged `app-v…` in the repository set at build time, downloads the APK and
  `update.json` (`versionCode`, `versionName`, `sha256`), checks checksum, package name and version, and installs through
  PackageInstaller. Checked on demand under *Settings → App* and automatically at most every 6 hours. Android asks once whether
  the app may install updates.

Permissions: internet, network state (to reload the interface when the network returns), foreground service for media playback, notifications, start after boot (to reschedule the notification
job), and installing packages (for self-updates).

## Build

Requirements: JDK 17, Android SDK 35, NDK 27.2.12479018, CMake 3.22.1, Gradle 8.10.2 (Android Gradle Plugin 8.7.3).

Optional settings in `android/local.properties` (not in git):

```properties
abw.updateRepo=owner/repo          # GitHub repository with app-v… releases; without it the app does not look for updates
abw.applicationId=…                # own application id, only if you need one
```

```sh
cd android
gradle assembleRelease testReleaseUnitTest
zipalign -p -f 4 app/build/outputs/apk/release/app-release-unsigned.apk aligned.apk
apksigner sign --ks your-key.p12 --ks-type PKCS12 --out AudioBook-Wizarrd.apk aligned.apk
apksigner verify --print-certs AudioBook-Wizarrd.apk
```

Keep the signing key and its password outside the repository and back them up: without the same key, an installed app can't be
updated. For your own update channel, create a release with the tag `app-vX.Y`, the APK and an `update.json` like
`{"versionCode": 17, "versionName": "2.11", "sha256": "<sha256 of the APK>"}`, and raise `versionCode` for every release.
