package app.audiobookwizarrd;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.assertNull;

import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

public class OfflineRulesTest {
    private static final long NOW = 100 * OfflineRules.DAY;
    private static final long GB = OfflineStore.GB;
    private final Set<String> keep = new HashSet<>(Arrays.asList("e1", "e2"));

    private static OfflineRules.Book book(int id, String series, long gb, long daysAgo, boolean pinned, boolean finished) {
        return new OfflineRules.Book(id, series, gb * GB, NOW - 40 * OfflineRules.DAY, NOW - daysAgo * OfflineRules.DAY, pinned, finished);
    }

    @Test public void fertigGehoertSofortWegAusserAngeheftet() {
        List<OfflineRules.Book> books = Arrays.asList(book(1, "e1", 1, 0, false, true), book(2, "e1", 1, 0, true, true), book(3, "e1", 1, 0, false, false));
        assertEquals(Collections.singletonList(1), OfflineRules.expired(books, 3, 4, keep, NOW, false));
    }
    @Test public void nachVierWochenOhneHoerenWeg() {
        List<OfflineRules.Book> books = Arrays.asList(book(5, "e1", 1, 29, false, false), book(6, "e1", 1, 27, false, false),
            book(3, "e1", 1, 60, false, false), book(7, "e9", 1, 60, true, false));
        // 3 ist das aktuelle Buch, 7 angeheftet
        assertEquals(Collections.singletonList(5), OfflineRules.expired(books, 3, 4, keep, NOW, false));
    }
    @Test public void nieGehoertZaehltAbDownload() {
        OfflineRules.Book fresh = new OfflineRules.Book(8, "e1", GB, NOW - 2 * OfflineRules.DAY, 0, false, false);
        OfflineRules.Book old = new OfflineRules.Book(9, "e1", GB, NOW - 30 * OfflineRules.DAY, 0, false, false);
        assertEquals(Collections.singletonList(9), OfflineRules.expired(Arrays.asList(fresh, old), 3, 4, keep, NOW, false));
    }
    @Test public void nachBuchendeFremdeSerienWeg() {
        List<OfflineRules.Book> books = Arrays.asList(book(1, "e1", 1, 1, false, false), book(2, "e2", 1, 1, false, false),
            book(3, "e3", 1, 1, false, false), book(4, "e3", 1, 1, true, false));
        assertEquals(Collections.emptyList(), OfflineRules.expired(books, 1, 2, keep, NOW, false));
        assertEquals(Collections.singletonList(3), OfflineRules.expired(books, 1, 2, keep, NOW, true));
    }
    @Test public void platzMachenLoeschtAmLaengstenNichtGehoertes() {
        List<OfflineRules.Book> books = Arrays.asList(book(1, "e1", 2, 1, false, false), book(2, "e1", 1, 10, false, false),
            book(3, "e1", 1, 8, false, false), book(4, "e1", 1, 20, true, false));
        // 5 GB belegt, Rahmen 5 GB, neues Buch 1,5 GB: erst 2 (10 Tage), dann 3 (8 Tage); 1 ist aktuell, 4 angeheftet
        assertEquals(Arrays.asList(2, 3), OfflineRules.makeRoom(books, 3 * GB / 2, 5 * GB, ids(1), NOW));
        assertEquals(Collections.emptyList(), OfflineRules.makeRoom(books, GB, 6 * GB, ids(1), NOW));
    }
    @Test public void passtNichtWennNurGeschuetzteBleiben() {
        List<OfflineRules.Book> books = Arrays.asList(book(1, "e1", 2, 10, false, false), book(2, "e1", 2, 10, false, false), book(4, "e1", 1, 20, true, false));
        assertNull(OfflineRules.makeRoom(books, GB, 5 * GB, ids(1, 2), NOW));
    }
    @Test public void kuerzlichGehoertesBleibtFuerAndereBuecher() {
        // Buch 1 lief gestern und ist nicht fertig; ein ungehörter Folgeband (2) darf weg, Buch 1 nicht
        OfflineRules.Book ahead = new OfflineRules.Book(2, "e2", 2 * GB, NOW, 0, false, false);
        List<OfflineRules.Book> books = Arrays.asList(book(1, "e1", 2, 1, false, false), ahead);
        assertEquals(Collections.singletonList(2), OfflineRules.makeRoom(books, 2 * GB, 5 * GB, ids(3), NOW));
        assertNull(OfflineRules.makeRoom(books, 4 * GB, 5 * GB, ids(3), NOW));
        // nach einer Woche ohne Hören wieder frei
        assertEquals(Arrays.asList(1), OfflineRules.makeRoom(Arrays.asList(book(1, "e1", 2, 8, false, false), ahead), 2 * GB, 5 * GB, ids(2), NOW));
    }
    @Test public void naechsteBaendeErstAbEinemFuenftel() {
        List<Integer> plan = Arrays.asList(5, 6, 7, 8);
        assertEquals(Collections.singletonList(5), OfflineRules.wanted(plan, 0.19));
        assertEquals(plan, OfflineRules.wanted(plan, 0.2));
        assertEquals(Collections.emptyList(), OfflineRules.wanted(Collections.emptyList(), 0));
    }

    private static Set<Integer> ids(Integer... ids) { return new HashSet<>(Arrays.asList(ids)); }

    @Test public void fileCompleteOnlyWithExpectedSize() {
        assertTrue(OfflineRules.complete(400, 400));
        assertFalse(OfflineRules.complete(399, 400));
        assertFalse(OfflineRules.complete(800, 400));
        assertTrue(OfflineRules.complete(10, 0));
        assertFalse(OfflineRules.complete(0, 0));
    }
}
