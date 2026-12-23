package app.audiobookwizarrd;

import android.content.Context;
import android.net.Uri;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Vorrat für die Oberfläche ohne Netz, unabhängig vom Service Worker (der in der WebView den Start nicht immer abfängt).
 *  Wie sw.js: Seite und «Hören»-Antworten zuerst vom Server, bei Fehler der letzte Stand; Dateien mit Prüfsumme im Namen
 *  und Cover aus dem Vorrat. Hördateien, Downloads und alles Schreibende nie. */
final class ShellCache {
    private static final Pattern API = Pattern.compile("/api/(auth/state|me|toread|ratings/count|player/book/\\d+(/queue)?)");
    private static final Pattern COVER = Pattern.compile("/api/cover/[A-Za-z0-9_-]{1,128}");
    private static final Pattern ASSET = Pattern.compile("/assets/[A-Za-z0-9._-]{1,200}");
    /** Bilder der Oberfläche ohne Prüfsumme im Namen (Logo oben links, Favicon): Server zuerst, ohne Netz der letzte Stand. */
    private static final Pattern IMAGE = Pattern.compile("/(logo\\.svg|favicon\\.svg|icon-192\\.png|apple-touch-icon\\.png)");
    private static final Pattern USED = Pattern.compile("/assets/[^\"' )]+");
    private static final int CONNECT_MS = 4000, READ_MS = 15000;
    private static final Object lock = new Object();
    private static final String STORED = "/app/stored";
    private static final List<String> NIGHT = java.util.Arrays.asList("/api/series", "/api/singles", "/api/library/tags");

    private ShellCache() {}

    private static File dir(Context c, boolean data) { return new File(c.getFilesDir(), data ? "web-data" : "web-shell"); }
    private static File file(Context c, boolean data, String key) { return new File(dir(c, data), Uri.encode(key)); }

    /** Antwort für die WebView oder null (dann lädt sie selbst). Läuft im Hintergrund-Thread der WebView. */
    static WebResourceResponse intercept(Context c, String origin, WebResourceRequest req) {
        Uri url = req.getUrl();
        if (origin == null || !origin.equals(url.getScheme() + "://" + url.getAuthority())) return null;
        String path = url.getPath() == null ? "/" : url.getPath();
        String method = req.getMethod();
        // An- oder Abmelden: der Vorrat gehört zum bisherigen Konto
        if ("POST".equals(method) && (path.equals("/api/auth/login") || path.equals("/api/auth/logout"))) { clearData(c); return null; }
        if (!"GET".equals(method) || has(req.getRequestHeaders(), "range")) return null;
        boolean query = url.getQuery() != null;
        if (req.isForMainFrame()) {
            if (path.startsWith("/api/") || path.startsWith("/app/")) return null;
            return fresh(c, origin, req, false, "/");
        }
        if (query) return null;
        // Was in der Nacht geholt wurde; die Oberfläche fragt beim Start danach
        if (path.startsWith(STORED)) {
            Stored hit = NIGHT.contains(path.substring(STORED.length())) ? load(c, true, path.substring(STORED.length())) : null;
            return hit != null ? response(hit) : new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", new HashMap<>(), new ByteArrayInputStream(new byte[0]));
        }
        if (ASSET.matcher(path).matches()) return kept(c, origin, req, false, path);
        if (IMAGE.matcher(path).matches()) return fresh(c, origin, req, false, path);
        if (COVER.matcher(path).matches()) return kept(c, origin, req, true, path);
        if (API.matcher(path).matches()) return fresh(c, origin, req, true, path);
        return null;
    }

    /** Server zuerst, eine gute Antwort ersetzt den Vorrat; ohne Antwort der Vorrat, sonst null. */
    private static WebResourceResponse fresh(Context c, String origin, WebResourceRequest req, boolean data, String key) {
        Stored got;
        try { got = fetch(origin, req.getUrl().toString(), req.getRequestHeaders()); }
        catch (Exception e) { return response(load(c, data, key)); }
        // Server oder Proxy gestört (502 usw.): lieber der letzte gute Stand
        if (got.status >= 500) { Stored hit = load(c, data, key); if (hit != null) return response(hit); }
        if (got.status == 200) {
            save(c, data, key, got);
            if (!data) prune(c, new String(got.body, StandardCharsets.UTF_8));
        } else if (got.status == 401 && data) clearData(c);
        return response(got);
    }

    /** Aus dem Vorrat, sonst laden und merken. */
    private static WebResourceResponse kept(Context c, String origin, WebResourceRequest req, boolean data, String key) {
        Stored hit = load(c, data, key);
        if (hit != null) return response(hit);
        try {
            Stored got = fetch(origin, req.getUrl().toString(), req.getRequestHeaders());
            if (got.status == 200) save(c, data, key, got);
            return response(got);
        } catch (Exception e) { return null; }
    }

    /** Mit Netz nachladen, was «Hören» ohne Netz braucht: Seite mit ihren Dateien, Konto, To Read, die Offline-Bücher und ihre Cover. */
    static void prefetch(Context c, String origin, String cookie, List<Integer> books) {
        Map<String, String> headers = new HashMap<>();
        headers.put("Cookie", cookie);
        try {
            Stored page = fetch(origin, origin + "/", headers);
            if (page.status != 200) return;
            save(c, false, "/", page);
            String html = new String(page.body, StandardCharsets.UTF_8);
            prune(c, html);
            Matcher m = USED.matcher(html);
            while (m.find()) if (load(c, false, m.group()) == null) store(c, origin, headers, false, m.group());
            for (String p : new String[]{"/logo.svg", "/favicon.svg"}) store(c, origin, headers, false, p);
            for (String p : new String[]{"/api/auth/state", "/api/me", "/api/toread", "/api/ratings/count"}) store(c, origin, headers, true, p);
            for (int id : books) {
                store(c, origin, headers, true, "/api/player/book/" + id);
                store(c, origin, headers, true, "/api/player/book/" + id + "/queue");
                Stored info = load(c, true, "/api/player/book/" + id);
                String cover = info == null ? "" : new JSONObject(new String(info.body, StandardCharsets.UTF_8)).optString("cover", "");
                if (COVER.matcher(cover).matches() && load(c, true, cover) == null) store(c, origin, headers, true, cover);
            }
        } catch (Exception ignored) { /* ohne Netz bleibt der bisherige Vorrat */ }
    }

    /** Serienübersicht für den Morgen. */
    static void night(Context c, String origin, String cookie) {
        Map<String, String> headers = new HashMap<>();
        headers.put("Cookie", cookie);
        headers.put("X-ABW-Lang", L.code());
        headers.put("X-ABW-Date", L.dateOrder());
        for (String p : NIGHT) store(c, origin, headers, true, p);
    }

    private static void store(Context c, String origin, Map<String, String> headers, boolean data, String path) {
        try {
            Stored got = fetch(origin, origin + path, headers);
            if (got.status == 200) save(c, data, path, got);
            else if (got.status == 401) clearData(c);
        } catch (Exception ignored) { }
    }

    static void clearData(Context c) {
        synchronized (lock) {
            File[] all = dir(c, true).listFiles();
            if (all != null) for (File f : all) f.delete();
        }
    }

    /** Nach einer neuen Seite: Dateien früherer Fassungen löschen (Schriften bleiben). */
    private static void prune(Context c, String html) {
        Set<String> used = new HashSet<>();
        Matcher m = USED.matcher(html);
        while (m.find()) used.add(m.group());
        synchronized (lock) {
            File[] all = dir(c, false).listFiles();
            if (all == null) return;
            for (File f : all) {
                String key = Uri.decode(f.getName().replaceAll("\\.meta$", ""));
                if (key.startsWith("/assets/") && !used.contains(key) && !key.endsWith(".woff2")) f.delete();
            }
        }
    }

    private static final class Stored {
        int status; String reason = "OK"; String type = "application/octet-stream"; Map<String, String> headers = new HashMap<>(); byte[] body;
    }

    private static Stored fetch(String origin, String url, Map<String, String> requestHeaders) throws Exception {
        HttpURLConnection con = (HttpURLConnection) new URL(url).openConnection();
        con.setInstanceFollowRedirects(false);
        con.setConnectTimeout(CONNECT_MS);
        con.setReadTimeout(READ_MS);
        for (Map.Entry<String, String> h : requestHeaders.entrySet()) {
            String k = h.getKey().toLowerCase(java.util.Locale.ROOT);
            // Entpacken übernimmt HttpURLConnection nur, wenn es Accept-Encoding selbst setzt
            if (!k.equals("accept-encoding") && !k.equals("cookie")) con.setRequestProperty(h.getKey(), h.getValue());
        }
        String cookie = requestHeaders.get("Cookie");
        if (cookie == null) cookie = CookieManager.getInstance().getCookie(origin + "/");
        if (cookie != null && !cookie.isEmpty()) con.setRequestProperty("Cookie", cookie);
        OfflineStore.appHeaders(con);
        try {
            Stored s = new Stored();
            s.status = con.getResponseCode();
            String reason = con.getResponseMessage();
            s.reason = reason == null || reason.trim().isEmpty() ? (s.status < 400 ? "OK" : "Error") : reason;
            if (con.getContentType() != null) s.type = con.getContentType();
            for (Map.Entry<String, List<String>> h : con.getHeaderFields().entrySet()) {
                if (h.getKey() == null || h.getValue().isEmpty()) continue;
                String k = h.getKey().toLowerCase(java.util.Locale.ROOT);
                if (k.equals("content-encoding") || k.equals("content-length") || k.equals("transfer-encoding") || k.equals("set-cookie")) continue;
                s.headers.put(h.getKey(), h.getValue().get(0));
            }
            InputStream in = s.status >= 400 ? con.getErrorStream() : con.getInputStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            if (in != null) try (InputStream i = in) { byte[] buf = new byte[16384]; int n; while ((n = i.read(buf)) > 0) out.write(buf, 0, n); }
            s.body = out.toByteArray();
            return s;
        } finally { con.disconnect(); }
    }

    private static void save(Context c, boolean data, String key, Stored s) {
        synchronized (lock) {
            File f = file(c, data, key), meta = new File(f.getPath() + ".meta"), tmp = new File(f.getPath() + ".tmp");
            try {
                dir(c, data).mkdirs();
                try (FileOutputStream o = new FileOutputStream(tmp)) { o.write(s.body); }
                JSONObject m = new JSONObject().put("type", s.type).put("headers", new JSONObject(s.headers));
                try (FileOutputStream o = new FileOutputStream(meta)) { o.write(m.toString().getBytes(StandardCharsets.UTF_8)); }
                if (!tmp.renameTo(f)) tmp.delete();
            } catch (Exception e) { tmp.delete(); }
        }
    }

    private static Stored load(Context c, boolean data, String key) {
        synchronized (lock) {
            File f = file(c, data, key), meta = new File(f.getPath() + ".meta");
            if (!f.isFile() || !meta.isFile()) return null;
            try {
                JSONObject m = new JSONObject(new String(Files.readAllBytes(meta.toPath()), StandardCharsets.UTF_8));
                Stored s = new Stored();
                s.status = 200;
                s.type = m.optString("type", s.type);
                JSONObject h = m.optJSONObject("headers");
                if (h != null) for (java.util.Iterator<String> it = h.keys(); it.hasNext(); ) { String k = it.next(); s.headers.put(k, h.optString(k)); }
                s.body = Files.readAllBytes(f.toPath());
                return s;
            } catch (Exception e) { return null; }
        }
    }

    private static WebResourceResponse response(Stored s) {
        // Weiterleitungen nimmt WebResourceResponse nicht an: die WebView lädt dann selbst
        if (s == null || s.status < 100 || s.status > 599 || (s.status >= 300 && s.status < 400)) return null;
        String mime = s.type, charset = null;
        int semi = mime.indexOf(';');
        if (semi >= 0) {
            Matcher m = Pattern.compile("charset=\"?([^\";]+)").matcher(mime.substring(semi));
            if (m.find()) charset = m.group(1).trim();
            mime = mime.substring(0, semi).trim();
        }
        return new WebResourceResponse(mime, charset, s.status, s.reason, s.headers, new ByteArrayInputStream(s.body));
    }

    private static boolean has(Map<String, String> headers, String name) {
        for (String k : headers.keySet()) if (k.equalsIgnoreCase(name)) return true;
        return false;
    }
}
