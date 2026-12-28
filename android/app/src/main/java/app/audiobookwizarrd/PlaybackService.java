package app.audiobookwizarrd;

import android.content.Intent;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.media.AudioManager;
import android.media.ToneGenerator;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.media3.common.AudioAttributes;
import androidx.media3.common.C;
import androidx.media3.common.ForwardingSimpleBasePlayer;
import androidx.media3.common.MediaItem;
import androidx.media3.common.MediaMetadata;
import androidx.media3.common.Player;
import androidx.media3.datasource.DefaultDataSource;
import androidx.media3.datasource.DefaultHttpDataSource;
import androidx.media3.exoplayer.ExoPlayer;
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory;
import androidx.media3.session.CommandButton;
import androidx.media3.datasource.DataSourceBitmapLoader;
import androidx.media3.session.CacheBitmapLoader;
import androidx.media3.session.LibraryResult;
import androidx.media3.session.MediaLibraryService;
import androidx.media3.session.MediaSession;
import androidx.media3.session.SessionCommand;
import androidx.media3.session.SessionCommands;
import androidx.media3.session.SessionResult;

import com.google.common.collect.ImmutableList;
import com.google.common.util.concurrent.Futures;
import com.google.common.util.concurrent.ListenableFuture;
import com.google.common.util.concurrent.SettableFuture;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Wiedergabe, Hörfortschritt, Schlaf-Timer und nächstes Buch laufen hier weiter, auch wenn die WebView pausiert
 *  oder der Bildschirm gesperrt ist. Die Weboberfläche steuert über MainActivity. */
@androidx.annotation.OptIn(markerClass = androidx.media3.common.util.UnstableApi.class)
public class PlaybackService extends MediaLibraryService {
    public static final String ACTION_PLAY_BOOK = "app.audiobookwizarrd.PLAY_BOOK";
    public static final String ACTION_STOP = "app.audiobookwizarrd.STOP";
    public static final String EXTRA_ORIGIN = "origin", EXTRA_COOKIE = "cookie", EXTRA_BOOK = "book", EXTRA_SPEED = "speed", EXTRA_AUTOPLAY = "autoplay";
    private static final long FADE_MS = 30_000;
    private static final SessionCommand EXTEND = new SessionCommand("abw.sleep.extend", Bundle.EMPTY);
    private static final SessionCommand BACK = new SessionCommand("abw.skip.back", Bundle.EMPTY);
    private static final SessionCommand FORWARD = new SessionCommand("abw.skip.forward", Bundle.EMPTY);
    // Nur in Android Auto: Kapitel zurück und Tempo umschalten
    private static final SessionCommand CHAPTER = new SessionCommand("abw.chapter.back", Bundle.EMPTY);
    private static final SessionCommand SPEED = new SessionCommand("abw.speed.next", Bundle.EMPTY);
    /** Gleicher Prozess wie MainActivity: die Oberfläche fragt Timer und Status direkt ab (nur Hauptthread). */
    static volatile PlaybackService instance;

    private ExoPlayer player;
    private ChapterPlayer chapterPlayer;
    private int shownChapter = -1;
    private DefaultHttpDataSource.Factory dataSource;
    private MediaLibrarySession session;
    /** Verbundene Android-Auto-Controller (Paketnamen); solange einer da ist, gibt es Kapitel- und Tempo-Knopf. */
    private final HashSet<String> cars = new HashSet<>();
    private final HashMap<String, Integer> carCount = new HashMap<>();
    /** Audiobookshelf-Element des Covers des laufenden Buchs, für Widget und Auto. */
    private String coverItem = "";
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final ArrayList<Long> offsets = new ArrayList<>();
    private final ExecutorService network = Executors.newSingleThreadExecutor();
    // Accessed only on the network executor; old sessions keep their own credentials.
    private final HashMap<String, String[]> credentials = new HashMap<>();
    private final PlaybackPosition.Progress progress = new PlaybackPosition.Progress((id, close, position, elapsed) -> {
        String[] auth = credentials.get(id);
        if (auth == null) throw new IllegalStateException("Unknown session");
        JSONObject body = new JSONObject();
        body.put("currentTime", position / 1000.0);
        body.put("timeListened", elapsed / 1000.0);
        request(auth[0], auth[1], "/api/player/session/" + id + (close ? "/close" : "/sync"), body);
        syncedAt = System.currentTimeMillis();
    });
    private String sessionId, server, auth;
    /** Offline geladenes Buch: lokale Hörsitzung statt einer Sitzung in Audiobookshelf. */
    private String localSession;
    private long localStartedAt, localStartMs, localListenedMs;
    private int flushCountdown;
    private int bookId;
    /** false: Buch nur laden und an der Position bereithalten (Player öffnen ohne Abspielen). */
    private boolean autoplay = true;
    private long lastPlayingAt, listeningMs, pausedAt, lastTick;
    private volatile int sequence;
    volatile long syncedAt;
    volatile boolean loading;
    volatile String error = "";
    private long[] chapterStarts = new long[0], chapterEnds = new long[0];

    // Schlaf-Timer: entweder Restzeit beim Abspielen oder Zielposition im Buch
    private String sleepMode = "off";
    private long sleepRemainingMs = -1, sleepTargetMs = -1, shakeAt;
    private String lastSleepMode = "off";
    private int lastSleepMinutes = 0;
    private long sleepEndedAt;
    private boolean toned;
    private ToneGenerator tone;
    private SensorManager sensors;
    private final SensorEventListener shake = new SensorEventListener() {
        @Override public void onSensorChanged(SensorEvent e) {
            double g = Math.sqrt(e.values[0] * e.values[0] + e.values[1] * e.values[1] + e.values[2] * e.values[2]);
            long now = SystemClock.elapsedRealtime();
            if (g > 25 && now - shakeAt > 3000 && player.isPlaying()) { shakeAt = now; extendSleep(5); }
        }
        @Override public void onAccuracyChanged(Sensor sensor, int accuracy) { }
    };

    @Override public void onCreate() {
        super.onCreate();
        L.load(this);
        instance = this;
        PlayerPrefs.Settings s = PlayerPrefs.settings(this);
        dataSource = new DefaultHttpDataSource.Factory();
        // Netz über den ABW-Server, offline geladene Bücher aus Dateien im App-Ordner
        player = new ExoPlayer.Builder(this).setMediaSourceFactory(new DefaultMediaSourceFactory(new DefaultDataSource.Factory(this, dataSource)))
            .setSeekBackIncrementMs(s.skipBack * 1000L).setSeekForwardIncrementMs(s.skipForward * 1000L)
            // Audio-Fokus: andere Apps pausieren, solange das Buch läuft; Anrufe und Navigationsansagen pausieren das Buch
            .setAudioAttributes(new AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_SPEECH).build(), true)
            .setHandleAudioBecomingNoisy(true).build();
        player.addListener(new Player.Listener() {
            @Override public void onIsPlayingChanged(boolean playing) {
                collectTime();
                updateWidget();
                if (playing) {
                    lastPlayingAt = SystemClock.elapsedRealtime();
                    onResume();
                } else {
                    if (player.getPlaybackState() != Player.STATE_ENDED) pausedAt = SystemClock.elapsedRealtime();
                    if (hasSession()) sync(false);
                }
            }
            @Override public void onPlaybackStateChanged(int state) {
                if (state == Player.STATE_READY) { loading = false; updateWidget(); }
                if (state == Player.STATE_ENDED && hasSession()) bookEnded();
            }
            @Override public void onPlayerError(@NonNull androidx.media3.common.PlaybackException e) {
                boolean network = e.errorCode >= 2000 && e.errorCode < 3000;
                if (network && resumeFromFiles(player.getPlayWhenReady())) return;
                loading = false;
                error = network ? L.t("Kein Netz: ohne Verbindung spielen nur offline geladene Bücher.", "No network: without a connection only downloaded books play.", "Pas de réseau : sans connexion, seuls les livres téléchargés peuvent être lus.")
                    : L.t("Wiedergabe gestoppt: ", "Playback stopped: ", "Lecture arrêtée : ") + e.getErrorCodeName();
                // Sonst meldet der nächste Tipp auf Play keine Änderung und der Player bliebe stehen
                player.setPlayWhenReady(false);
            }
            @Override public void onPlayWhenReadyChanged(boolean playWhenReady, int reason) {
                // Play nach einem Abbruch: aus den Dateien weiter, sonst den Stream neu versuchen
                if (!playWhenReady || player.getPlaybackState() != Player.STATE_IDLE || player.getPlayerError() == null
                    || player.getMediaItemCount() == 0) return;
                if (resumeFromFiles(true)) return;
                error = "";
                loading = true;
                player.prepare();
            }
        });
        chapterPlayer = new ChapterPlayer(player);
        session = new MediaLibrarySession.Builder(this, chapterPlayer, new MediaLibrarySession.Callback() {
            @NonNull @Override public MediaSession.ConnectionResult onConnect(@NonNull MediaSession s, @NonNull MediaSession.ControllerInfo c) {
                if (isCar(c)) { carConnected(c.getPackageName(), true); handler.post(PlaybackService.this::settingsChanged); }
                SessionCommands commands = MediaSession.ConnectionResult.DEFAULT_SESSION_AND_LIBRARY_COMMANDS.buildUpon()
                    .add(EXTEND).add(BACK).add(FORWARD).add(CHAPTER).add(SPEED).build();
                MediaSession.ConnectionResult.AcceptedResultBuilder result = new MediaSession.ConnectionResult.AcceptedResultBuilder(s)
                    .setAvailableSessionCommands(commands).setMediaButtonPreferences(buttons());
                // Benachrichtigung und Sperrbildschirm: Sekunden springen statt Datei vor/zurück
                if (s.isMediaNotificationController(c)) result.setAvailablePlayerCommands(MediaSession.ConnectionResult.DEFAULT_PLAYER_COMMANDS.buildUpon()
                    .removeAll(Player.COMMAND_SEEK_TO_PREVIOUS, Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM,
                        Player.COMMAND_SEEK_TO_NEXT, Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM).build());
                return result.build();
            }
            @NonNull @Override public ListenableFuture<SessionResult> onCustomCommand(@NonNull MediaSession s, @NonNull MediaSession.ControllerInfo c,
                                                                                @NonNull SessionCommand command, @NonNull Bundle args) {
                if (EXTEND.customAction.equals(command.customAction)) extendSleep(5);
                else if (BACK.customAction.equals(command.customAction)) skip(-PlayerPrefs.settings(PlaybackService.this).skipBack);
                else if (FORWARD.customAction.equals(command.customAction)) skip(PlayerPrefs.settings(PlaybackService.this).skipForward);
                else if (CHAPTER.customAction.equals(command.customAction)) chapterBack();
                else if (SPEED.customAction.equals(command.customAction)) nextSpeed();
                return Futures.immediateFuture(new SessionResult(SessionResult.RESULT_SUCCESS));
            }
            @Override public void onDisconnected(@NonNull MediaSession s, @NonNull MediaSession.ControllerInfo c) {
                if (isCar(c)) { carConnected(c.getPackageName(), false); handler.post(PlaybackService.this::settingsChanged); }
            }
            @NonNull @Override public ListenableFuture<LibraryResult<MediaItem>> onGetLibraryRoot(@NonNull MediaLibrarySession s,
                    @NonNull MediaSession.ControllerInfo c, @Nullable LibraryParams params) {
                return Futures.immediateFuture(LibraryResult.ofItem(CarLibrary.root(), params));
            }
            @NonNull @Override public ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> onGetChildren(@NonNull MediaLibrarySession s,
                    @NonNull MediaSession.ControllerInfo c, @NonNull String parentId, int page, int pageSize, @Nullable LibraryParams params) {
                if (page > 0) return Futures.immediateFuture(LibraryResult.ofItemList(ImmutableList.of(), params));
                SettableFuture<LibraryResult<ImmutableList<MediaItem>>> result = SettableFuture.create();
                String reader = c.getPackageName();
                network.execute(() -> {
                    ImmutableList<MediaItem> items = CarLibrary.children(PlaybackService.this, parentId);
                    for (MediaItem item : items) CarLibrary.grant(PlaybackService.this, reader, item);
                    result.set(LibraryResult.ofItemList(items, params));
                });
                return result;
            }
            @NonNull @Override public ListenableFuture<LibraryResult<MediaItem>> onGetItem(@NonNull MediaLibrarySession s,
                    @NonNull MediaSession.ControllerInfo c, @NonNull String mediaId) {
                MediaItem item = CarLibrary.known(mediaId);
                return Futures.immediateFuture(item != null ? LibraryResult.ofItem(item, null) : LibraryResult.ofError(androidx.media3.session.SessionError.ERROR_BAD_VALUE));
            }
            /** Android Auto spielt ein Buch aus der Liste: wie in der App starten und die Tracks an Media3 übergeben. */
            @NonNull @Override public ListenableFuture<MediaSession.MediaItemsWithStartPosition> onSetMediaItems(@NonNull MediaSession s,
                    @NonNull MediaSession.ControllerInfo c, @NonNull List<MediaItem> items, int startIndex, long startPositionMs) {
                int book = items.size() == 1 ? CarShelf.bookOf(items.get(0).mediaId) : 0;
                CharSequence query = items.size() == 1 ? items.get(0).requestMetadata.searchQuery : null;
                if (book > 0) return playFromCar(book);
                if (query == null) return MediaLibrarySession.Callback.super.onSetMediaItems(s, c, items, startIndex, startPositionMs);
                // Sprachsuche: passendes Buch suchen, ohne Treffer das zuletzt gehörte
                SettableFuture<MediaSession.MediaItemsWithStartPosition> found = SettableFuture.create();
                network.execute(() -> {
                    int hit = CarLibrary.search(PlaybackService.this, query.toString());
                    if (hit <= 0) hit = PlayerWidget.lastBook(PlaybackService.this);
                    if (hit <= 0) { found.setException(new IllegalStateException(L.t("Kein Treffer", "No match", "Aucun résultat"))); return; }
                    found.setFuture(playFromCar(hit));
                });
                return found;
            }
            /** Play ohne gewähltes Buch (etwa beim Verbinden mit dem Auto): das zuletzt gehörte. */
            @NonNull @Override public ListenableFuture<MediaSession.MediaItemsWithStartPosition> onPlaybackResumption(@NonNull MediaSession s,
                    @NonNull MediaSession.ControllerInfo c) {
                int book = PlayerWidget.lastBook(PlaybackService.this);
                if (book <= 0) book = OfflineStore.lastBook(PlaybackService.this);
                if (book <= 0) return Futures.immediateFailedFuture(new UnsupportedOperationException(L.t("Kein Buch zum Weiterhören", "No book to continue", "Aucun livre à reprendre")));
                return playFromCar(book);
            }
        }).setBitmapLoader(new CacheBitmapLoader(new DataSourceBitmapLoader(DataSourceBitmapLoader.DEFAULT_EXECUTOR_SERVICE.get(),
            new DefaultDataSource.Factory(this), null, 512))).build();
        sensors = (SensorManager) getSystemService(SENSOR_SERVICE);
        handler.postDelayed(ticker, 1000);
    }
    @Override public MediaLibrarySession onGetSession(@NonNull MediaSession.ControllerInfo controllerInfo) { return session; }

    // ---------- Android Auto ----------

    private boolean isCar(MediaSession.ControllerInfo c) { return session != null && (session.isAutoCompanionController(c) || session.isAutomotiveController(c)); }
    private void carConnected(String pkg, boolean on) {
        synchronized (cars) {
            int n = Math.max(0, carCount.getOrDefault(pkg, 0) + (on ? 1 : -1));
            if (n == 0) { carCount.remove(pkg); cars.remove(pkg); } else { carCount.put(pkg, n); cars.add(pkg); }
        }
    }
    private boolean carActive() { synchronized (cars) { return !cars.isEmpty(); } }
    /** Buch für Android Auto starten; die Tracks gehen über die Rückgabe an Media3, das sie setzt und abspielt. */
    private ListenableFuture<MediaSession.MediaItemsWithStartPosition> playFromCar(int book) {
        String[] auth = CoverProvider.credentials(this);
        if (auth == null) return Futures.immediateFailedFuture(new IllegalStateException(L.t("Am Handy in ABW anmelden", "Sign in to ABW on your phone", "Connectez-vous à ABW sur le téléphone")));
        SettableFuture<MediaSession.MediaItemsWithStartPosition> target = SettableFuture.create();
        handler.post(() -> { autoplay = true; startBook(auth[0], auth[1], book, PlayerPrefs.speed(this, book), target); });
        return target;
    }
    /** Anfang des laufenden Kapitels, kurz danach das vorherige; ohne Kapitel die Datei. */
    private void chapterBack() {
        if (player.getMediaItemCount() == 0) return;
        long[] starts = chapterStarts.length > 0 ? chapterStarts : offsetArray();
        seekGlobal(CarShelf.chapterBack(starts, globalTimeMs()));
    }
    private void nextSpeed() {
        if (player.getMediaItemCount() == 0) return;
        float rate = CarShelf.nextSpeed(player.getPlaybackParameters().speed);
        player.setPlaybackSpeed(rate);
        if (bookId > 0) PlayerPrefs.saveSpeed(this, bookId, rate);
        settingsChanged();
    }
    private static int speedIcon(float rate) {
        if (rate < 1.1f) return CommandButton.ICON_PLAYBACK_SPEED_1_0;
        if (rate < 1.3f) return CommandButton.ICON_PLAYBACK_SPEED_1_2;
        if (rate < 1.6f) return CommandButton.ICON_PLAYBACK_SPEED_1_5;
        if (rate < 1.9f) return CommandButton.ICON_PLAYBACK_SPEED_1_8;
        return CommandButton.ICON_PLAYBACK_SPEED_2_0;
    }

    // ---------- Widget ----------

    /** Stand für das Widget: Titel, Kapitel mit Restzeit, Fortschritt im Kapitel (0–1000), Cover. */
    private void updateWidget() {
        if (player.getMediaItemCount() == 0 || bookId <= 0) { PlayerWidget.live(this, false); return; }
        MediaItem item = player.getCurrentMediaItem();
        String title = item == null || item.mediaMetadata.title == null ? "" : item.mediaMetadata.title.toString();
        long pos = globalTimeMs(), length = bookLengthMs();
        float rate = Math.max(0.1f, player.getPlaybackParameters().speed);
        long minutes = length > 0 ? Math.round(Math.max(0, length - pos) / rate / 60_000.0) : 0;
        int chapter = currentChapter();
        int progress;
        if (chapter >= 0) {
            long start = chapterStarts[chapter], end = PlaybackPosition.chapterEndMs(chapterStarts, chapterEnds, chapter, length);
            progress = (int) Math.round(1000.0 * (pos - start) / Math.max(1, end - start));
        } else progress = length > 0 ? (int) Math.round(1000.0 * pos / length) : 0;
        PlayerWidget.show(this, bookId, title, CarShelf.widgetLine(player.isPlaying(), chapter, chapterStarts.length, minutes), progress, coverItem,
            player.isPlaying() || player.getPlayWhenReady(), true);
    }
    /** Knopf im Widget (nur bei laufendem Dienst, Hauptthread). */
    void widgetCommand(String command) {
        if (player.getMediaItemCount() == 0) { updateWidget(); return; }
        PlayerPrefs.Settings s = PlayerPrefs.settings(this);
        if ("toggle".equals(command)) { if (player.getPlayWhenReady()) player.pause(); else player.play(); }
        else if ("back".equals(command)) skip(-s.skipBack);
        else if ("forward".equals(command)) skip(s.skipForward);
        updateWidget();
    }

    private int syncCountdown = 10;
    private final Runnable ticker = new Runnable() {
        @Override public void run() {
            tickSleep();
            int chapter = currentChapter();
            if (chapter != shownChapter) { shownChapter = chapter; chapterPlayer.refresh(); updateWidget(); }
            if (--syncCountdown <= 0) {
                syncCountdown = 10;
                if (hasSession() && player.isPlaying()) { collectTime(); sync(false); updateWidget(); }
                preferFiles();
            }
            handler.postDelayed(this, 1000);
        }
    };

    /** Beim Weiterspielen: nach einer Pause etwas zurück, nachts den Timer von selbst stellen. */
    private void onResume() {
        PlayerPrefs.Settings s = PlayerPrefs.settings(this);
        if (s.rewind && pausedAt > 0) {
            long back = PlayerPrefs.rewindMs(SystemClock.elapsedRealtime() - pausedAt);
            if (back > 0) seekGlobal(Math.max(0, globalTimeMs() - back));
        }
        pausedAt = 0;
        if ("off".equals(sleepMode) && s.nightActive()) setSleep(s.nightMode, s.sleepMinutes);
        else if ("off".equals(sleepMode) && PlayerPrefs.repeatSleep(s, sleepEndedAt, SystemClock.elapsedRealtime()))
            setSleep(lastSleepMode, lastSleepMinutes);
        sleepEndedAt = 0;
    }

    // ---------- Schlaf-Timer ----------

    long sleepLeftMs() {
        if ("off".equals(sleepMode)) return -1;
        if (sleepTargetMs >= 0) return Math.max(0, (long) ((sleepTargetMs - globalTimeMs()) / Math.max(0.1f, player.getPlaybackParameters().speed)));
        return Math.max(0, sleepRemainingMs);
    }
    String sleepMode() { return sleepMode; }
    long sleepRemaining() { return sleepRemainingMs; }
    long sleepTarget() { return sleepTargetMs; }
    /** Der Timer hat die Wiedergabe beendet und seitdem lief nichts. */
    boolean stoppedBySleep() { return sleepEndedAt > 0; }

    void setSleep(String mode, int minutes) {
        toned = false;
        player.setVolume(1f);
        if (!"minutes".equals(mode) && !"chapter".equals(mode) && !"smart".equals(mode)) {
            sleepMode = "off"; sleepRemainingMs = -1; sleepTargetMs = -1;
            sleepEndedAt = 0;
        } else {
            lastSleepMode = mode;
            lastSleepMinutes = minutes;
            long[] t = PlayerPrefs.sleepTarget(mode, globalTimeMs(), chapterStarts, chapterEnds, player.getPlaybackParameters().speed,
                PlayerPrefs.settings(this), minutes);
            sleepMode = t[1] >= 0 ? mode : ("chapter".equals(mode) ? "minutes" : mode);
            sleepRemainingMs = t[0];
            sleepTargetMs = t[1];
        }
        sleepChanged();
    }
    void extendSleep(int minutes) {
        long left = sleepLeftMs();
        if (left < 0) return;
        toned = false;
        player.setVolume(1f);
        sleepMode = "minutes"; sleepTargetMs = -1; sleepRemainingMs = left + minutes * 60_000L;
        sleepChanged();
    }
    private void sleepChanged() {
        boolean on = !"off".equals(sleepMode);
        session.setMediaButtonPreferences(buttons());
        sensors.unregisterListener(shake);
        if (on && PlayerPrefs.settings(this).shake) {
            Sensor acc = sensors.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
            if (acc != null) sensors.registerListener(shake, acc, SensorManager.SENSOR_DELAY_UI);
        }
    }
    /** Knöpfe der Medienbenachrichtigung: Sprungweiten aus den Einstellungen, bei laufendem Timer «+5 min». */
    private ImmutableList<CommandButton> buttons() {
        PlayerPrefs.Settings s = PlayerPrefs.settings(this);
        ImmutableList.Builder<CommandButton> list = ImmutableList.builder();
        list.add(new CommandButton.Builder(PlayerPrefs.skipIcon(s.skipBack, false)).setSessionCommand(BACK).setSlots(CommandButton.SLOT_BACK)
            .setDisplayName(L.t(s.skipBack + " Sekunden zurück", s.skipBack + " seconds back", s.skipBack + " secondes en arrière")).build());
        list.add(new CommandButton.Builder(PlayerPrefs.skipIcon(s.skipForward, true)).setSessionCommand(FORWARD).setSlots(CommandButton.SLOT_FORWARD)
            .setDisplayName(L.t(s.skipForward + " Sekunden vor", s.skipForward + " seconds forward", s.skipForward + " secondes en avant")).build());
        if (carActive()) {
            list.add(new CommandButton.Builder(CommandButton.ICON_PREVIOUS).setSessionCommand(CHAPTER).setSlots(CommandButton.SLOT_OVERFLOW)
                .setDisplayName(L.t("Kapitel zurück", "Previous chapter", "Chapitre précédent")).build());
            float rate = player == null ? 1f : player.getPlaybackParameters().speed;
            list.add(new CommandButton.Builder(speedIcon(rate)).setSessionCommand(SPEED).setSlots(CommandButton.SLOT_OVERFLOW)
                .setDisplayName(L.t("Tempo ", "Speed ", "Vitesse ") + String.format(java.util.Locale.ROOT, "%.1f", rate).replace(".", L.t(",", ".", ",")) + "×").build());
        }
        if (!"off".equals(sleepMode)) list.add(new CommandButton.Builder(CommandButton.ICON_UNDEFINED).setDisplayName("+5 min")
            .setCustomIconResId(android.R.drawable.ic_input_add).setSessionCommand(EXTEND).setSlots(CommandButton.SLOT_OVERFLOW).build());
        return list.build();
    }
    /** Sprungweiten geändert: Knöpfe neu beschriften. */
    void settingsChanged() { session.setMediaButtonPreferences(buttons()); }
    private void skip(int seconds) {
        if (player.getMediaItemCount() == 0) return;
        long target = globalTimeMs() + seconds * 1000L, end = bookLengthMs();
        seekGlobal(Math.max(0, end > 0 ? Math.min(end, target) : target));
    }
    private void tickSleep() {
        long now = SystemClock.elapsedRealtime();
        long delta = lastTick > 0 && player.isPlaying() ? now - lastTick : 0;
        lastTick = now;
        if ("off".equals(sleepMode) || !player.isPlaying()) return;
        if (sleepTargetMs < 0) sleepRemainingMs = Math.max(0, sleepRemainingMs - delta);
        long left = sleepLeftMs();
        PlayerPrefs.Settings s = PlayerPrefs.settings(this);
        if (left <= FADE_MS && s.tone && !toned) {
            toned = true;
            try {
                if (tone == null) tone = new ToneGenerator(AudioManager.STREAM_MUSIC, 40);
                tone.startTone(ToneGenerator.TONE_PROP_BEEP, 300);
            } catch (RuntimeException ignored) { /* kein Tongenerator */ }
        }
        player.setVolume(s.fade ? Math.max(0f, Math.min(1f, left / (float) FADE_MS)) : 1f);
        if (left <= 0) {
            player.pause();
            player.setVolume(1f);
            sleepMode = "off"; sleepRemainingMs = -1; sleepTargetMs = -1;
            sleepEndedAt = SystemClock.elapsedRealtime();
            sleepChanged();
        }
    }

    // ---------- Position ----------

    private void collectTime() {
        if (lastPlayingAt != 0) {
            listeningMs += Math.max(0, SystemClock.elapsedRealtime() - lastPlayingAt);
            lastPlayingAt = 0;
        }
    }
    private static boolean validId(String id) { return id != null && id.matches("[A-Za-z0-9_-]{1,128}"); }
    private static boolean sameOrigin(String origin, String url) {
        try {
            URL base = new URL(origin), actual = new URL(url);
            return base.getProtocol().equals(actual.getProtocol()) && base.getHost().equalsIgnoreCase(actual.getHost()) && base.getPort() == actual.getPort();
        } catch (Exception e) { return false; }
    }
    private long[] offsetArray() {
        long[] times = new long[offsets.size()];
        for (int i = 0; i < times.length; i++) times[i] = offsets.get(i);
        return times;
    }
    long globalTimeMs() {
        return PlaybackPosition.globalMs(offsetArray(), player.getCurrentMediaItemIndex(), player.getCurrentPosition());
    }
    /** Benachrichtigung, Sperrbildschirm und Kopfhörer sehen nur das laufende Kapitel: Balken und Zeiten über
     *  wenige Minuten statt über das ganze Buch. Die App selbst liest Position und Länge direkt aus dem Dienst. */
    private final class ChapterPlayer extends ForwardingSimpleBasePlayer {
        ChapterPlayer(Player player) { super(player); }
        void refresh() { invalidateState(); }
        @NonNull @Override protected State getState() {
            State state = super.getState();
            int chapter = currentChapter();
            ImmutableList<MediaItemData> playlist = state.getPlaylist();
            int index = state.currentMediaItemIndex;
            if (chapter < 0 || index < 0 || index >= playlist.size()) return state;
            long start = chapterStarts[chapter];
            long length = Math.max(1, PlaybackPosition.chapterEndMs(chapterStarts, chapterEnds, chapter, bookLengthMs()) - start);
            MediaItemData item = playlist.get(index);
            Object uid = item.periods.isEmpty() ? item.uid : item.periods.get(0).uid;
            ArrayList<MediaItemData> items = new ArrayList<>(playlist);
            items.set(index, item.buildUpon().setDurationUs(length * 1000).setPositionInFirstPeriodUs(0)
                .setPeriods(ImmutableList.of(new PeriodData.Builder(uid).setDurationUs(length * 1000).build())).build());
            PositionSupplier position = () -> Math.max(0, Math.min(length, globalTimeMs() - start));
            return state.buildUpon().setPlaylist(items).setContentPositionMs(position).setContentBufferedPositionMs(position).build();
        }
        @NonNull @Override protected ListenableFuture<?> handleSeek(int mediaItemIndex, long positionMs, int seekCommand) {
            int chapter = currentChapter();
            if (chapter >= 0 && positionMs != C.TIME_UNSET && mediaItemIndex == player.getCurrentMediaItemIndex()
                && (seekCommand == Player.COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM || seekCommand == Player.COMMAND_SEEK_TO_MEDIA_ITEM)) {
                seekGlobal(chapterStarts[chapter] + Math.max(0, positionMs));
                return Futures.immediateVoidFuture();
            }
            return super.handleSeek(mediaItemIndex, positionMs, seekCommand);
        }
    }
    private int currentChapter() {
        return player.getMediaItemCount() == 0 || loading ? -1 : PlaybackPosition.chapterAt(chapterStarts, globalTimeMs());
    }
    private void seekGlobal(long target) {
        long[] os = offsetArray();
        if (os.length == 0) return;
        player.seekTo(PlaybackPosition.trackFor(os, target), PlaybackPosition.localMs(os, target));
    }
    int bookId() { return bookId; }
    /** Mitlesen: Position und Dateien (oder Stream-Adressen) des laufenden Buchs. Nur Hauptthread. */
    ReadAlong.Playback readAlongPlayback() {
        int n = player.getMediaItemCount();
        if (n == 0 || loading || bookId <= 0) return null;
        String[] uris = new String[n];
        long[] os = new long[n], durations = new long[n];
        long total = 0;
        for (int i = 0; i < n; i++) {
            MediaItem item = player.getMediaItemAt(i);
            Bundle extras = item.mediaMetadata.extras;
            uris[i] = item.localConfiguration == null ? "" : item.localConfiguration.uri.toString();
            os[i] = extras == null ? 0 : extras.getLong("bookOffsetMs", 0);
            durations[i] = extras == null ? 0 : extras.getLong("trackDurationMs", 0);
            if (extras != null) total = Math.max(total, extras.getLong("bookDurationMs", 0));
        }
        return new ReadAlong.Playback(bookId, player.isPlaying(), globalTimeMs(), total, uris, os, durations, localSession != null ? "" : auth);
    }
    void seekBook(long ms) { seekGlobal(ms); }
    /** Offene Frage nach einem Hörstand-Konflikt (für die Oberfläche), sonst null. */
    volatile JSONObject conflict;
    /** Antwort auf den Konflikt: "server" springt zum Stand von anderswo, "local" bleibt beim Stand auf dem Gerät. */
    void resolveConflict(String choice) {
        JSONObject c = conflict;
        if (c == null) return;
        conflict = null;
        if (c.optInt("bookId") != bookId) return;
        if ("server".equals(choice)) seekGlobal(c.optLong("serverMs", 0));
        player.play();
    }
    boolean offlinePlaying() { return localSession != null; }
    int pending() { return progress.pending() + OfflineStore.pendingCount(this); }
    /** Wiedergabe beenden und den Stand senden (Stopp, oder bevor das laufende Offline-Buch gelöscht wird). */
    void stopBook() {
        ++sequence;
        if (hasSession()) sync(true);
        lastPlayingAt = 0;
        listeningMs = 0;
        offsets.clear();
        bookId = 0;
        setSleep("off", 0);
        player.stop();
        player.clearMediaItems();
        stopSelf();
    }
    private boolean hasSession() { return sessionId != null || localSession != null; }

    private void sync(boolean close) { sync(close, false); }
    private void sync(boolean close, boolean finished) {
        if (localSession != null) { syncLocal(close, finished); return; }
        if (sessionId == null) return;
        collectTime();
        counted();
        OfflineStore.played(this, bookId, globalTimeMs());
        final String id = sessionId;
        final long position = globalTimeMs(), elapsed = listeningMs;
        listeningMs = 0;
        if (close) { sessionId = null; lastPlayingAt = 0; offsets.clear(); }
        else if (player.isPlaying()) lastPlayingAt = SystemClock.elapsedRealtime();
        network.execute(() -> progress.send(id, close, position, elapsed));
    }
    /** Offline-Buch: Stand im Gerät merken und, wenn Netz da ist, als lokale Hörsitzung zum Server schicken. */
    private void syncLocal(boolean close, boolean finished) {
        collectTime();
        counted();
        final long position = finished ? Math.max(globalTimeMs(), bookLengthMs()) : globalTimeMs();
        localListenedMs += listeningMs;
        listeningMs = 0;
        OfflineStore.played(this, bookId, finished ? 0 : position);
        OfflineStore.queueProgress(this, bookId, localSession, localStartMs, position, localListenedMs, localStartedAt, finished);
        if (close) { localSession = null; lastPlayingAt = 0; offsets.clear(); }
        else if (player.isPlaying()) lastPlayingAt = SystemClock.elapsedRealtime();
        // Beim Abspielen nur jedes dritte Mal senden (etwa alle 30 s), bei Pause und Ende sofort
        if (close || !player.isPlaying() || --flushCountdown <= 0) {
            flushCountdown = 3;
            final String base = server, cookie = auth;
            network.execute(() -> { try { if (OfflineStore.flush(this, base, cookie)) syncedAt = System.currentTimeMillis(); } catch (Exception ignored) { /* später */ } });
        }
    }
    /** Gehörte Zeit für die Offline-Regeln; startet den Abgleich, wenn ein Buch zum aktuellen wird oder die nächsten Bände dran sind. */
    private void counted() {
        if (OfflineStore.heard(this, bookId, listeningMs, globalTimeMs(), bookLengthMs())) OfflineStore.sync(this, server, auth, false);
    }
    private long bookLengthMs() {
        long[] os = offsetArray();
        if (os.length == 0 || player.getMediaItemCount() == 0) return 0;
        Bundle extras = player.getMediaItemAt(player.getMediaItemCount() - 1).mediaMetadata.extras;
        return extras == null ? 0 : Math.max(extras.getLong("bookDurationMs", 0), os[os.length - 1] + extras.getLong("trackDurationMs", 0));
    }

    private JSONObject request(String base, String cookie, String path, JSONObject body) throws Exception {
        HttpURLConnection c = (HttpURLConnection)new URL(base + path).openConnection();
        c.setInstanceFollowRedirects(false);
        c.setConnectTimeout(10000); c.setReadTimeout(30000);
        c.setRequestMethod("POST");
        c.setRequestProperty("Cookie", cookie);
        c.setRequestProperty("Content-Type", "application/json");
        OfflineStore.appHeaders(c);
        c.setDoOutput(true);
        try {
            try (OutputStream out = c.getOutputStream()) { out.write(body.toString().getBytes(StandardCharsets.UTF_8)); }
            if (c.getResponseCode() != 200) throw new IllegalStateException(L.t("Serverantwort ", "Server response ", "Réponse du serveur ") + c.getResponseCode());
            StringBuilder text = new StringBuilder();
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(c.getInputStream(), StandardCharsets.UTF_8))) {
                String line;
                while ((line = reader.readLine()) != null) { text.append(line); if (text.length() > 2_000_000) throw new IllegalStateException(L.t("Antwort zu gross", "Response too large", "Réponse trop volumineuse")); }
            }
            return new JSONObject(text.toString());
        } finally { c.disconnect(); }
    }

    // ---------- Buchende und nächstes Buch ----------

    private void bookEnded() {
        final int ended = bookId;
        collectTime();
        sync(true, true);
        sleepMode = "off"; sleepRemainingMs = -1; sleepTargetMs = -1;
        sleepChanged();
        PlayerPrefs.addFinished(this, ended);
        OfflineStore.markFinished(this, ended);
        final String base = server, cookie = auth;
        final int call = sequence;
        network.execute(() -> {
            int id;
            try {
                // Offline Gehörtes zuerst, damit der Server das Buch als fertig kennt
                OfflineStore.flush(this, base, cookie);
                JSONObject r = request(base, cookie, "/api/player/book/" + ended + "/finished", new JSONObject());
                JSONObject next = r.optJSONObject("next");
                id = next == null ? 0 : next.optInt("book_id", 0);
            } catch (Exception e) {
                // Ohne Netz: nächstes geladenes Buch aus dem letzten Plan; die Bewertung wartet trotzdem
                id = OfflineStore.nextOffline(this, ended);
            }
            final int nextId = id;
            handler.post(() -> {
                if (call == sequence && nextId > 0 && PlayerPrefs.settings(this).autoNext) { autoplay = true; startBook(base, cookie, nextId, PlayerPrefs.speed(this, nextId), null); }
                OfflineStore.sync(this, base, cookie, true);
            });
        });
    }

    @Override public int onStartCommand(@Nullable Intent intent, int flags, int startId) {
        int result = super.onStartCommand(intent, flags, startId);
        if (intent == null) return result;
        if (ACTION_STOP.equals(intent.getAction())) {
            stopBook();
            return START_NOT_STICKY;
        }
        if (!ACTION_PLAY_BOOK.equals(intent.getAction())) return result;
        final String origin = intent.getStringExtra(EXTRA_ORIGIN);
        final String cookie = intent.getStringExtra(EXTRA_COOKIE);
        final int book = intent.getIntExtra(EXTRA_BOOK, 0);
        if (book <= 0 || cookie == null || origin == null || !origin.equals(getSharedPreferences("abw", MODE_PRIVATE).getString("server", ""))) return result;
        float speed = intent.getFloatExtra(EXTRA_SPEED, PlayerPrefs.speed(this, book));
        boolean play = intent.getBooleanExtra(EXTRA_AUTOPLAY, true);
        // Dasselbe Buch noch einmal (zweiter Tipp beim Laden oder Puffern): nicht neu starten, nur den Wunsch übernehmen
        if (PlaybackPosition.sameStart(book, bookId, origin.equals(server), loading, player.getMediaItemCount() > 0, error.isEmpty(), player.getPlaybackState() == Player.STATE_ENDED)) {
            if (play) { autoplay = true; if (!loading) player.play(); }
            return result;
        }
        autoplay = play;
        startBook(origin, cookie, book, speed, null);
        return result;
    }

    /** target: Android Auto wartet auf die Tracks; dann setzt Media3 sie und spielt, statt dass der Dienst es tut. */
    private void startBook(String origin, String cookie, int book, float speed, @Nullable SettableFuture<MediaSession.MediaItemsWithStartPosition> target) {
        final int call = ++sequence;
        conflict = null;
        if (hasSession()) sync(true);
        lastPlayingAt = 0;
        listeningMs = 0;
        pausedAt = 0;
        server = origin;
        auth = cookie;
        bookId = book;
        loading = true;
        error = "";
        chapterStarts = new long[0];
        chapterEnds = new long[0];
        // Nach dem Buchende bleibt das fertige Buch stehen, bis das nächste geladen ist: ohne Einträge fällt die
        // Benachrichtigung weg, und aus dem Hintergrund darf der Dienst danach nicht mehr in den Vordergrund
        if (player.getPlaybackState() != Player.STATE_ENDED) {
            player.stop();
            player.clearMediaItems();
        }
        final float rate = speed >= 0.5f && speed <= 3f ? speed : 1f;
        JSONObject local = OfflineStore.ready(this, book);
        if (local != null) { startLocal(origin, cookie, book, rate, local, call, -1, target); return; }
        OfflineStore.sync(this, origin, cookie, false);
        network.execute(() -> {
            String createdSession = null;
            try {
                progress.retryPending();
                if (call != sequence) { if (target != null) target.setException(new IllegalStateException(L.t("Abgelöst", "Superseded", "Remplacé"))); return; }
                JSONObject body = new JSONObject(); body.put("book_id", book);
                JSONObject info = request(origin, cookie, "/api/player/start", body);
                String id = info.getString("id");
                if (!validId(id)) throw new IllegalStateException(L.t("Ungültige Sitzungskennung", "Invalid session ID", "Identifiant de session invalide"));
                createdSession = id;
                credentials.put(id, new String[]{origin, cookie});
                JSONArray tracks = info.getJSONArray("audioTracks");
                if (tracks.length() == 0) throw new IllegalStateException(L.t("Keine abspielbaren Audiodateien", "No playable audio files", "Aucun fichier audio lisible"));
                JSONArray chapters = info.optJSONArray("chapters");
                int nch = chapters == null ? 0 : chapters.length();
                long[] cs = new long[nch], ce = new long[nch];
                for (int i = 0; i < nch; i++) {
                    JSONObject ch = chapters.getJSONObject(i);
                    cs[i] = Math.round(ch.optDouble("start", 0) * 1000);
                    ce[i] = Math.round(ch.optDouble("end", 0) * 1000);
                }
                ArrayList<MediaItem> items = new ArrayList<>();
                ArrayList<Long> starts = new ArrayList<>();
                ArrayList<Long> durations = new ArrayList<>();
                String title = info.optString("displayTitle", L.t("Hörbuch", "Audiobook", "Livre audio"));
                String author = info.optString("displayAuthor", "");
                // Only a relative, canonical cover route may reach the controller; never pass credentials.
                String coverPath = info.optString("coverUrl", "");
                if (!coverPath.matches("/api/cover/[A-Za-z0-9_-]{1,128}")) coverPath = "";
                final String cover = CarShelf.coverItem(coverPath);
                android.net.Uri art = CoverProvider.uri(this, cover);
                for (int i = 0; i < tracks.length(); i++) {
                    JSONObject track = tracks.getJSONObject(i);
                    String path = track.getString("url");
                    if (!path.startsWith("/api/player/session/" + id + "/track/") || path.contains("?")) throw new IllegalStateException(L.t("Ungültiger Track-Pfad", "Invalid track path", "Chemin de piste invalide"));
                    String uri = origin + path;
                    if (!sameOrigin(origin, uri)) throw new IllegalStateException(L.t("Tondatei liegt auf einem fremden Server", "Audio file is on another server", "Le fichier audio se trouve sur un autre serveur"));
                    long previousStart = i == 0 ? 0 : starts.get(i - 1);
                    long previousDuration = i == 0 ? 0 : durations.get(i - 1);
                    starts.add(PlaybackPosition.startMs(track.has("startOffset"),
                        Math.round(track.optDouble("startOffset", 0) * 1000), previousStart, previousDuration));
                    durations.add(Math.max(0, Math.round(track.optDouble("duration", 0) * 1000)));
                    Bundle timeline = new Bundle();
                    timeline.putString("serverOrigin", origin);
                    timeline.putInt("bookId", book);
                    timeline.putLong("bookOffsetMs", starts.get(i));
                    timeline.putLong("bookDurationMs", Math.max(0, Math.round(info.optDouble("duration", 0) * 1000)));
                    timeline.putLong("trackDurationMs", durations.get(i));
                    if (!coverPath.isEmpty()) timeline.putString("coverUrl", coverPath);
                    items.add(new MediaItem.Builder().setUri(uri)
                        .setMediaMetadata(new MediaMetadata.Builder().setTitle(title).setArtist(author).setArtworkUri(art).setExtras(timeline).build()).build());
                }
                CountDownLatch delivered = new CountDownLatch(1);
                final boolean[] accepted = {false};
                handler.post(() -> {
                    try {
                        if (call != sequence) { if (target != null) target.setException(new IllegalStateException(L.t("Abgelöst", "Superseded", "Remplacé"))); return; }
                        sessionId = id;
                        accepted[0] = true;
                        coverItem = cover;
                        chapterStarts = cs;
                        chapterEnds = ce;
                        offsets.clear(); offsets.addAll(starts);
                        dataSource.setDefaultRequestProperties(Collections.singletonMap("Cookie", cookie));
                        if (target == null) player.setMediaItems(items);
                        player.setPlaybackSpeed(rate);
                        long initial = Math.max(0, Math.round(info.optDouble("currentTime", 0) * 1000));
                        long[] os = new long[starts.size()];
                        for (int i = 0; i < os.length; i++) os[i] = starts.get(i);
                        if (target != null) {
                            target.set(new MediaSession.MediaItemsWithStartPosition(items, PlaybackPosition.trackFor(os, initial), PlaybackPosition.localMs(os, initial)));
                        } else {
                            player.prepare();
                            player.seekTo(PlaybackPosition.trackFor(os, initial), PlaybackPosition.localMs(os, initial));
                            if (autoplay) player.play();
                        }
                        prefetchCover(cover);
                    } finally { delivered.countDown(); }
                });
                delivered.await();
                if (!accepted[0]) progress.send(id, true, 0, 0);
            } catch (Exception e) {
                if (createdSession != null) progress.send(createdSession, true, 0, 0);
                if (target != null) target.setException(e);
                handler.post(() -> {
                    if (call != sequence) return;
                    loading = false;
                    error = e instanceof java.io.IOException ? L.t("Kein Netz: ohne Verbindung spielen nur offline geladene Bücher.", "No network: without a connection only downloaded books play.", "Pas de réseau : sans connexion, seuls les livres téléchargés peuvent être lus.")
                        : "Player: " + e.getMessage();
                    Toast.makeText(this, error, Toast.LENGTH_LONG).show();
                });
            }
        });
    }

    /** Geladenes Buch aus den Dateien spielen. Position: bei Netz der Stand vom Server (kann von einem anderen Gerät
     *  sein), ausser es wartet noch offline Gehörtes dieses Buchs; ohne Netz der Stand im Gerät. */
    private void startLocal(String origin, String cookie, int book, float rate, JSONObject local, int call, long at,
                            @Nullable SettableFuture<MediaSession.MediaItemsWithStartPosition> target) {
        network.execute(() -> {
            long initial = at >= 0 ? at : Math.max(0, local.optLong("positionMs", 0));
            JSONObject clash = null;
            if (at < 0) {
                long[] span = OfflineStore.pendingSpan(this, book);
                try {
                    JSONObject info = OfflineStore.request(origin, cookie, "GET", "/api/player/book/" + book, null, 3000);
                    long serverMs = Math.max(0, Math.round(info.optDouble("current_time", 0) * 1000));
                    long serverAt = Math.round(info.optDouble("updated", 0));
                    if (span[0] == 0) initial = serverMs;
                    // Beide Stände haben sich getrennt weiterentwickelt: die Oberfläche fragt, wo es weitergeht
                    else if (target == null && PlaybackPosition.conflict(initial, serverMs, serverAt, span[0])) {
                        clash = new JSONObject().put("bookId", book).put("localMs", initial).put("localAt", span[1])
                            .put("serverMs", serverMs).put("serverAt", serverAt);
                    }
                } catch (Exception ignored) { /* offline: Stand im Gerät */ }
            }
            final long start = initial;
            final JSONObject question = clash;
            handler.post(() -> {
                if (call != sequence) { if (target != null) target.setException(new IllegalStateException(L.t("Abgelöst", "Superseded", "Remplacé"))); return; }
                try {
                    JSONArray tracks = local.getJSONArray("tracks");
                    JSONArray chapters = local.optJSONArray("chapters");
                    int nch = chapters == null ? 0 : chapters.length();
                    long[] cs = new long[nch], ce = new long[nch];
                    for (int i = 0; i < nch; i++) {
                        cs[i] = Math.round(chapters.getJSONObject(i).optDouble("start", 0) * 1000);
                        ce[i] = Math.round(chapters.getJSONObject(i).optDouble("end", 0) * 1000);
                    }
                    String cover = local.optString("cover", "");
                    if (!cover.matches("/api/cover/[A-Za-z0-9_-]{1,128}")) cover = "";
                    String item = CarShelf.coverItem(cover);
                    android.net.Uri art = CoverProvider.uri(this, item);
                    ArrayList<MediaItem> items = new ArrayList<>();
                    ArrayList<Long> starts = new ArrayList<>();
                    for (int i = 0; i < tracks.length(); i++) {
                        JSONObject t = tracks.getJSONObject(i);
                        long previousStart = i == 0 ? 0 : starts.get(i - 1);
                        long previousDuration = i == 0 ? 0 : Math.round(tracks.getJSONObject(i - 1).optDouble("duration", 0) * 1000);
                        starts.add(PlaybackPosition.startMs(t.has("startOffset"), Math.round(t.optDouble("startOffset", 0) * 1000), previousStart, previousDuration));
                        Bundle timeline = new Bundle();
                        timeline.putString("serverOrigin", origin);
                        timeline.putInt("bookId", book);
                        timeline.putBoolean("offline", true);
                        timeline.putLong("bookOffsetMs", starts.get(i));
                        timeline.putLong("bookDurationMs", Math.round(local.optDouble("duration", 0) * 1000));
                        timeline.putLong("trackDurationMs", Math.round(t.optDouble("duration", 0) * 1000));
                        if (!cover.isEmpty()) timeline.putString("coverUrl", cover);
                        items.add(new MediaItem.Builder().setUri(android.net.Uri.fromFile(new File(t.getString("file"))))
                            .setMediaMetadata(new MediaMetadata.Builder().setTitle(local.optString("title", L.t("Hörbuch", "Audiobook", "Livre audio")))
                                .setArtist(local.optString("author", "")).setArtworkUri(art).setExtras(timeline).build()).build());
                    }
                    chapterStarts = cs;
                    chapterEnds = ce;
                    offsets.clear(); offsets.addAll(starts);
                    localSession = OfflineStore.newSession();
                    localStartedAt = System.currentTimeMillis();
                    localListenedMs = 0;
                    flushCountdown = 3;
                    long[] os = offsetArray();
                    long total = bookLengthFrom(local, os, tracks);
                    long from = total > 0 && start >= total - 30_000 ? 0 : start;
                    localStartMs = from;
                    coverItem = item;
                    player.setPlaybackSpeed(rate);
                    conflict = question;
                    if (target != null) target.set(new MediaSession.MediaItemsWithStartPosition(items, PlaybackPosition.trackFor(os, from), PlaybackPosition.localMs(os, from)));
                    else {
                        player.setMediaItems(items);
                        player.prepare();
                        player.seekTo(PlaybackPosition.trackFor(os, from), PlaybackPosition.localMs(os, from));
                        // Bei einem Konflikt wartet die Wiedergabe auf die Antwort
                        if (autoplay && question == null) player.play();
                    }
                    prefetchCover(item);
                    syncedAt = 0;
                    OfflineStore.sync(this, origin, cookie, false);
                } catch (Exception e) {
                    if (target != null) target.setException(e);
                    loading = false;
                    error = L.t("Offline-Buch: ", "Offline book: ", "Livre hors ligne : ") + e.getMessage();
                    Toast.makeText(this, error, Toast.LENGTH_LONG).show();
                }
            });
        });
    }
    /** Geladene Bücher immer aus den Dateien: läuft ein Buch als Stream und ist der Download inzwischen fertig,
     *  an derselben Stelle auf die Dateien wechseln (alle 10 s geprüft). */
    private void preferFiles() {
        if (localSession != null || sessionId == null || bookId <= 0 || loading) return;
        final int book = bookId, call = sequence;
        network.execute(() -> {
            if (OfflineStore.ready(this, book) == null) return;
            handler.post(() -> { if (call == sequence && book == bookId && !loading) resumeFromFiles(player.getPlayWhenReady()); });
        });
    }
    /** Der Stream bricht ab (kein Netz), das Buch liegt aber vollständig auf dem Gerät: an derselben Stelle
     *  aus den Dateien weiter. Die Stream-Sitzung wird geschlossen; ihr Stand geht nach, sobald Netz da ist. */
    private boolean resumeFromFiles(boolean play) {
        if (localSession != null || sessionId == null || bookId <= 0) return false;
        JSONObject local = OfflineStore.ready(this, bookId);
        if (local == null) return false;
        final long at = globalTimeMs();
        final int book = bookId;
        final String origin = server, cookie = auth;
        final float rate = player.getPlaybackParameters().speed;
        sync(true);
        autoplay = play;
        error = "";
        loading = true;
        startLocal(origin, cookie, book, rate, local, ++sequence, at, null);
        return true;
    }
    private static long bookLengthFrom(JSONObject local, long[] os, JSONArray tracks) {
        long last = os.length == 0 ? 0 : os[os.length - 1] + Math.round(tracks.optJSONObject(tracks.length() - 1).optDouble("duration", 0) * 1000);
        return Math.max(last, Math.round(local.optDouble("duration", 0) * 1000));
    }

    /** Cover in den Cache holen (Widget liest nur von dort) und Android Auto die Adresse freigeben. */
    private void prefetchCover(String item) {
        if (item == null || item.isEmpty()) return;
        android.net.Uri art = CoverProvider.uri(this, item);
        synchronized (cars) { for (String pkg : cars) grantUriPermission(pkg, art, Intent.FLAG_GRANT_READ_URI_PERMISSION); }
        network.execute(() -> { if (CoverProvider.fetch(this, item) != null) handler.post(this::updateWidget); });
    }

    @Override public void onDestroy() {
        ++sequence;
        instance = null;
        PlayerWidget.live(this, false);
        handler.removeCallbacks(ticker);
        sensors.unregisterListener(shake);
        if (tone != null) tone.release();
        if (hasSession()) sync(true);
        network.shutdown();
        if (session != null) { player.release(); session.release(); session = null; }
        super.onDestroy();
    }
}
