package app.audiobookwizarrd;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Set;

/** Wann ein offline geladenes Buch wieder vom Gerät verschwindet. Ohne Android-Abhängigkeiten, damit testbar.
 *  Angeheftete Bücher löscht die App nie selbst; das aktuelle und das nächste Buch nur, wenn sie fertig gehört sind.
 *  Ein anderes Buch wird erst nach SWITCH_MS Hören zum aktuellen, die nächsten Bände kommen ab AHEAD_FROM dazu. */
final class OfflineRules {
    private OfflineRules() { }
    static final long DAY = 86_400_000L;
    static final long STALE_MS = 28 * DAY;
    /** So lange muss ein anderes Buch laufen, bis es als aktuelles Buch gilt und geladen wird; kurzes Reinhören lädt nichts. */
    static final long SWITCH_MS = 10 * 60_000L;
    /** Ab diesem Anteil des aktuellen Buchs kommen die nächsten Bände dazu. */
    static final double AHEAD_FROM = 0.2;
    /** Kürzlich gehörte, nicht fertige Bücher macht die App nie für ein anderes Buch frei. */
    static final long RECENT_MS = 7 * DAY;

    /** Ist eine geladene Datei vollständig? Ohne bekannte Grösse vom Server gilt sie als ganz. */
    static boolean complete(long length, long expected) {
        return expected <= 0 ? length > 0 : length == expected;
    }

    static final class Book {
        final int id;
        final String series;
        final long bytes, downloadedAt, lastPlayedAt;
        final boolean pinned, finished;
        /** Von Hand geladen: bleibt beim Serienwechsel, sonst gelten die üblichen Regeln. */
        boolean manual;
        Book(int id, String series, long bytes, long downloadedAt, long lastPlayedAt, boolean pinned, boolean finished) {
            this.id = id; this.series = series; this.bytes = bytes; this.downloadedAt = downloadedAt;
            this.lastPlayedAt = lastPlayedAt; this.pinned = pinned; this.finished = finished;
        }
        /** Zuletzt gehört, nie gehört: Tag des Downloads. */
        long lastUsed() { return lastPlayedAt > 0 ? lastPlayedAt : downloadedAt; }
    }

    /** Bücher, die jetzt weg dürfen.
     *  1. Fertig gehört: sofort. Nach einem Buchende (afterFinish) zusätzlich alles ausserhalb der aktuellen und nächsten Serie.
     *  2. Weder aktuelles noch nächstes Buch und seit 4 Wochen nicht gehört (nie gehört: seit dem Download). */
    static List<Integer> expired(Collection<Book> books, int current, int next, Set<String> keepSeries, long now, boolean afterFinish) {
        List<Integer> out = new ArrayList<>();
        for (Book b : books) {
            if (b.pinned) continue;
            boolean protectedBook = b.id == current || b.id == next;
            if (b.finished) out.add(b.id);
            else if (protectedBook) continue;
            else if (afterFinish && !b.manual && keepSeries != null && !keepSeries.contains(b.series)) out.add(b.id);
            else if (now - b.lastUsed() >= STALE_MS) out.add(b.id);
        }
        return out;
    }

    /** Platz für ein neues Buch im Rahmen: die am längsten nicht gehörten Bücher zuerst. Nie angeheftete, nie die in keep
     *  (aktuelles Buch und Bände, die vor dem neuen an der Reihe sind) und nie in der letzten Woche gehörte, nicht fertige.
     *  Liefert die zu löschenden Bücher, oder null, wenn es trotzdem nicht passt. */
    static List<Integer> makeRoom(Collection<Book> books, long needed, long limit, Set<Integer> keep, long now) {
        long used = 0;
        List<Book> candidates = new ArrayList<>();
        for (Book b : books) {
            used += b.bytes;
            boolean recent = !b.finished && b.lastPlayedAt > 0 && now - b.lastPlayedAt < RECENT_MS;
            if (!b.pinned && !keep.contains(b.id) && !recent) candidates.add(b);
        }
        candidates.sort((a, b) -> Long.compare(a.lastUsed(), b.lastUsed()));
        List<Integer> out = new ArrayList<>();
        for (Book b : candidates) {
            if (used + needed <= limit) break;
            used -= b.bytes;
            out.add(b.id);
        }
        return used + needed <= limit ? out : null;
    }

    /** Welche Bücher aus dem Plan (aktuelles zuerst, dann die nächsten Bände) jetzt geladen werden sollen:
     *  die nächsten Bände erst, wenn das aktuelle Buch zu AHEAD_FROM gehört ist. */
    static List<Integer> wanted(List<Integer> plan, double currentProgress) {
        if (plan.isEmpty() || currentProgress >= AHEAD_FROM) return new ArrayList<>(plan);
        List<Integer> out = new ArrayList<>();
        out.add(plan.get(0));
        return out;
    }
}
