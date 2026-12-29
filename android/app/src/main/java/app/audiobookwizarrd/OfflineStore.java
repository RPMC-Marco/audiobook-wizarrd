package app.audiobookwizarrd;

import android.app.DownloadManager;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.StatFs;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Offline-Bücher: Einstellungen aus dem Assistenten, Downloads über den DownloadManager von Android (setzt bei
 *  Netzwechsel selbst fort), Löschregeln aus OfflineRules und offline Gehörtes, das beim nächsten Netz zum Server geht.
 *  Alles liegt in SharedPreferences «offline», die Dateien im App-Ordner unter books/<Buch>. */
final class OfflineStore {
    private OfflineStore() { }
    static final long GB = 1_000_000_000L;
    /** Platz, der auf dem Gerät frei bleiben soll. */
    static final long RESERVE = 500_000_000L;
    private static final ExecutorService worker = Executors.newSingleThreadExecutor();
    private static final Object lock = new Object();
    private static final SecureRandom random = new SecureRandom();

    private static SharedPreferences prefs(Context c) { return c.getApplicationContext().getSharedPreferences("offline", Context.MODE_PRIVATE); }
    private static JSONObject read(Context c, String key) {
        try { return new JSONObject(prefs(c).getString(key, "{}")); } catch (JSONException e) { return new JSONObject(); }
    }
    private static void write(Context c, String key, Object value) { prefs(c).edit().putString(key, value.toString()).apply(); }

    // ---------- Einstellungen ----------

    /** «wifi», «any» oder null, solange im Assistenten nichts gewählt ist. */
    static String network(Context c) {
        String n = read(c, "settings").optString("network", "");
        return "wifi".equals(n) || "any".equals(n) ? n : null;
    }
    static int limitGb(Context c) { return Math.max(3, Math.min(10, read(c, "settings").optInt("limitGb", 5))); }
    static boolean configured(Context c) { return network(c) != null && read(c, "settings").has("limitGb"); }
    static void saveSetup(Context c, String network, int limitGb) {
        synchronized (lock) {
            JSONObject s = read(c, "settings");
            try {
                if ("wifi".equals(network) || "any".equals(network)) s.put("network", network);
                if (limitGb >= 3 && limitGb <= 10) s.put("limitGb", limitGb);
            } catch (JSONException ignored) { return; }
            write(c, "settings", s);
        }
    }

    static File root(Context c) {
        File dir = c.getExternalFilesDir("books");
        return dir != null ? dir : new File(c.getFilesDir(), "books");
    }
    static File dir(Context c, int bookId) { return new File(root(c), String.valueOf(bookId)); }

    // ---------- Bücher ----------

    private static JSONObject books(Context c) { return read(c, "books"); }
    private static JSONObject entry(Context c, int id) { return books(c).optJSONObject(String.valueOf(id)); }
    private static void put(Context c, JSONObject entry) {
        JSONObject all = books(c);
        try { all.put(String.valueOf(entry.optInt("id")), entry); } catch (JSONException ignored) { return; }
        write(c, "books", all);
    }

    /** Vollständig geladenes Buch mit Dateien, Kapiteln und letzter Position, sonst null. */
    static JSONObject ready(Context c, int id) {
        synchronized (lock) {
            refresh(c);
            JSONObject e = entry(c, id);
            if (e == null || !"done".equals(e.optString("state"))) return null;
            JSONArray tracks = e.optJSONArray("tracks");
            if (tracks == null || tracks.length() == 0) return null;
            for (int i = 0; i < tracks.length(); i++) {
                File f = new File(tracks.optJSONObject(i).optString("file"));
                if (!f.isFile()) return null;
            }
            return e;
        }
    }

    /** Fertig geladene Bücher, zuletzt gehörtes zuerst (für Android Auto). */
    static List<JSONObject> readyBooks(Context c) {
        List<JSONObject> out = new ArrayList<>();
        synchronized (lock) {
            JSONObject all = books(c);
            for (Iterator<String> it = all.keys(); it.hasNext(); ) {
                JSONObject e = all.optJSONObject(it.next());
                if (e != null && ready(c, e.optInt("id")) != null) out.add(e);
            }
        }
        out.sort((a, b) -> Long.compare(b.optLong("lastPlayedAt", b.optLong("downloadedAt", 0)), a.optLong("lastPlayedAt", a.optLong("downloadedAt", 0))));
        return out;
    }

    /** Merkt sich Position und Zeitpunkt; zählt für «zuletzt gehört» in den Löschregeln. */
    static void played(Context c, int id, long positionMs) {
        synchronized (lock) {
            JSONObject e = entry(c, id);
            if (e == null) return;
            try { e.put("lastPlayedAt", System.currentTimeMillis()); e.put("positionMs", positionMs); } catch (JSONException ignored) { return; }
            put(c, e);
        }
    }
    /** Das aktuelle Buch für den Plan: das zuletzt lange genug gehörte, nicht jedes kurz angespielte. */
    static int lastBook(Context c) { return prefs(c).getInt("lastBook", 0); }

    /** Gehörte Zeit zählen (aus der Wiedergabe, etwa alle 10 s). Ein anderes Buch als das aktuelle wird erst nach
     *  OfflineRules.SWITCH_MS zum aktuellen; bis dahin bleibt der Plan beim bisherigen Buch. Liefert true, wenn der
     *  Abgleich jetzt laufen soll: neues aktuelles Buch, oder das aktuelle hat den Anteil für die nächsten Bände erreicht. */
    static boolean heard(Context c, int id, long elapsedMs, long positionMs, long lengthMs) {
        if (id <= 0) return false;
        synchronized (lock) {
            SharedPreferences p = prefs(c);
            boolean ahead = lengthMs > 0 && positionMs >= OfflineRules.AHEAD_FROM * lengthMs && p.getInt("aheadBook", 0) != id;
            if (id == lastBook(c)) {
                if (ahead) p.edit().putInt("aheadBook", id).apply();
                return ahead;
            }
            long ms = (p.getInt("trial", 0) == id ? p.getLong("trialMs", 0) : 0) + Math.max(0, elapsedMs);
            if (ms < OfflineRules.SWITCH_MS) { p.edit().putInt("trial", id).putLong("trialMs", ms).apply(); return false; }
            // Lange genug gehört: wird zum aktuellen Buch und darf wieder geladen werden, auch wenn es von Hand gelöscht wurde
            Set<String> d = new HashSet<>(p.getStringSet("dismissed", Collections.emptySet()));
            d.remove(String.valueOf(id));
            SharedPreferences.Editor e = p.edit().putInt("lastBook", id).putStringSet("dismissed", d).remove("trial").remove("trialMs");
            if (ahead) e.putInt("aheadBook", id);
            e.apply();
            return true;
        }
    }

    private static List<Integer> dismissed(Context c) {
        List<Integer> out = new ArrayList<>();
        for (String s : prefs(c).getStringSet("dismissed", Collections.emptySet())) {
            try { out.add(Integer.parseInt(s)); } catch (NumberFormatException ignored) { /* alter Eintrag */ }
        }
        return out;
    }

    /** Von Hand gelöscht: die App lädt das Buch erst wieder, wenn es erneut lange genug gespielt wird. */
    static void dismiss(Context c, int id) {
        Set<String> d = new HashSet<>(prefs(c).getStringSet("dismissed", Collections.emptySet()));
        d.add(String.valueOf(id));
        prefs(c).edit().putStringSet("dismissed", d).apply();
    }

    static void markFinished(Context c, int id) {
        synchronized (lock) {
            JSONObject e = entry(c, id);
            if (e == null) return;
            try { e.put("finished", true); } catch (JSONException ignored) { return; }
            put(c, e);
        }
    }

    static void setPinned(Context c, int id, boolean pinned) {
        synchronized (lock) {
            JSONObject e = entry(c, id);
            try {
                if (e == null) {
                    if (!pinned) return;
                    // Noch nicht geladen: der nächste Abgleich lädt es
                    e = new JSONObject().put("id", id).put("state", "wanted");
                }
                e.put("pinned", pinned);
            } catch (JSONException ignored) { return; }
            put(c, e);
        }
    }

    /** Von Hand verlangt, ohne Anheften: der nächste Abgleich lädt das Buch, die Aufräumregeln gelten weiter. */
    static void request(Context c, int id) {
        synchronized (lock) {
            Set<String> d = new HashSet<>(prefs(c).getStringSet("dismissed", Collections.emptySet()));
            d.remove(String.valueOf(id));
            prefs(c).edit().putStringSet("dismissed", d).apply();
            JSONObject e = entry(c, id);
            try {
                if (e == null) e = new JSONObject().put("id", id);
                e.put("manual", true).put("state", "wanted").put("error", "");
            } catch (JSONException ignored) { return; }
            put(c, e);
        }
    }

    static void delete(Context c, int id) {
        synchronized (lock) {
            JSONObject e = entry(c, id);
            if (e != null) {
                JSONArray tracks = e.optJSONArray("tracks");
                DownloadManager dm = (DownloadManager) c.getSystemService(Context.DOWNLOAD_SERVICE);
                for (int i = 0; tracks != null && i < tracks.length(); i++) {
                    long dmId = tracks.optJSONObject(i).optLong("dm", -1);
                    if (dmId >= 0 && dm != null) dm.remove(dmId);
                }
            }
            File d = dir(c, id);
            File[] files = d.listFiles();
            if (files != null) for (File f : files) f.delete();
            d.delete();
            JSONObject all = books(c);
            all.remove(String.valueOf(id));
            write(c, "books", all);
        }
    }

    /** Stand der Downloads beim DownloadManager abfragen und in die Einträge übernehmen. */
    static void refresh(Context c) {
        synchronized (lock) {
            DownloadManager dm = (DownloadManager) c.getSystemService(Context.DOWNLOAD_SERVICE);
            JSONObject all = books(c);
            boolean changed = false;
            for (Iterator<String> it = all.keys(); it.hasNext(); ) {
                JSONObject e = all.optJSONObject(it.next());
                String state = e == null ? "" : e.optString("state");
                if (!"loading".equals(state) && !"waiting".equals(state)) continue;
                JSONArray tracks = e.optJSONArray("tracks");
                long done = 0;
                int ok = 0;
                String next = "loading", error = "";
                boolean waiting = true;
                for (int i = 0; tracks != null && i < tracks.length(); i++) {
                    JSONObject t = tracks.optJSONObject(i);
                    long id = t.optLong("dm", -1);
                    try (Cursor q = dm == null || id < 0 ? null : dm.query(new DownloadManager.Query().setFilterById(id))) {
                        if (q == null || !q.moveToFirst()) { next = "error"; error = L.t("Download verschwunden", "Download disappeared", "Téléchargement disparu"); break; }
                        int status = q.getInt(q.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS));
                        int reason = q.getInt(q.getColumnIndexOrThrow(DownloadManager.COLUMN_REASON));
                        done += Math.max(0, q.getLong(q.getColumnIndexOrThrow(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR)));
                        if (status == DownloadManager.STATUS_SUCCESSFUL) {
                            // Nach einem Netzabbruch setzt der DownloadManager fort; die Grösse zeigt, ob die Datei ganz ist
                            if (!OfflineRules.complete(new File(t.optString("file")).length(), t.optLong("size", 0))) {
                                next = "error"; error = L.t("Datei unvollständig, wird neu geladen", "File incomplete, downloading again", "Fichier incomplet, nouveau téléchargement"); break;
                            }
                            ok++;
                        }
                        else if (status == DownloadManager.STATUS_FAILED) { next = "error"; error = failure(reason); break; }
                        else if (status == DownloadManager.STATUS_RUNNING) waiting = false;
                        else if (status == DownloadManager.STATUS_PAUSED && reason == DownloadManager.PAUSED_QUEUED_FOR_WIFI) error = L.t("Wartet auf WLAN", "Waiting for Wi-Fi", "En attente du Wi-Fi");
                        else if (status == DownloadManager.STATUS_PAUSED) error = L.t("Wartet auf Netz", "Waiting for network", "En attente du réseau");
                    }
                }
                try {
                    if ("error".equals(next)) {
                        e.put("state", "error").put("error", error);
                    } else if (tracks != null && ok == tracks.length()) {
                        e.put("state", "done").put("error", "").put("downloadedAt", System.currentTimeMillis()).put("doneBytes", e.optLong("bytes"));
                    } else {
                        e.put("state", waiting && ok == 0 && done == 0 ? "waiting" : "loading").put("error", error).put("doneBytes", done);
                    }
                    changed = true;
                } catch (JSONException ignored) { /* bleibt wie es war */ }
            }
            if (changed) write(c, "books", all);
        }
    }
    private static String failure(int reason) {
        if (reason == DownloadManager.ERROR_INSUFFICIENT_SPACE) return L.t("Zu wenig Speicher auf dem Gerät", "Not enough storage on the device", "Espace de stockage insuffisant sur l’appareil");
        if (reason == DownloadManager.ERROR_CANNOT_RESUME || reason == 412) return L.t("Datei auf dem Server geändert, wird neu geladen", "File changed on the server, downloading again", "Fichier modifié sur le serveur, nouveau téléchargement");
        if (reason == DownloadManager.ERROR_DEVICE_NOT_FOUND) return L.t("Speicher nicht verfügbar", "Storage not available", "Stockage indisponible");
        if (reason >= 400 && reason < 600) return L.t("Server meldet Fehler ", "Server reports error ", "Le serveur signale une erreur ") + reason;
        return L.t("Download abgebrochen", "Download cancelled", "Téléchargement annulé");
    }

    /** Für die Weboberfläche: Einstellungen, belegter Platz, Grund für einen Stopp und alle Bücher. */
    static JSONObject status(Context c) {
        synchronized (lock) {
            refresh(c);
            JSONObject out = new JSONObject();
            try {
                out.put("configured", configured(c));
                String n = network(c);
                out.put("network", n == null ? JSONObject.NULL : n);
                out.put("limitGb", read(c, "settings").has("limitGb") ? (Object) limitGb(c) : JSONObject.NULL);
                out.put("free", Math.max(0, free(c) - RESERVE));
                out.put("reason", prefs(c).getString("reason", ""));
                long used = 0;
                JSONArray list = new JSONArray();
                JSONObject all = books(c);
                for (Iterator<String> it = all.keys(); it.hasNext(); ) {
                    JSONObject e = all.optJSONObject(it.next());
                    if (e == null) continue;
                    used += e.optLong("doneBytes", 0);
                    long bytes = e.optLong("bytes", 0);
                    list.put(new JSONObject().put("id", e.optInt("id")).put("title", e.optString("title")).put("series", e.optString("series"))
                        .put("sequence", e.optString("sequence")).put("state", e.optString("state")).put("error", e.optString("error"))
                        .put("bytes", bytes).put("progress", bytes > 0 ? Math.min(1, e.optLong("doneBytes", 0) / (double) bytes) : 0)
                        .put("pinned", e.optBoolean("pinned")).put("lastPlayedAt", e.optLong("lastPlayedAt", 0))
                        .put("author", e.optString("author")).put("cover", e.optString("cover").matches("/api/cover/[A-Za-z0-9_-]{1,128}") ? e.optString("cover") : ""));
                }
                out.put("used", used);
                out.put("books", list);
                out.put("pending", pending(c).length());
            } catch (JSONException ignored) { /* Grundwerte reichen */ }
            return out;
        }
    }
    private static long free(Context c) {
        try { return new StatFs(root(c).getPath()).getAvailableBytes(); } catch (Exception e) { return 0; }
    }

    // ---------- Offline Gehörtes ----------

    static String newSession() {
        byte[] b = new byte[12];
        random.nextBytes(b);
        StringBuilder s = new StringBuilder("abw-");
        for (byte x : b) s.append(String.format("%02x", x));
        return s.toString();
    }
    private static JSONArray pending(Context c) {
        try { return new JSONArray(prefs(c).getString("pending", "[]")); } catch (JSONException e) { return new JSONArray(); }
    }
    /** Beginn und letzter Stand der noch nicht übertragenen Hörsitzungen eines Buchs, {0, 0} ohne solche. */
    static long[] pendingSpan(Context c, int bookId) {
        synchronized (lock) {
            JSONArray list = pending(c);
            long since = 0, last = 0;
            for (int i = 0; i < list.length(); i++) {
                JSONObject p = list.optJSONObject(i);
                if (p == null || p.optInt("bookId") != bookId) continue;
                long at = p.optLong("startedAt", 0);
                if (at > 0 && (since == 0 || at < since)) since = at;
                last = Math.max(last, p.optLong("updatedAt", 0));
            }
            return new long[]{since, last};
        }
    }
    /** Für die Sicherung der Hörstände: noch nicht übertragene Stände und die Stände der geladenen Bücher. */
    static JSONArray deviceProgress(Context c) {
        synchronized (lock) {
            JSONArray out = new JSONArray();
            JSONArray list = pending(c);
            try {
                for (int i = 0; i < list.length(); i++) {
                    JSONObject p = list.optJSONObject(i);
                    if (p != null) out.put(new JSONObject().put("bookId", p.optInt("bookId")).put("currentTime", p.optDouble("currentTime", 0))
                        .put("updatedAt", p.optLong("updatedAt", 0)).put("finished", p.optBoolean("finished")).put("pending", true));
                }
                JSONObject all = books(c);
                for (Iterator<String> it = all.keys(); it.hasNext(); ) {
                    JSONObject e = all.optJSONObject(it.next());
                    if (e == null || e.optLong("lastPlayedAt", 0) <= 0) continue;
                    out.put(new JSONObject().put("bookId", e.optInt("id")).put("title", e.optString("title"))
                        .put("currentTime", e.optLong("positionMs", 0) / 1000.0).put("updatedAt", e.optLong("lastPlayedAt", 0))
                        .put("finished", e.optBoolean("finished")));
                }
            } catch (JSONException ignored) { /* was da ist, reicht */ }
            return out;
        }
    }
    /** Stand einer lokalen Hörsitzung; ein neuer Stand derselben Sitzung ersetzt den alten (Zeit zählt gesamt). */
    static void queueProgress(Context c, int bookId, String session, long startMs, long currentMs, long listenedMs, long startedAt, boolean finished) {
        synchronized (lock) {
            JSONArray list = pending(c), keep = new JSONArray();
            for (int i = 0; i < list.length(); i++) {
                JSONObject p = list.optJSONObject(i);
                if (p != null && !session.equals(p.optString("session"))) keep.put(p);
            }
            try {
                keep.put(new JSONObject().put("bookId", bookId).put("session", session).put("startTime", startMs / 1000.0)
                    .put("currentTime", currentMs / 1000.0).put("timeListened", listenedMs / 1000.0).put("startedAt", startedAt)
                    .put("updatedAt", System.currentTimeMillis()).put("finished", finished));
            } catch (JSONException ignored) { return; }
            write(c, "pending", keep);
        }
    }
    static int pendingCount(Context c) { synchronized (lock) { return pending(c).length(); } }

    /** Wartende Stände zum Server; läuft auf dem aufrufenden Hintergrundthread. Liefert true, wenn alles übertragen ist. */
    static boolean flush(Context c, String origin, String cookie) {
        JSONArray list;
        synchronized (lock) { list = pending(c); }
        Set<String> sent = new HashSet<>();
        boolean all = true;
        for (int i = 0; i < list.length(); i++) {
            JSONObject p = list.optJSONObject(i);
            try {
                JSONObject body = new JSONObject(p.toString());
                body.remove("bookId");
                request(origin, cookie, "POST", "/api/player/book/" + p.optInt("bookId") + "/offline", body);
                sent.add(p.optString("session") + "@" + p.optLong("updatedAt"));
            } catch (Exception e) { all = false; }
        }
        synchronized (lock) {
            // Nur übertragene Stände entfernen; was inzwischen neu dazukam, bleibt
            JSONArray now = pending(c), keep = new JSONArray();
            for (int i = 0; i < now.length(); i++) {
                JSONObject p = now.optJSONObject(i);
                if (!sent.contains(p.optString("session") + "@" + p.optLong("updatedAt"))) keep.put(p);
            }
            write(c, "pending", keep);
        }
        return all;
    }

    // ---------- Abgleich ----------

    /** Plan vom Server holen, Abgelaufenes löschen, Fehlendes laden. afterFinish: direkt nach einem Buchende. */
    static void sync(Context context, String origin, String cookie, boolean afterFinish) {
        final Context c = context.getApplicationContext();
        if (origin == null || cookie == null) return;
        worker.execute(() -> {
            try { flush(c, origin, cookie); } catch (Exception ignored) { /* später */ }
            if (!configured(c)) return;
            try { reconcile(c, origin, cookie, afterFinish); }
            catch (Exception e) { /* ohne Netz: beim nächsten Mal */ }
        });
    }

    /** Nächstes Buch nach dem Buchende, wenn kein Netz da ist: aus dem letzten Plan, nur wenn es geladen ist. */
    static int nextOffline(Context c, int ended) {
        JSONObject plan = read(c, "plan");
        JSONArray books = plan.optJSONArray("books");
        boolean after = false;
        for (int i = 0; books != null && i < books.length(); i++) {
            int id = books.optJSONObject(i).optInt("book_id");
            if (after && ready(c, id) != null) return id;
            if (id == ended) after = true;
        }
        return 0;
    }

    private static List<OfflineRules.Book> rulesBooks(Context c, int skip) {
        List<OfflineRules.Book> out = new ArrayList<>();
        JSONObject all = books(c);
        for (Iterator<String> it = all.keys(); it.hasNext(); ) {
            JSONObject e = all.optJSONObject(it.next());
            if (e == null || e.optInt("id") == skip || "wanted".equals(e.optString("state"))) continue;
            OfflineRules.Book book = new OfflineRules.Book(e.optInt("id"), e.optString("seriesKey"), e.optLong("bytes", 0), e.optLong("downloadedAt", e.optLong("queuedAt", 0)),
                e.optLong("lastPlayedAt", 0), e.optBoolean("pinned"), e.optBoolean("finished"));
            book.manual = e.optBoolean("manual");
            out.add(book);
        }
        return out;
    }

    private static void reconcile(Context c, String origin, String cookie, boolean afterFinish) throws Exception {
        int last = lastBook(c);
        StringBuilder have = new StringBuilder();
        synchronized (lock) { for (Iterator<String> it = books(c).keys(); it.hasNext(); ) have.append(have.length() > 0 ? "," : "").append(it.next()); }
        JSONObject plan = request(origin, cookie, "GET", "/api/player/offline/plan?have=" + have + (last > 0 ? "&current=" + last : ""), null);
        write(c, "plan", plan);
        int current = plan.optInt("current", 0), next = plan.optInt("next", 0);
        double progress = current > 0 && prefs(c).getInt("aheadBook", 0) == current ? 1 : 0;
        if (current > 0 && progress == 0) {
            // Stand vom Server, auch von einem anderen Gerät gehört
            JSONObject info = request(origin, cookie, "GET", "/api/player/book/" + current, null);
            double duration = info.optDouble("duration", 0);
            progress = duration > 0 ? info.optDouble("current_time", 0) / duration : 0;
            if (progress >= OfflineRules.AHEAD_FROM) prefs(c).edit().putInt("aheadBook", current).apply();
        }
        Set<String> keep = new HashSet<>();
        JSONArray series = plan.optJSONArray("series");
        for (int i = 0; series != null && i < series.length(); i++) keep.add(series.optString(i));
        List<Integer> planned = new ArrayList<>();
        JSONArray books = plan.optJSONArray("books");
        for (int i = 0; books != null && i < books.length(); i++) planned.add(books.optJSONObject(i).optInt("book_id"));
        List<Integer> wanted = OfflineRules.wanted(planned, progress);
        wanted.removeAll(dismissed(c));
        synchronized (lock) {
            refresh(c);
            // Auch auf einem anderen Gerät fertig gehörte Bücher gelten als fertig
            JSONArray done = plan.optJSONArray("finished");
            for (int i = 0; done != null && i < done.length(); i++) markFinished(c, done.optInt(i));
            // Neue Fassung auf dem Server: neu laden (oder löschen, wenn das Buch nicht mehr vorgesehen ist)
            JSONObject versions = plan.optJSONObject("versions");
            JSONObject all0 = books(c);
            for (Iterator<String> it = all0.keys(); versions != null && it.hasNext(); ) {
                JSONObject e = all0.optJSONObject(it.next());
                if (e == null || "wanted".equals(e.optString("state"))) continue;
                String now = versions.optString(String.valueOf(e.optInt("id")), "");
                String had = e.optString("version", "");
                if (now.isEmpty() || now.equals(had)) continue;
                if (had.isEmpty()) { e.put("version", now); put(c, e); continue; }
                if (e.optInt("id") == playing()) continue;
                if (!wanted.contains(e.optInt("id")) && !e.optBoolean("pinned") && !e.optBoolean("manual")) delete(c, e.optInt("id"));
                else { e.put("state", "error").put("error", L.t("Neue Fassung auf dem Server", "New version on the server", "Nouvelle version sur le serveur")); put(c, e); }
            }
            for (int id : OfflineRules.expired(rulesBooks(c, -1), current, next, keep, System.currentTimeMillis(), afterFinish)) {
                if (id != playing()) delete(c, id);
            }
            JSONObject all = books(c);
            for (Iterator<String> it = all.keys(); it.hasNext(); ) {
                JSONObject e = all.optJSONObject(it.next());
                if (e != null && (e.optBoolean("pinned") || e.optBoolean("manual")) && !wanted.contains(e.optInt("id"))) wanted.add(e.optInt("id"));
            }
        }
        String reason = "";
        // Platz machen nur auf Kosten von Büchern, die nach dem neuen an der Reihe sind
        Set<Integer> before = new HashSet<>();
        if (current > 0) before.add(current);
        for (int id : wanted) {
            JSONObject e;
            synchronized (lock) { e = entry(c, id); }
            String state = e == null ? "" : e.optString("state");
            if ("done".equals(state) || "loading".equals(state) || "waiting".equals(state)) { before.add(id); continue; }
            JSONObject m = request(origin, cookie, "GET", "/api/player/book/" + id + "/download", null);
            long need = m.optLong("size", 0);
            synchronized (lock) {
                List<Integer> room = OfflineRules.makeRoom(rulesBooks(c, id), need, limitGb(c) * GB, before, System.currentTimeMillis());
                if (room == null) {
                    reason = L.t("Speicherrahmen von " + limitGb(c) + " GB voll: «" + m.optString("title") + "» wird nicht geladen. Rahmen erhöhen, angeheftete oder kürzlich gehörte Bücher lösen.",
                        "Storage limit of " + limitGb(c) + " GB is full: “" + m.optString("title") + "” will not be downloaded. Raise the limit or unpin pinned or recently played books.", "Limite de stockage de " + limitGb(c) + " Go atteinte : « " + m.optString("title") + " » ne sera pas téléchargé. Augmentez la limite ou désépinglez des livres épinglés ou écoutés récemment.");
                    break;
                }
                long freed = 0;
                for (OfflineRules.Book b : rulesBooks(c, id)) if (room.contains(b.id)) freed += b.bytes;
                if (free(c) + freed - RESERVE < need) {
                    reason = L.t("Zu wenig freier Speicher auf dem Gerät für «" + m.optString("title") + "» (" + Math.round(need / 1e8) / 10.0 + " GB nötig).",
                        "Not enough free storage on the device for “" + m.optString("title") + "” (" + Math.round(need / 1e8) / 10.0 + " GB needed).", "Espace libre insuffisant sur l’appareil pour « " + m.optString("title") + " » (" + Math.round(need / 1e8) / 10.0 + " Go nécessaires).");
                    break;
                }
                if (room.contains(playing())) { reason = L.t("Speicherrahmen voll, das laufende Buch bleibt.", "Storage limit full; the book that is playing stays.", "Limite de stockage atteinte ; le livre en cours de lecture est conservé."); break; }
                for (int r : room) delete(c, r);
                enqueue(c, origin, cookie, m, e != null && e.optBoolean("pinned"));
                before.add(id);
            }
        }
        prefs(c).edit().putString("reason", reason).apply();
        // Für das Mitlesen ohne Netz: den Text des E-Books zu jedem Offline-Buch mitnehmen
        for (int id : wanted) ReadAlong.prefetch(c, origin, cookie, id);
        // Für den Start ohne Netz: Oberfläche, «Hören» und Cover der geladenen Bücher vorhalten
        List<Integer> local = new ArrayList<>();
        for (JSONObject e : readyBooks(c)) {
            local.add(e.optInt("id"));
            CoverProvider.fetch(c, CarShelf.coverItem(e.optString("cover", "")));
        }
        ShellCache.prefetch(c, origin, cookie, local);
    }

    /** Das Buch, das gerade aus den Dateien spielt; es wird nie gelöscht. */
    private static int playing() {
        PlaybackService s = PlaybackService.instance;
        return s != null && s.offlinePlaying() ? s.bookId() : 0;
    }

    private static void enqueue(Context c, String origin, String cookie, JSONObject m, boolean pinned) throws JSONException {
        int id = m.getInt("book_id");
        DownloadManager dm = (DownloadManager) c.getSystemService(Context.DOWNLOAD_SERVICE);
        // Ein früherer, abgebrochener Versuch: seine Einträge beim DownloadManager entfernen
        JSONObject before = entry(c, id);
        JSONArray oldTracks = before == null ? null : before.optJSONArray("tracks");
        for (int i = 0; oldTracks != null && i < oldTracks.length(); i++) {
            long dmId = oldTracks.optJSONObject(i).optLong("dm", -1);
            if (dmId >= 0) dm.remove(dmId);
        }
        boolean wifiOnly = "wifi".equals(network(c));
        File d = dir(c, id);
        d.mkdirs();
        JSONArray tracks = m.getJSONArray("tracks"), saved = new JSONArray();
        for (int i = 0; i < tracks.length(); i++) {
            JSONObject t = tracks.getJSONObject(i);
            String path = t.getString("url");
            if (!path.startsWith("/api/player/book/" + id + "/file/") || path.contains("?")) throw new JSONException(L.t("Ungültiger Pfad", "Invalid path", "Chemin invalide"));
            String name = t.getInt("index") + ext(t.optString("mimeType"));
            File target = new File(d, name);
            target.delete();
            DownloadManager.Request r = new DownloadManager.Request(Uri.parse(origin + path))
                .addRequestHeader("Cookie", cookie)
                .setTitle(m.optString("title", L.t("Hörbuch", "Audiobook", "Livre audio")) + (tracks.length() > 1 ? " (" + (i + 1) + "/" + tracks.length() + ")" : ""))
                .setDescription(L.t("Offline für AudioBook Wizarrd", "Offline for AudioBook Wizarrd", "Hors ligne pour AudioBook Wizarrd"))
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE)
                .setAllowedOverMetered(!wifiOnly)
                .setAllowedOverRoaming(!wifiOnly)
                .setDestinationUri(Uri.fromFile(target));
            long dmId = dm.enqueue(r);
            saved.put(new JSONObject().put("index", t.getInt("index")).put("startOffset", t.optDouble("startOffset", 0))
                .put("duration", t.optDouble("duration", 0)).put("size", t.optLong("size", 0)).put("dm", dmId).put("file", target.getPath()));
        }
        JSONObject old = entry(c, id);
        JSONObject e = new JSONObject().put("id", id).put("title", m.optString("title")).put("author", m.optString("author"))
            .put("series", text(m, "series")).put("sequence", text(m, "sequence")).put("seriesKey", text(m, "series_key"))
            .put("cover", m.optString("cover")).put("duration", m.optDouble("duration", 0)).put("chapters", m.optJSONArray("chapters"))
            .put("bytes", m.optLong("size", 0)).put("doneBytes", 0).put("tracks", saved).put("state", "waiting").put("error", "")
            .put("queuedAt", System.currentTimeMillis()).put("pinned", pinned).put("version", m.optString("version", ""))
            .put("manual", old != null && old.optBoolean("manual"))
            .put("lastPlayedAt", old == null ? 0 : old.optLong("lastPlayedAt", 0)).put("positionMs", old == null ? 0 : old.optLong("positionMs", 0));
        put(c, e);
    }
    /** optString macht aus einem JSON-null den Text "null". */
    private static String text(JSONObject o, String key) { return o.isNull(key) ? "" : o.optString(key); }

    private static String ext(String mime) {
        switch (mime == null ? "" : mime) {
            case "audio/mp4": case "audio/x-m4b": case "audio/m4b": case "audio/aac": return ".m4b";
            case "audio/ogg": return ".ogg";
            case "audio/flac": return ".flac";
            default: return ".mp3";
        }
    }

    /** App-Version und Gerät für die Hörsitzungen in Audiobookshelf (Hörverlauf zeigt, womit gehört wurde). */
    static void appHeaders(HttpURLConnection conn) {
        conn.setRequestProperty("X-ABW-App", BuildConfig.VERSION_NAME);
        conn.setRequestProperty("X-ABW-Manufacturer", deviceText(android.os.Build.MANUFACTURER));
        conn.setRequestProperty("X-ABW-Model", deviceText(android.os.Build.MODEL));
    }
    static String deviceText(String text) {
        String clean = text == null ? "" : text.replaceAll("[^\\w .()+-]", "").trim();
        return clean.length() > 40 ? clean.substring(0, 40).trim() : clean;
    }
    static JSONObject request(String origin, String cookie, String method, String path, JSONObject body) throws Exception {
        return request(origin, cookie, method, path, body, 8000);
    }
    static JSONObject request(String origin, String cookie, String method, String path, JSONObject body, int timeoutMs) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(origin + path).openConnection();
        conn.setInstanceFollowRedirects(false);
        conn.setConnectTimeout(timeoutMs); conn.setReadTimeout(timeoutMs < 8000 ? 2 * timeoutMs : 30000);
        conn.setRequestMethod(method);
        conn.setRequestProperty("Cookie", cookie);
        appHeaders(conn);
        try {
            if (body != null) {
                conn.setRequestProperty("Content-Type", "application/json");
                conn.setDoOutput(true);
                try (OutputStream out = conn.getOutputStream()) { out.write(body.toString().getBytes(StandardCharsets.UTF_8)); }
            }
            if (conn.getResponseCode() != 200) throw new IllegalStateException(L.t("Serverantwort ", "Server response ", "Réponse du serveur ") + conn.getResponseCode());
            StringBuilder text = new StringBuilder();
            try (BufferedReader r = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                String line;
                while ((line = r.readLine()) != null) { text.append(line); if (text.length() > 2_000_000) throw new IllegalStateException(L.t("Antwort zu gross", "Response too large", "Réponse trop volumineuse")); }
            }
            return new JSONObject(text.toString());
        } finally { conn.disconnect(); }
    }
}
