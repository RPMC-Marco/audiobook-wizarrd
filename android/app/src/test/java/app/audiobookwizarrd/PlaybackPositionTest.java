package app.audiobookwizarrd;

import org.junit.Test;
import static org.junit.Assert.*;

public class PlaybackPositionTest {
    @Test public void positionAcrossTracksIncludesOffsets() {
        assertEquals(37000L, PlaybackPosition.globalMs(new long[]{0, 30000}, 1, 7000));
    }
    @Test public void restoreUsesCorrectTrackAndLocalPosition() {
        assertEquals(1, PlaybackPosition.trackFor(new long[]{0, 30000, 60000}, 37500));
        assertEquals(7500L, PlaybackPosition.localMs(new long[]{0, 30000, 60000}, 37500));
    }
    @Test public void bookDurationAndSeekingAcrossBoundary() {
        long[] starts = {0, 30000, 60000};
        assertEquals(90000L, PlaybackPosition.totalMs(starts, new long[]{30000, 30000, 30000}, 0));
        assertEquals(2, PlaybackPosition.trackFor(starts, 61000));
        assertEquals(1000L, PlaybackPosition.localMs(starts, 61000));
    }
    @Test public void failedSyncTimeIsIncludedInNextClose() {
        java.util.ArrayList<String> sent = new java.util.ArrayList<>();
        PlaybackPosition.Progress progress = new PlaybackPosition.Progress((id, close, position, listened) -> {
            sent.add(id + ":" + close + ":" + listened);
            if (sent.size() == 1) throw new Exception("network");
        });
        progress.send("a", false, 1000, 2000);
        progress.send("a", true, 2000, 3000);
        assertEquals(java.util.Arrays.asList("a:false:2000", "a:true:5000"), sent);
    }
    @Test public void failedCloseIsRetriedBeforeAnotherSession() {
        java.util.ArrayList<String> sent = new java.util.ArrayList<>();
        PlaybackPosition.Progress progress = new PlaybackPosition.Progress((id, close, position, listened) -> {
            sent.add(id + ":" + close + ":" + listened);
            if (sent.size() == 1) throw new Exception("network");
        });
        progress.send("a", true, 1000, 2000);
        progress.send("b", false, 3000, 4000);
        assertEquals(java.util.Arrays.asList("a:true:2000", "a:true:2000", "b:false:4000"), sent);
    }
    @Test public void missingOffsetUsesPreviousTrackEnd() {
        assertEquals(30000L, PlaybackPosition.startMs(false, 0, 0, 30000));
        assertEquals(42000L, PlaybackPosition.startMs(true, 42000, 0, 30000));
    }
    @Test public void clampNegativeTimes() {
        assertEquals(0L, PlaybackPosition.globalMs(new long[]{0}, 0, -42));
        assertEquals(0, PlaybackPosition.trackFor(new long[]{0}, -1));
    }

    @Test public void chapterAtPositionAndItsEnd() {
        long[] starts = {0, 600_000, 1_500_000}, ends = {600_000, 0, 0};
        assertEquals(-1, PlaybackPosition.chapterAt(new long[0], 5_000));
        assertEquals(0, PlaybackPosition.chapterAt(starts, 0));
        assertEquals(1, PlaybackPosition.chapterAt(starts, 600_000));
        assertEquals(2, PlaybackPosition.chapterAt(starts, 9_000_000));
        assertEquals(600_000, PlaybackPosition.chapterEndMs(starts, ends, 0, 2_000_000));
        assertEquals(1_500_000, PlaybackPosition.chapterEndMs(starts, ends, 1, 2_000_000));  // ohne Ende: nächster Beginn
        assertEquals(2_000_000, PlaybackPosition.chapterEndMs(starts, ends, 2, 2_000_000));  // letztes: Buchende
    }

    @Test public void secondStartOfSameBookDoesNotReload() {
        assertTrue(PlaybackPosition.sameStart(5, 5, true, true, false, true, false));
        assertTrue(PlaybackPosition.sameStart(5, 5, true, false, true, true, false));
        assertFalse(PlaybackPosition.sameStart(6, 5, true, false, true, true, false));
        assertFalse(PlaybackPosition.sameStart(5, 5, false, false, true, true, false));
        assertFalse(PlaybackPosition.sameStart(5, 5, true, false, true, false, false));
        assertFalse(PlaybackPosition.sameStart(5, 5, true, false, true, true, true));
        assertFalse(PlaybackPosition.sameStart(5, 5, true, false, false, true, false));
    }
}
