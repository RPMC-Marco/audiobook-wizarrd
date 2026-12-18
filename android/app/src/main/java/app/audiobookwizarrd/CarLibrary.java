package app.audiobookwizarrd;

import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import androidx.media3.common.MediaItem;
import androidx.media3.common.MediaMetadata;
import androidx.media3.session.MediaConstants;
import com.google.common.collect.ImmutableList;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;
import org.json.JSONObject;

/** Bücherliste für Android Auto: drei Reiter (Weiterhören, Als Nächstes, Offline), darin abspielbare Bücher «book:<id>». */
@androidx.annotation.OptIn(markerClass = androidx.media3.common.util.UnstableApi.class)
final class CarLibrary {
    private CarLibrary() {}

    /** Zuletzt gelieferte Einträge, für onGetItem. */
    private static final ConcurrentHashMap<String, MediaItem> known = new ConcurrentHashMap<>();

    static MediaItem known(String mediaId) { return known.get(mediaId); }

    static MediaItem root() {
        Bundle style = new Bundle();
        style.putInt(MediaConstants.EXTRAS_KEY_CONTENT_STYLE_PLAYABLE, MediaConstants.EXTRAS_VALUE_CONTENT_STYLE_LIST_ITEM);
        style.putInt(MediaConstants.EXTRAS_KEY_CONTENT_STYLE_BROWSABLE, MediaConstants.EXTRAS_VALUE_CONTENT_STYLE_LIST_ITEM);
        return folder(CarShelf.ROOT, "AudioBook Wizarrd", style);
    }

    /** Inhalt eines Ordners; läuft auf dem Netz-Thread des Dienstes. */
    static ImmutableList<MediaItem> children(Context c, String parentId) {
        L.load(c);
        if (CarShelf.ROOT.equals(parentId)) return ImmutableList.of(
            folder(CarShelf.CONTINUE, L.t("Weiterhören", "Continue listening", "Reprendre l'écoute"), null),
            folder(CarShelf.NEXT, L.t("Als Nächstes", "Next", "À suivre"), null),
            folder(CarShelf.OFFLINE, L.t("Offline", "Offline", "Hors ligne"), null));
        if (CarShelf.OFFLINE.equals(parentId)) {
            ImmutableList.Builder<MediaItem> out = ImmutableList.builder();
            List<JSONObject> books = OfflineStore.readyBooks(c);
            for (JSONObject e : books) {
                long duration = Math.round(e.optDouble("duration", 0) * 1000), pos = e.optLong("positionMs", 0);
                double progress = duration > 0 ? Math.min(1, pos / (double) duration) : 0;
                out.add(book(c, e.optInt("id"), e.optString("title", ""), e.optString("author", ""), CarShelf.coverItem(e.optString("cover", "")),
                    progress, duration > 0 ? Math.max(0, (duration - pos) / 60_000) : -1));
            }
            return books.isEmpty() ? ImmutableList.of(note("offline-empty", L.t("Keine Bücher auf dem Handy", "No books on the phone", "Aucun livre sur le téléphone"))) : out.build();
        }
        if (!CarShelf.CONTINUE.equals(parentId) && !CarShelf.NEXT.equals(parentId)) return ImmutableList.of();
        String[] auth = CoverProvider.credentials(c);
        if (auth == null) return ImmutableList.of(note("login", L.t("Am Handy in ABW anmelden", "Sign in to ABW on your phone", "Connectez-vous à ABW sur le téléphone")));
        JSONObject shelf;
        try { shelf = OfflineStore.request(auth[0], auth[1], "GET", "/api/player/shelf", null, 8000); }
        catch (Exception e) {
            return ImmutableList.of(note("no-network", L.t("Kein Netz: Bücher unter «Offline» spielen trotzdem", "No network: books under “Offline” still play", "Pas de réseau : les livres « Hors ligne » restent lisibles")));
        }
        List<CarShelf.Entry> list = CarShelf.parse(shelf, parentId);
        if (list.isEmpty()) return ImmutableList.of(note("empty-" + parentId, CarShelf.CONTINUE.equals(parentId)
            ? L.t("Nichts angefangen", "Nothing in progress", "Rien en cours") : L.t("Nichts als Nächstes", "Nothing next", "Rien à suivre")));
        ImmutableList.Builder<MediaItem> out = ImmutableList.builder();
        for (CarShelf.Entry x : list) out.add(book(c, x.bookId, x.title, x.author, x.cover, x.progress, x.minutesLeft));
        return out.build();
    }

    /** Sprachsuche («spiele … auf AudioBook Wizarrd»): erstes Buch aus Weiterhören, Als Nächstes und Offline, dessen
     *  Titel oder Autor die Suche enthält; leere Suche oder kein Treffer: 0. Läuft auf dem Netz-Thread. */
    static int search(Context c, String query) {
        String q = CarShelf.fold(query);
        if (q.isEmpty()) return 0;
        for (String tab : new String[]{CarShelf.CONTINUE, CarShelf.NEXT, CarShelf.OFFLINE})
            for (MediaItem item : children(c, tab)) {
                int book = CarShelf.bookOf(item.mediaId);
                CharSequence title = item.mediaMetadata.title, artist = item.mediaMetadata.artist;
                if (book > 0 && (CarShelf.fold(title == null ? "" : title.toString()).contains(q)
                        || CarShelf.fold(artist == null ? "" : artist.toString()).contains(q))) return book;
            }
        return 0;
    }

    /** Android Auto darf das Cover eines Eintrags lesen. */
    static void grant(Context c, String pkg, MediaItem item) {
        Uri art = item.mediaMetadata.artworkUri;
        if (art != null && pkg != null) c.grantUriPermission(pkg, art, Intent.FLAG_GRANT_READ_URI_PERMISSION);
    }

    private static MediaItem folder(String id, String title, Bundle extras) {
        MediaItem item = new MediaItem.Builder().setMediaId(id).setMediaMetadata(new MediaMetadata.Builder().setTitle(title)
            .setIsBrowsable(true).setIsPlayable(false).setMediaType(MediaMetadata.MEDIA_TYPE_FOLDER_AUDIO_BOOKS).setExtras(extras).build()).build();
        known.put(id, item);
        return item;
    }

    private static MediaItem note(String id, String text) {
        return new MediaItem.Builder().setMediaId("note:" + id).setMediaMetadata(new MediaMetadata.Builder().setTitle(text)
            .setIsBrowsable(false).setIsPlayable(false).build()).build();
    }

    private static MediaItem book(Context c, int id, String title, String author, String cover, double progress, long minutesLeft) {
        Bundle extras = new Bundle();
        extras.putInt(MediaConstants.EXTRAS_KEY_COMPLETION_STATUS, progress > 0
            ? MediaConstants.EXTRAS_VALUE_COMPLETION_STATUS_PARTIALLY_PLAYED : MediaConstants.EXTRAS_VALUE_COMPLETION_STATUS_NOT_PLAYED);
        if (progress > 0) extras.putDouble(MediaConstants.EXTRAS_KEY_COMPLETION_PERCENTAGE, progress);
        MediaMetadata.Builder m = new MediaMetadata.Builder().setTitle(title).setArtist(author)
            .setSubtitle(minutesLeft >= 0 ? CarShelf.left(minutesLeft) : author)
            .setIsBrowsable(false).setIsPlayable(true).setMediaType(MediaMetadata.MEDIA_TYPE_AUDIO_BOOK).setExtras(extras);
        Uri art = CoverProvider.uri(c, cover);
        if (art != null) m.setArtworkUri(art);
        MediaItem item = new MediaItem.Builder().setMediaId(CarShelf.BOOK + id).setMediaMetadata(m.build()).build();
        known.put(item.mediaId, item);
        return item;
    }
}
