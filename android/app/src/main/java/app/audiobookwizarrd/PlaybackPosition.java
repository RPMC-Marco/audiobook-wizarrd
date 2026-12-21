package app.audiobookwizarrd;

/** Audiobookshelf positioniert über das ganze Buch, ExoPlayer innerhalb eines Tracks. */
final class PlaybackPosition {
    private PlaybackPosition() { }
    static long globalMs(long[] offsets, int index, long localMs) {
        return (index >= 0 && index < offsets.length ? offsets[index] : 0) + Math.max(0, localMs);
    }
    /** Ab diesem Abstand fragt die App, wo es weitergehen soll. */
    static final long CONFLICT_MS = 120_000;
    /** Hörstand-Konflikt: offline gehört (noch nicht übertragen) und seit dessen Beginn anderswo weitergehört, mit
     *  mehr als CONFLICT_MS Abstand. pendingSince: Beginn der ältesten wartenden Sitzung, 0 ohne. */
    static boolean conflict(long localMs, long serverMs, long serverUpdated, long pendingSince) {
        return pendingSince > 0 && serverUpdated > pendingSince && Math.abs(localMs - serverMs) > CONFLICT_MS;
    }
    /** Gilt ein erneuter Start als derselbe? Dann lädt der Dienst nicht neu (Doppeltipp beim Puffern), ausser nach
     *  einem Fehler, am Buchende oder wenn noch nichts geladen ist. */
    static boolean sameStart(int book, int current, boolean sameServer, boolean loading, boolean hasItems, boolean noError, boolean ended) {
        return book > 0 && book == current && sameServer && noError && !ended && (loading || hasItems);
    }
    /** Used only on PlaybackService's single network executor, in submission order. */
    static final class Progress {
        interface Transport { void send(String id, boolean close, long position, long listened) throws Exception; }
        private final Transport transport;
        private final java.util.ArrayDeque<Pending> failed = new java.util.ArrayDeque<>();
        private static final class Pending {
            final String id;
            final boolean close;
            final long position, listened;
            Pending(String id, boolean close, long position, long listened) {
                this.id = id; this.close = close; this.position = position; this.listened = listened;
            }
        }
        private volatile int pending;
        Progress(Transport transport) { this.transport = transport; }
        /** Anzahl noch nicht übertragener Stände (für die Anzeige «wartet»). */
        int pending() { return pending; }
        void retryPending() {
            int retries = failed.size();
            for (int i = 0; i < retries; i++) {
                Pending prior = failed.removeFirst();
                try { transport.send(prior.id, prior.close, prior.position, prior.listened); }
                catch (Exception e) { failed.addLast(prior); }
            }
            pending = failed.size();
        }
        void send(String id, boolean close, long position, long listened) {
            // A failed sync is not replayed after a newer position or close: carry its time forward.
            java.util.Iterator<Pending> it = failed.iterator();
            while (it.hasNext()) {
                Pending prior = it.next();
                if (prior.id.equals(id) && !prior.close) {
                    listened += prior.listened;
                    it.remove();
                }
            }
            retryPending();
            try { transport.send(id, close, position, listened); }
            catch (Exception e) { failed.addLast(new Pending(id, close, position, listened)); }
            pending = failed.size();
        }
    }
    static long startMs(boolean provided, long value, long previousStart, long previousDuration) {
        return provided ? Math.max(0, value) : Math.max(0, previousStart + previousDuration);
    }
    static long totalMs(long[] offsets, long[] durations, long declaredMs) {
        long total = Math.max(0, declaredMs);
        for (int i = 0; i < offsets.length && i < durations.length; i++) {
            total = Math.max(total, Math.max(0, offsets[i]) + Math.max(0, durations[i]));
        }
        return total;
    }
    static int trackFor(long[] offsets, long globalMs) {
        int result = 0;
        for (int i = 1; i < offsets.length; i++) {
            if (globalMs < offsets[i]) break;
            result = i;
        }
        return result;
    }
    static long localMs(long[] offsets, long globalMs) {
        int index = trackFor(offsets, globalMs);
        return Math.max(0, globalMs - (offsets.length > index ? offsets[index] : 0));
    }
    /** Kapitel an dieser Stelle im Buch (letzter Beginn davor), -1 ohne Kapitel. */
    static int chapterAt(long[] starts, long globalMs) {
        int result = -1;
        for (int i = 0; i < starts.length; i++) {
            if (globalMs < starts[i]) break;
            result = i;
        }
        return result;
    }
    /** Ende eines Kapitels: angegebenes Ende, sonst Beginn des nächsten, beim letzten das Buchende. */
    static long chapterEndMs(long[] starts, long[] ends, int index, long bookMs) {
        if (index < ends.length && ends[index] > starts[index]) return ends[index];
        if (index + 1 < starts.length) return starts[index + 1];
        return Math.max(starts[index], bookMs);
    }
}
