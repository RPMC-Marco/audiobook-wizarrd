package app.audiobookwizarrd;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class PlayerPrefsTest {
    private static final long MIN = 60_000;
    private final long[] starts = {0, 10 * MIN, 35 * MIN, 50 * MIN};
    private final long[] ends = {10 * MIN, 35 * MIN, 50 * MIN, 80 * MIN};

    @Test public void kapitelende() {
        assertArrayEquals(new long[]{-1, 35 * MIN}, PlayerPrefs.sleepTarget("chapter", 12 * MIN, starts, ends, 1f, new PlayerPrefs.Settings(), 30));
    }
    @Test public void klugNimmtErstesKapitelendeImFenster() {
        // ab Minute 12: Kapitelende nach 23 min (35) liegt im Fenster 20–40
        assertArrayEquals(new long[]{-1, 35 * MIN}, PlayerPrefs.sleepTarget("smart", 12 * MIN, starts, ends, 1f, new PlayerPrefs.Settings(), 30));
        // doppeltes Tempo: 23 min Buch sind 11,5 min echt, erst Minute 50 (19 min echt) ... dann 80 (34 min echt)
        assertArrayEquals(new long[]{-1, 80 * MIN}, PlayerPrefs.sleepTarget("smart", 12 * MIN, starts, ends, 2f, new PlayerPrefs.Settings(), 30));
    }
    @Test public void klugOhnePassendesKapitelNimmtObergrenze() {
        assertArrayEquals(new long[]{40 * MIN, -1}, PlayerPrefs.sleepTarget("smart", 0, new long[0], new long[0], 1f, new PlayerPrefs.Settings(), 30));
    }
    @Test public void minuten() {
        assertArrayEquals(new long[]{15 * MIN, -1}, PlayerPrefs.sleepTarget("minutes", 0, starts, ends, 1f, new PlayerPrefs.Settings(), 15));
    }
    @Test public void zurueckspulenNachPause() {
        assertEquals(0, PlayerPrefs.rewindMs(30_000));
        assertEquals(5_000, PlayerPrefs.rewindMs(2 * MIN));
        assertEquals(15_000, PlayerPrefs.rewindMs(20 * MIN));
        assertEquals(30_000, PlayerPrefs.rewindMs(2 * 60 * MIN));
    }
    @Test public void timerWiederholen() {
        PlayerPrefs.Settings s = new PlayerPrefs.Settings();
        assertTrue(PlayerPrefs.repeatSleep(s, 1_000, 1_000 + 10 * MIN));
        assertFalse(PlayerPrefs.repeatSleep(s, 1_000, 1_000 + 31 * MIN));
        assertFalse(PlayerPrefs.repeatSleep(s, 0, 10 * MIN));  // Timer nicht selbst abgelaufen
        s.repeat = false;
        assertFalse(PlayerPrefs.repeatSleep(s, 1_000, 1_000 + MIN));
    }

    @Test public void skipIconsWithSecondsOnlyWhereAndroidHasThem() {
        assertEquals(androidx.media3.session.CommandButton.ICON_SKIP_BACK_10, PlayerPrefs.skipIcon(10, false));
        assertEquals(androidx.media3.session.CommandButton.ICON_SKIP_FORWARD_30, PlayerPrefs.skipIcon(30, true));
        assertEquals(androidx.media3.session.CommandButton.ICON_SKIP_BACK, PlayerPrefs.skipIcon(20, false));
        assertEquals(androidx.media3.session.CommandButton.ICON_SKIP_FORWARD, PlayerPrefs.skipIcon(45, true));
    }
}
