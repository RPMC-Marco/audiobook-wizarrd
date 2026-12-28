package app.audiobookwizarrd;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;

/** App-Updates aus den GitHub-Releases. Ein Release mit Tag «app-v…» trägt die APK und eine update.json
 *  ({versionCode, versionName, sha256}). Android installiert nur, wenn die APK mit demselben Schlüssel signiert ist. */
final class Updater {
    private static final String TAG_PREFIX = "app-v";
    private static final long CHECK_EVERY_MS = 6 * 60 * 60 * 1000L;
    private static final long MAX_APK = 200L * 1024 * 1024;

    static final class Release {
        final int code;
        final String name, apk, sha256, notes;
        Release(int code, String name, String apk, String sha256, String notes) { this.code = code; this.name = name; this.apk = apk; this.sha256 = sha256; this.notes = notes; }
    }

    interface Progress { void update(int percent); }

    private Updater() {}

    /** Ohne eingetragenes Repo (eigener Build) gibt es keine Updates. */
    static boolean enabled() {
        return validRepo(BuildConfig.UPDATE_REPO);
    }

    static boolean validRepo(String repo) {
        return repo != null && repo.matches("[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+");
    }

    /** Nur Dateien aus den Releases des eigenen Repos laden. */
    static boolean validAsset(String repo, String url) {
        return url != null && url.startsWith("https://github.com/" + repo + "/releases/download/") && !url.contains("..");
    }

    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("abw-update", Context.MODE_PRIVATE);
    }

    /** Automatische Prüfung höchstens alle paar Stunden (GitHub erlaubt ohne Anmeldung 60 Abfragen pro Stunde). */
    static boolean due(Context c) {
        return enabled() && System.currentTimeMillis() - prefs(c).getLong("checked", 0) > CHECK_EVERY_MS;
    }

    /** Keine automatische Prüfung, solange gehört wird, der Schlaf-Timer läuft oder er die Wiedergabe beendet hat
     *  und seitdem nichts lief: ein Dialog am Morgen verdeckt sonst den Player (GitHub #32). */
    static boolean quiet(boolean playing, String sleepMode, boolean stoppedBySleep) {
        return playing || (sleepMode != null && !"off".equals(sleepMode)) || stoppedBySleep;
    }

    /** Link zu den Release Notes, nur auf die Releases des eigenen Repos. */
    static boolean validNotes(String repo, String url) {
        return url != null && url.startsWith("https://github.com/" + repo + "/releases/tag/") && !url.contains("..");
    }

    /** Gefundene neue Version merken, damit die Oberfläche sie nach «Später» weiter anbietet. */
    static void remember(Context c, Release r) {
        prefs(c).edit().putInt("availableCode", r.code).putString("availableName", r.name).putString("availableNotes", r.notes).apply();
    }

    /** Gemerkte neuere Version für die Oberfläche ({name, notes}), oder null. */
    static JSONObject available(Context c) {
        SharedPreferences p = prefs(c);
        int code = p.getInt("availableCode", 0);
        try {
            if (code <= installedCode(c)) return null;
            JSONObject o = new JSONObject().put("name", p.getString("availableName", ""));
            String notes = p.getString("availableNotes", "");
            if (validNotes(BuildConfig.UPDATE_REPO, notes)) o.put("notes", notes);
            return o;
        } catch (Exception e) { return null; }
    }

    private static int installed = -1;
    static int installedCode(Context c) throws Exception {
        if (installed >= 0) return installed;
        installed = c.getPackageManager().getPackageInfo(c.getPackageName(), 0).versionCode;
        return installed;
    }

    /** Neuestes App-Release, oder null. Läuft im Hintergrund-Thread. */
    static Release latest(Context c) throws Exception {
        String repo = BuildConfig.UPDATE_REPO;
        prefs(c).edit().putLong("checked", System.currentTimeMillis()).apply();
        JSONArray releases = new JSONArray(fetch("https://api.github.com/repos/" + repo + "/releases?per_page=20", 2 * 1024 * 1024));
        for (int i = 0; i < releases.length(); i++) {
            JSONObject r = releases.getJSONObject(i);
            if (r.optBoolean("draft") || r.optBoolean("prerelease") || !r.optString("tag_name").startsWith(TAG_PREFIX)) continue;
            String info = null, apk = null;
            JSONArray assets = r.optJSONArray("assets");
            for (int j = 0; assets != null && j < assets.length(); j++) {
                JSONObject a = assets.getJSONObject(j);
                String name = a.optString("name"), url = a.optString("browser_download_url");
                if (!validAsset(repo, url)) continue;
                if (name.equals("update.json")) info = url;
                else if (name.endsWith(".apk")) apk = url;
            }
            if (info == null || apk == null) continue;
            JSONObject meta = new JSONObject(fetch(info, 8192));
            String notes = r.optString("html_url");
            Release release = new Release(meta.getInt("versionCode"), meta.optString("versionName", "neu"), apk, meta.getString("sha256").toLowerCase(),
                validNotes(repo, notes) ? notes : "");
            if (release.code > installedCode(c)) remember(c, release);
            return release;
        }
        return null;
    }

    private static String fetch(String url, int limit) throws Exception {
        HttpURLConnection conn = open(url);
        try {
            if (conn.getResponseCode() != 200) throw new IllegalStateException("HTTP " + conn.getResponseCode());
            ByteArrayOutputStream buf = new ByteArrayOutputStream();
            try (InputStream in = conn.getInputStream()) {
                byte[] chunk = new byte[8192];
                int n;
                while ((n = in.read(chunk)) > 0) { buf.write(chunk, 0, n); if (buf.size() > limit) throw new IllegalStateException(L.t("Antwort zu gross", "Response too large", "Réponse trop volumineuse")); }
            }
            return buf.toString("UTF-8");
        } finally { conn.disconnect(); }
    }

    private static HttpURLConnection open(String url) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setConnectTimeout(10000); conn.setReadTimeout(20000);
        // GitHub leitet Downloads auf seinen Dateispeicher um (https → https)
        conn.setInstanceFollowRedirects(true);
        conn.setRequestProperty("Accept", "application/vnd.github+json");
        conn.setRequestProperty("User-Agent", "AudioBook-Wizarrd-App");
        return conn;
    }

    /** APK laden, Prüfsumme und Paket prüfen und der Paketinstallation übergeben. Läuft im Hintergrund-Thread. */
    static void install(Context context, Release release, Progress progress) throws Exception {
        Context c = context.getApplicationContext();
        File apk = new File(c.getCacheDir(), "update.apk");
        HttpURLConnection conn = open(release.apk);
        try {
            if (conn.getResponseCode() != 200) throw new IllegalStateException(L.t("Download fehlgeschlagen (HTTP ", "Download failed (HTTP ", "Échec du téléchargement (HTTP ") + conn.getResponseCode() + ")");
            long total = conn.getContentLengthLong();
            if (total > MAX_APK) throw new IllegalStateException(L.t("Update zu gross", "Update too large", "Mise à jour trop volumineuse"));
            MessageDigest sha = MessageDigest.getInstance("SHA-256");
            try (InputStream in = conn.getInputStream(); OutputStream out = new FileOutputStream(apk)) {
                byte[] chunk = new byte[64 * 1024];
                long done = 0;
                int n, shown = -1;
                while ((n = in.read(chunk)) > 0) {
                    out.write(chunk, 0, n);
                    sha.update(chunk, 0, n);
                    done += n;
                    if (done > MAX_APK) throw new IllegalStateException(L.t("Update zu gross", "Update too large", "Mise à jour trop volumineuse"));
                    int percent = total > 0 ? (int) (done * 100 / total) : -1;
                    if (percent != shown) { shown = percent; progress.update(percent); }
                }
            }
            if (!hex(sha.digest()).equals(release.sha256)) throw new IllegalStateException(L.t("Prüfsumme stimmt nicht", "Checksum does not match", "La somme de contrôle ne correspond pas"));
        } catch (Exception e) {
            apk.delete();
            throw e;
        } finally { conn.disconnect(); }

        PackageInfo info = c.getPackageManager().getPackageArchiveInfo(apk.getPath(), 0);
        if (info == null || !c.getPackageName().equals(info.packageName) || info.versionCode != release.code) {
            apk.delete();
            throw new IllegalStateException(L.t("Die Datei passt nicht zu dieser App", "The file does not match this app", "Le fichier ne correspond pas à cette application"));
        }

        PackageInstaller installer = c.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(c.getPackageName());
        params.setSize(apk.length());
        // Ab Android 12 ohne Rückfrage, sobald diese App sich einmal selbst installiert hat
        if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        int id = installer.createSession(params);
        try (PackageInstaller.Session session = installer.openSession(id)) {
            try (InputStream in = new FileInputStream(apk); OutputStream out = session.openWrite("app.apk", 0, apk.length())) {
                byte[] chunk = new byte[64 * 1024];
                int n;
                while ((n = in.read(chunk)) > 0) out.write(chunk, 0, n);
                session.fsync(out);
            }
            Intent done = new Intent(c, UpdateReceiver.class).setAction(UpdateReceiver.ACTION_INSTALLED);
            int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
            session.commit(PendingIntent.getBroadcast(c, id, done, flags).getIntentSender());
        } finally { apk.delete(); }
    }

    static String hex(byte[] bytes) {
        StringBuilder out = new StringBuilder();
        for (byte b : bytes) out.append(String.format("%02x", b));
        return out.toString();
    }
}
