package app.audiobookwizarrd;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.List;
import java.util.Locale;
import org.json.JSONObject;
import org.junit.Before;
import org.junit.Test;

public class CarShelfTest {
    private static final long MIN = 60_000;

    @Before public void deutsch() { Locale.setDefault(Locale.GERMAN); }

    @Test public void listeVomServer() throws Exception {
        JSONObject shelf = new JSONObject("{\"continue\": [{\"book_id\": 7, \"title\": \"Tot\", \"author\": \"Stephen King\", \"cover\": \"/api/cover/li_ab-1\","
            + " \"progress\": 0.18, \"min_left\": 680}, {\"book_id\": 0, \"title\": \"kaputt\"}, {\"book_id\": 8, \"title\": \"\"},"
            + " {\"book_id\": 9, \"title\": \"Fremd\", \"cover\": \"https://example.org/x.jpg\", \"progress\": 3}], \"next\": []}");
        List<CarShelf.Entry> list = CarShelf.parse(shelf, "continue");
        assertEquals(2, list.size());
        assertEquals(7, list.get(0).bookId);
        assertEquals("li_ab-1", list.get(0).cover);
        assertEquals(680, list.get(0).minutesLeft);
        assertEquals("", list.get(1).cover);  // nur ABW-Cover-Routen
        assertEquals(1.0, list.get(1).progress, 0.0001);
        assertTrue(CarShelf.parse(shelf, "next").isEmpty());
        assertTrue(CarShelf.parse(null, "next").isEmpty());
    }
    @Test public void buchKennung() {
        assertEquals(123, CarShelf.bookOf("book:123"));
        assertEquals(0, CarShelf.bookOf("book:"));
        assertEquals(0, CarShelf.bookOf("note:login"));
        assertEquals(0, CarShelf.bookOf("book:1;2"));
        assertEquals(0, CarShelf.bookOf(null));
    }
    @Test public void tempoStufen() {
        assertEquals(1.2f, CarShelf.nextSpeed(1f), 0.001);
        assertEquals(1.5f, CarShelf.nextSpeed(1.3f), 0.001);
        assertEquals(1f, CarShelf.nextSpeed(2f), 0.001);
        assertEquals(1f, CarShelf.nextSpeed(2.5f), 0.001);
    }
    @Test public void kapitelZurueck() {
        long[] starts = {0, 10 * MIN, 35 * MIN};
        assertEquals(10 * MIN, CarShelf.chapterBack(starts, 12 * MIN));      // mitten im Kapitel: an seinen Anfang
        assertEquals(0, CarShelf.chapterBack(starts, 10 * MIN + 2000));      // kurz nach dem Anfang: ins vorherige
        assertEquals(0, CarShelf.chapterBack(starts, 1000));                 // erstes Kapitel: Anfang
        assertEquals(0, CarShelf.chapterBack(new long[0], 5 * MIN));
    }
    @Test public void texte() {
        assertEquals("noch 38 min", CarShelf.left(38));
        assertEquals("noch 6 h 05 min", CarShelf.left(365));
        assertEquals("Kapitel 4 von 11 · noch 38 min", CarShelf.widgetLine(true, 3, 11, 38));
        assertEquals("Pausiert · noch 11 h 20 min", CarShelf.widgetLine(false, 3, 11, 680));
        assertEquals("noch 12 min", CarShelf.widgetLine(true, 0, 1, 12));
        Locale.setDefault(Locale.ENGLISH);
        assertEquals("Chapter 2 of 3 · 5 min left", CarShelf.widgetLine(true, 1, 3, 5));
    }
    @Test public void sprachsuche() {
        assertEquals("der dunkle turm 3 tot", CarShelf.fold("Der dunkle Turm 3 · Tot."));
        assertEquals("strasse uber", CarShelf.fold("Straße  Über"));
        assertEquals("", CarShelf.fold(null));
    }
}
