package app.audiobookwizarrd;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.webkit.CookieManager;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Arrays;
import java.util.Comparator;

/** Cover für Android Auto, Benachrichtigung und Widget: content://…covers/<Element>. Lädt das Cover mit der Anmeldung
 *  der App vom eigenen ABW-Server, verkleinert es und hält es im Cache. Nicht exportiert: Android Auto bekommt nur
 *  einzelne Adressen freigegeben (grantUriPermission). */
public final class CoverProvider extends ContentProvider {
    private static final int SIZE = 512, KEEP = 300;
    private static final Object lock = new Object();

    static String authority(Context c) { return c.getPackageName() + ".covers"; }

    static Uri uri(Context c, String item) {
        return item == null || item.isEmpty() ? null : new Uri.Builder().scheme("content").authority(authority(c)).appendPath(item).build();
    }

    /** Server und Cookie der Anmeldung in der App; null ohne Anmeldung. */
    static String[] credentials(Context c) {
        String origin = c.getSharedPreferences("abw", Context.MODE_PRIVATE).getString("server", "");
        if (origin.isEmpty()) return null;
        try {
            String cookie = CookieManager.getInstance().getCookie(origin + "/api/player/start");
            return cookie == null || cookie.isEmpty() ? null : new String[]{origin, cookie};
        } catch (RuntimeException e) { return null; }  // WebView fehlt oder wird gerade aktualisiert
    }

    static File cached(Context c, String item) { return new File(new File(c.getCacheDir(), "covers"), item + ".jpg"); }

    /** Cover holen, falls nicht im Cache; liefert die Datei oder null (kein Netz, keine Anmeldung, kein Cover). */
    static File fetch(Context c, String item) {
        if (item == null || !item.matches("[A-Za-z0-9_-]{1,128}")) return null;
        File f = cached(c, item);
        if (f.isFile()) return f;
        String[] auth = credentials(c);
        if (auth == null) return null;
        try {
            HttpURLConnection con = (HttpURLConnection) new URL(auth[0] + "/api/cover/" + item).openConnection();
            con.setInstanceFollowRedirects(false);
            con.setConnectTimeout(5000); con.setReadTimeout(15000);
            con.setRequestProperty("Cookie", auth[1]);
            OfflineStore.appHeaders(con);
            try {
                if (con.getResponseCode() != 200) return null;
                ByteArrayOutputStream buf = new ByteArrayOutputStream();
                try (InputStream in = con.getInputStream()) {
                    byte[] b = new byte[16384];
                    for (int n; (n = in.read(b)) > 0; ) { buf.write(b, 0, n); if (buf.size() > 20_000_000) return null; }
                }
                Bitmap bmp = decode(buf.toByteArray(), SIZE);
                if (bmp == null) return null;
                synchronized (lock) {
                    File dir = f.getParentFile();
                    if (dir != null && !dir.isDirectory() && !dir.mkdirs()) return null;
                    File tmp = new File(dir, item + ".tmp");
                    try (FileOutputStream out = new FileOutputStream(tmp)) { bmp.compress(Bitmap.CompressFormat.JPEG, 85, out); }
                    if (!tmp.renameTo(f)) return null;
                    trim(dir);
                }
                return f;
            } finally { con.disconnect(); }
        } catch (Exception e) { return null; }
    }

    /** Bild auf höchstens size Pixel Kantenlänge. */
    static Bitmap decode(byte[] data, int size) {
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(data, 0, data.length, o);
        if (o.outWidth <= 0 || o.outHeight <= 0) return null;
        int sample = 1;
        while (Math.max(o.outWidth, o.outHeight) / (sample * 2) >= size) sample *= 2;
        o = new BitmapFactory.Options();
        o.inSampleSize = sample;
        Bitmap b = BitmapFactory.decodeByteArray(data, 0, data.length, o);
        if (b == null) return null;
        float scale = Math.min(1f, size / (float) Math.max(b.getWidth(), b.getHeight()));
        return scale < 1f ? Bitmap.createScaledBitmap(b, Math.round(b.getWidth() * scale), Math.round(b.getHeight() * scale), true) : b;
    }

    /** Kleines Bild aus dem Cache (für das Widget), ohne Netz. */
    static Bitmap small(Context c, String item, int size) {
        File f = item == null || item.isEmpty() ? null : cached(c, item);
        if (f == null || !f.isFile()) return null;
        try { return decode(java.nio.file.Files.readAllBytes(f.toPath()), size); } catch (Exception e) { return null; }
    }

    private static void trim(File dir) {
        File[] all = dir.listFiles((d, n) -> n.endsWith(".jpg"));
        if (all == null || all.length <= KEEP) return;
        Arrays.sort(all, Comparator.comparingLong(File::lastModified));
        for (int i = 0; i < all.length - KEEP; i++) //noinspection ResultOfMethodCallIgnored
            all[i].delete();
    }

    @Override public boolean onCreate() { return true; }

    @Nullable @Override public ParcelFileDescriptor openFile(@NonNull Uri uri, @NonNull String mode) throws FileNotFoundException {
        if (!"r".equals(mode) || uri.getPathSegments().size() != 1) throw new FileNotFoundException();
        File f = fetch(getContext(), uri.getLastPathSegment());
        if (f == null) throw new FileNotFoundException();
        return ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Nullable @Override public String getType(@NonNull Uri uri) { return "image/jpeg"; }
    @Nullable @Override public Cursor query(@NonNull Uri uri, @Nullable String[] p, @Nullable String s, @Nullable String[] a, @Nullable String o) { return null; }
    @Nullable @Override public Uri insert(@NonNull Uri uri, @Nullable ContentValues v) { return null; }
    @Override public int delete(@NonNull Uri uri, @Nullable String s, @Nullable String[] a) { return 0; }
    @Override public int update(@NonNull Uri uri, @Nullable ContentValues v, @Nullable String s, @Nullable String[] a) { return 0; }
}
