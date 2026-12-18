package app.audiobookwizarrd;

import android.content.Context;
import android.content.SharedPreferences;

import androidx.media3.session.CommandButton;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.Calendar;

/** Player-Einstellungen der Weboberfläche, Tempo je Buch und fertig gehörte Bücher, die noch eine Bewertung erwarten. */
final class PlayerPrefs {
    private PlayerPrefs() { }
    private static SharedPreferences prefs(Context c) { return c.getSharedPreferences("player", Context.MODE_PRIVATE); }

    static final class Settings {
        int skipBack = 10, skipForward = 30, sleepMinutes = 30, smartFrom = 20, smartTo = 40;
        boolean rewind = true, autoNext = true, fade = true, tone = true, shake = true, repeat = true;
        boolean night = false;
        int nightFrom = 22 * 60, nightTo = 5 * 60;
        String nightMode = "smart";

        boolean nightActive() {
            if (!night) return false;
            Calendar now = Calendar.getInstance();
            int m = now.get(Calendar.HOUR_OF_DAY) * 60 + now.get(Calendar.MINUTE);
            return nightFrom <= nightTo ? m >= nightFrom && m < nightTo : m >= nightFrom || m < nightTo;
        }
    }

    /** So lange nach dem Stopp durch den Timer startet ein erneutes Abspielen denselben Timer neu. */
    static final long REPEAT_MS = 30 * 60_000L;

    /** Timer neu stellen? Nur wenn er selbst gestoppt hat (endedAt > 0) und das Weiterspielen bald danach kommt. */
    static boolean repeatSleep(Settings s, long endedAt, long now) {
        return s.repeat && endedAt > 0 && now - endedAt >= 0 && now - endedAt < REPEAT_MS;
    }

    /** Symbol mit Sekundenzahl für die Medienbenachrichtigung; Android kennt nur 5, 10, 15 und 30 s, sonst ohne Zahl. */
    @androidx.annotation.OptIn(markerClass = androidx.media3.common.util.UnstableApi.class)
    static int skipIcon(int seconds, boolean forward) {
        switch (seconds) {
            case 5: return forward ? CommandButton.ICON_SKIP_FORWARD_5 : CommandButton.ICON_SKIP_BACK_5;
            case 10: return forward ? CommandButton.ICON_SKIP_FORWARD_10 : CommandButton.ICON_SKIP_BACK_10;
            case 15: return forward ? CommandButton.ICON_SKIP_FORWARD_15 : CommandButton.ICON_SKIP_BACK_15;
            case 30: return forward ? CommandButton.ICON_SKIP_FORWARD_30 : CommandButton.ICON_SKIP_BACK_30;
            default: return forward ? CommandButton.ICON_SKIP_FORWARD : CommandButton.ICON_SKIP_BACK;
        }
    }
    private static int bounded(JSONObject o, String key, int fallback, int min, int max) {
        int v = o.optInt(key, fallback);
        return Math.max(min, Math.min(max, v));
    }
    private static int minutesOf(String hhmm, int fallback) {
        if (hhmm == null || !hhmm.matches("[0-2][0-9]:[0-5][0-9]")) return fallback;
        int h = Integer.parseInt(hhmm.substring(0, 2)), m = Integer.parseInt(hhmm.substring(3));
        return h > 23 ? fallback : h * 60 + m;
    }

    /** Nur bekannte Felder mit Grenzen übernehmen; alles andere aus der Nachricht wird ignoriert. */
    static void saveSettings(Context c, JSONObject o) {
        JSONObject clean = new JSONObject();
        try {
            clean.put("skipBack", bounded(o, "skipBack", 10, 5, 60));
            clean.put("skipForward", bounded(o, "skipForward", 30, 5, 60));
            clean.put("sleepMinutes", bounded(o, "sleepMinutes", 30, 5, 120));
            clean.put("smartFrom", bounded(o, "smartFrom", 20, 5, 115));
            clean.put("smartTo", bounded(o, "smartTo", 40, 10, 120));
            for (String k : new String[]{"rewind", "autoNext", "fade", "tone", "shake", "repeat"}) clean.put(k, o.optBoolean(k, true));
            JSONObject n = o.optJSONObject("night");
            if (n != null) {
                JSONObject night = new JSONObject();
                night.put("enabled", n.optBoolean("enabled", false));
                night.put("from", n.optString("from", "22:00"));
                night.put("to", n.optString("to", "05:00"));
                String mode = n.optString("mode", "smart");
                night.put("mode", mode.equals("chapter") || mode.equals("minutes") ? mode : "smart");
                clean.put("night", night);
            }
        } catch (org.json.JSONException ignored) { return; }
        prefs(c).edit().putString("settings", clean.toString()).apply();
    }

    static Settings settings(Context c) {
        Settings s = new Settings();
        try {
            JSONObject o = new JSONObject(prefs(c).getString("settings", "{}"));
            s.skipBack = bounded(o, "skipBack", 10, 5, 60);
            s.skipForward = bounded(o, "skipForward", 30, 5, 60);
            s.sleepMinutes = bounded(o, "sleepMinutes", 30, 5, 120);
            s.smartFrom = bounded(o, "smartFrom", 20, 5, 115);
            s.smartTo = Math.max(s.smartFrom + 5, bounded(o, "smartTo", 40, 10, 120));
            s.rewind = o.optBoolean("rewind", true);
            s.autoNext = o.optBoolean("autoNext", true);
            s.fade = o.optBoolean("fade", true);
            s.tone = o.optBoolean("tone", true);
            s.shake = o.optBoolean("shake", true);
            s.repeat = o.optBoolean("repeat", true);
            JSONObject n = o.optJSONObject("night");
            if (n != null) {
                s.night = n.optBoolean("enabled", false);
                s.nightFrom = minutesOf(n.optString("from"), s.nightFrom);
                s.nightTo = minutesOf(n.optString("to"), s.nightTo);
                s.nightMode = n.optString("mode", "smart");
            }
        } catch (Exception ignored) { /* Standardwerte */ }
        return s;
    }

    static float speed(Context c, int bookId) { return prefs(c).getFloat("speed." + bookId, 1f); }
    static void saveSpeed(Context c, int bookId, float rate) {
        if (bookId > 0) prefs(c).edit().putFloat("speed." + bookId, rate).apply();
    }

    static synchronized JSONArray finished(Context c) {
        try { return new JSONArray(prefs(c).getString("finished", "[]")); } catch (Exception e) { return new JSONArray(); }
    }
    static synchronized void addFinished(Context c, int bookId) {
        JSONArray list = finished(c);
        for (int i = 0; i < list.length(); i++) if (list.optInt(i) == bookId) return;
        list.put(bookId);
        prefs(c).edit().putString("finished", list.toString()).apply();
    }
    static synchronized void ackFinished(Context c, JSONArray ids) {
        JSONArray list = finished(c), keep = new JSONArray();
        outer:
        for (int i = 0; i < list.length(); i++) {
            for (int k = 0; k < ids.length(); k++) if (ids.optInt(k, -1) == list.optInt(i)) continue outer;
            keep.put(list.optInt(i));
        }
        prefs(c).edit().putString("finished", keep.toString()).apply();
    }

    /** Zurückspulen nach einer Pause: ab 1 min 5 s, ab 10 min 15 s, ab 1 h 30 s. */
    static long rewindMs(long pauseMs) {
        return pauseMs >= 3_600_000 ? 30_000 : pauseMs >= 600_000 ? 15_000 : pauseMs >= 60_000 ? 5_000 : 0;
    }

    /** Ziel des Schlaf-Timers wie in der Weboberfläche: {Restzeit ms oder -1, Position ms oder -1}. */
    static long[] sleepTarget(String mode, long posMs, long[] starts, long[] ends, float speed, Settings s, int minutes) {
        if ("minutes".equals(mode)) return new long[]{Math.max(1, minutes) * 60_000L, -1};
        if ("chapter".equals(mode)) {
            for (int i = 0; i < starts.length; i++) {
                if (starts[i] <= posMs + 250 && ends[i] > posMs && (i + 1 >= starts.length || starts[i + 1] > posMs + 250)) return new long[]{-1, ends[i]};
            }
            return new long[]{s.sleepMinutes * 60_000L, -1};
        }
        for (long end : ends) {
            if (end <= posMs) continue;
            double real = (end - posMs) / speed / 60_000.0;
            if (real >= s.smartFrom && real <= s.smartTo) return new long[]{-1, end};
            if (real > s.smartTo) break;
        }
        return new long[]{s.smartTo * 60_000L, -1};
    }
}
