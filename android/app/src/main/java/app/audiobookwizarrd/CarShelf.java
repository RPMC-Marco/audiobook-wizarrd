package app.audiobookwizarrd;

import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONObject;

/** Android Auto und Widget ohne Android-Klassen: Listen vom Server, Tempo-Stufen, Kapitel zurück, Texte. */
final class CarShelf {
    private CarShelf() {}

    static final String ROOT = "root", CONTINUE = "continue", NEXT = "next", OFFLINE = "offline", BOOK = "book:";
    /** Stufen des Tempo-Knopfs; danach wieder von vorn. */
    static final float[] SPEEDS = {1f, 1.2f, 1.5f, 1.8f, 2f};
    /** Kapitel zurück: so lange nach dem Kapitelanfang springt der Knopf an den Anfang, danach ins vorherige. */
    static final long RESTART_MS = 3000;

    static final class Entry {
        final int bookId;
        final String title, author, cover;
        final double progress;
        final long minutesLeft;
        Entry(int bookId, String title, String author, String cover, double progress, long minutesLeft) {
            this.bookId = bookId; this.title = title; this.author = author; this.cover = cover;
            this.progress = progress; this.minutesLeft = minutesLeft;
        }
    }

    /** Einträge aus /api/player/shelf («continue» oder «next»); fehlerhafte fallen weg, Cover nur als ABW-Route. */
    static List<Entry> parse(JSONObject shelf, String key) {
        List<Entry> out = new ArrayList<>();
        JSONArray list = shelf == null ? null : shelf.optJSONArray(key);
        for (int i = 0; list != null && i < list.length(); i++) {
            JSONObject x = list.optJSONObject(i);
            if (x == null || x.optInt("book_id") <= 0 || x.optString("title", "").isEmpty()) continue;
            out.add(new Entry(x.optInt("book_id"), x.optString("title"), x.optString("author", ""), coverItem(x.optString("cover", "")),
                Math.max(0, Math.min(1, x.optDouble("progress", 0))), Math.max(0, x.optLong("min_left", 0))));
        }
        return out;
    }

    /** Audiobookshelf-Element aus «/api/cover/<id>», sonst "". */
    static String coverItem(String path) {
        return path != null && path.matches("/api/cover/[A-Za-z0-9_-]{1,128}") ? path.substring("/api/cover/".length()) : "";
    }

    /** Buch aus einer Kennung «book:123», sonst 0. */
    static int bookOf(String mediaId) {
        if (mediaId == null || !mediaId.matches("book:[0-9]{1,9}")) return 0;
        return Integer.parseInt(mediaId.substring(BOOK.length()));
    }

    /** Für die Sprachsuche: Kleinbuchstaben ohne Akzente und Satzzeichen, einfache Leerzeichen. */
    static String fold(String text) {
        String t = java.text.Normalizer.normalize(text == null ? "" : text.toLowerCase(java.util.Locale.ROOT), java.text.Normalizer.Form.NFD)
            .replaceAll("\\p{M}+", "").replace("ß", "ss");
        return t.replaceAll("[^\\p{L}\\p{N}]+", " ").trim();
    }

    static float nextSpeed(float current) {
        for (float s : SPEEDS) if (s > current + 0.01f) return s;
        return SPEEDS[0];
    }

    /** Ziel von «Kapitel zurück»: Anfang des laufenden Kapitels, kurz danach der Anfang des vorherigen. */
    static long chapterBack(long[] starts, long positionMs) {
        int i = PlaybackPosition.chapterAt(starts, positionMs);
        if (i < 0) return 0;
        if (positionMs - starts[i] > RESTART_MS || i == 0) return starts[i];
        return starts[i - 1];
    }

    /** «noch 6 h 05 min», «noch 38 min». */
    static String left(long minutes) {
        long m = Math.max(0, minutes);
        String rest = m >= 60 ? (m / 60) + " h " + String.format(java.util.Locale.ROOT, "%02d", m % 60) + " min" : m + " min";
        return L.t("noch ", "", "encore ") + rest + L.t("", " left", "");
    }

    /** Zweite Zeile im Widget: Kapitel und Restzeit, pausiert mit Hinweis. */
    static String widgetLine(boolean playing, int chapter, int chapters, long minutesLeft) {
        String head = !playing ? L.t("Pausiert", "Paused", "En pause")
            : chapters > 1 && chapter >= 0 ? L.t("Kapitel ", "Chapter ", "Chapitre ") + (chapter + 1) + L.t(" von ", " of ", " sur ") + chapters : "";
        return head.isEmpty() ? left(minutesLeft) : head + " · " + left(minutesLeft);
    }
}
