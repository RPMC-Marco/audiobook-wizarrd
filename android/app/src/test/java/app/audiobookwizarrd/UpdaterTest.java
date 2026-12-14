package app.audiobookwizarrd;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class UpdaterTest {
    @Test public void repo() {
        assertTrue(Updater.validRepo("owner/app-repo"));
        assertFalse(Updater.validRepo(""));
        assertFalse(Updater.validRepo("owner"));
        assertFalse(Updater.validRepo("owner/repo/extra"));
        assertFalse(Updater.validRepo("owner/repo?x=1"));
    }

    @Test public void nurEigeneReleases() {
        assertTrue(Updater.validAsset("o/r", "https://github.com/o/r/releases/download/app-v2.8/app.apk"));
        assertFalse(Updater.validAsset("o/r", "https://github.com/o/other/releases/download/app-v2.8/app.apk"));
        assertFalse(Updater.validAsset("o/r", "http://github.com/o/r/releases/download/app-v2.8/app.apk"));
        assertFalse(Updater.validAsset("o/r", "https://github.com/o/r/releases/download/../../x/app.apk"));
        assertFalse(Updater.validAsset("o/r", "https://github.com/o/rx/releases/download/a.apk"));
        assertFalse(Updater.validAsset("o/r", null));
    }

    @Test public void hex() {
        assertEquals("00ff10", Updater.hex(new byte[] {0, (byte) 0xff, 0x10}));
    }

    @Test public void quiet() {
        assertFalse(Updater.quiet(false, "off", false));
        assertFalse(Updater.quiet(false, null, false));
        assertTrue(Updater.quiet(true, "off", false));
        assertTrue(Updater.quiet(false, "smart", false));
        assertTrue(Updater.quiet(false, "off", true));
    }

    @Test public void notes() {
        assertTrue(Updater.validNotes("o/r", "https://github.com/o/r/releases/tag/app-v2.20"));
        assertFalse(Updater.validNotes("o/r", "https://github.com/o/other/releases/tag/app-v2.20"));
        assertFalse(Updater.validNotes("o/r", "https://example.com/o/r/releases/tag/app-v2.20"));
        assertFalse(Updater.validNotes("o/r", null));
    }
}
