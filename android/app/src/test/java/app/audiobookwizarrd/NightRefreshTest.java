package app.audiobookwizarrd;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

import java.time.ZonedDateTime;

public class NightRefreshTest {
    private static long minutes(String now) { return NightRefresh.delayMs(ZonedDateTime.parse(now)) / 60_000; }

    @Test public void naechsteNachtUmZwei() {
        assertEquals(60, minutes("2026-12-23T01:00:00+01:00[Europe/Zurich]"));
        assertEquals(24 * 60, minutes("2026-12-23T02:00:00+01:00[Europe/Zurich]"));
        assertEquals(4 * 60, minutes("2026-12-23T22:00:00+01:00[Europe/Zurich]"));
    }

    @Test public void sommerzeitBeginn() {
        // 02:00 gibt es in dieser Nacht nicht: es gilt 03:00 Sommerzeit, also eine echte Stunde nach 01:00
        assertEquals(60, minutes("2027-03-28T01:00:00+01:00[Europe/Zurich]"));
    }
}
