package app.audiobookwizarrd;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.os.Build;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.SslErrorHandler;
import android.net.http.SslError;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.ProgressBar;
import android.widget.Toast;

import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import androidx.core.content.ContextCompat;
import androidx.media3.common.MediaItem;
import androidx.media3.session.MediaController;
import androidx.media3.session.SessionToken;

import com.google.common.util.concurrent.ListenableFuture;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Collections;

public class MainActivity extends Activity {
    private static final int FILE_PICKER_REQUEST = 12;
    private static final int NOTIFY_REQUEST = 13;
    private Updater.Release pendingUpdate;
    private WebView web;
    private ProgressBar progress;
    private ValueCallback<Uri[]> uploadCallback;
    private volatile String origin;
    private boolean playerListenerRegistered;
    private String startingOrigin;
    private MediaController controller;
    private JSONObject offlineState;
    private long offlineAt;
    private ListenableFuture<MediaController> controllerFuture;
    private android.widget.FrameLayout content;
    private View setup;
    /** Eigene Ansicht ohne Server (showOffline). */
    private View offline;
    private android.net.ConnectivityManager.NetworkCallback networkWatch;
    private long networkWatchSince;
    /** Seite aus einer Benachrichtigung, die nach dem Laden des Servers geöffnet wird. */
    private String openPath;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        L.load(this);
        getWindow().setStatusBarColor(Color.rgb(10, 12, 17));
        getWindow().setNavigationBarColor(Color.rgb(10, 12, 17));
        web = new WebView(this);
        progress = new ProgressBar(this);
        progress.setIndeterminate(true);
        // Keine eigene Leiste: Serveradresse, Update und Neu laden stehen in der Weboberfläche unter Einstellungen.
        content = new android.widget.FrameLayout(this);
        content.addView(web, new android.widget.FrameLayout.LayoutParams(-1, -1));
        android.widget.FrameLayout.LayoutParams lp = new android.widget.FrameLayout.LayoutParams(90, 90, android.view.Gravity.CENTER);
        content.addView(progress, lp);
        setContentView(content);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setSupportMultipleWindows(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(true);
        CookieManager.getInstance().setAcceptCookie(true);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (isSameOrigin(uri)) return false;
                if (request.isForMainFrame() && ("https".equals(uri.getScheme()) || "http".equals(uri.getScheme()))) {
                    try { startActivity(new Intent(Intent.ACTION_VIEW, uri)); }
                    catch (Exception e) { Toast.makeText(MainActivity.this, L.t("Kein Browser verfügbar", "No browser available", "Aucun navigateur disponible"), Toast.LENGTH_SHORT).show(); }
                }
                return true;
            }
            @Override public android.webkit.WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                return ShellCache.intercept(getApplicationContext(), origin, request);
            }
            @Override public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                progress.setVisibility(View.VISIBLE);
                ReadAlong.close();
            }
            @Override public void onPageFinished(WebView view, String url) {
                progress.setVisibility(View.GONE);
            }
            @Override public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
                handler.cancel();
                new AlertDialog.Builder(MainActivity.this).setTitle(L.t("Unsichere Verbindung", "Insecure connection", "Connexion non sécurisée"))
                    .setMessage(L.t("Das Zertifikat ist ungültig. Die Seite wird nicht geöffnet.", "The certificate is invalid. The page will not be opened.", "Le certificat est invalide. La page ne sera pas ouverte."))
                    .setPositiveButton("OK", null).show();
            }
            @Override public void onReceivedError(WebView view, WebResourceRequest request, android.webkit.WebResourceError error) {
                // Eigene Ansicht statt Dialog: geladene Bücher spielen auch, wenn weder Server noch Service-Worker-Vorrat da sind
                if (request.isForMainFrame()) showOffline(error.getDescription() + " (" + error.getErrorCode() + ")");
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onCreateWindow(WebView view, boolean isDialog, boolean isUserGesture, android.os.Message resultMsg) {
                if (!isUserGesture) return false;
                WebView popup = new WebView(MainActivity.this);
                popup.setWebViewClient(new WebViewClient() {
                    @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest request) {
                        Uri link = request.getUrl();
                        if ("https".equals(link.getScheme()) || "http".equals(link.getScheme())) {
                            try { startActivity(new Intent(Intent.ACTION_VIEW, link)); }
                            catch (Exception e) { Toast.makeText(MainActivity.this, L.t("Kein Browser verfügbar", "No browser available", "Aucun navigateur disponible"), Toast.LENGTH_SHORT).show(); }
                        }
                        v.post(v::destroy);
                        return true;
                    }
                });
                ((WebView.WebViewTransport) resultMsg.obj).setWebView(popup);
                resultMsg.sendToTarget();
                return true;
            }
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (uploadCallback != null) uploadCallback.onReceiveValue(null);
                uploadCallback = callback;
                try { startActivityForResult(params.createIntent(), FILE_PICKER_REQUEST); return true; }
                catch (Exception e) { uploadCallback = null; return false; }
            }
        });
        web.setDownloadListener((url, agent, disposition, type, size) -> {
            Uri uri = Uri.parse(url);
            if (!isSameOrigin(uri) || !"https".equals(uri.getScheme()) && !"http".equals(uri.getScheme())) return;
            try {
                DownloadManager.Request req = new DownloadManager.Request(uri);
                req.addRequestHeader("Cookie", CookieManager.getInstance().getCookie(url) == null ? "" : CookieManager.getInstance().getCookie(url));
                req.setMimeType(type);
                req.setTitle(android.webkit.URLUtil.guessFileName(url, disposition, type));
                req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                // Ab Android 10 in den öffentlichen Ordner «Downloads», damit die Datei auch nach dem Entfernen der App bleibt
                String name = android.webkit.URLUtil.guessFileName(url, disposition, type);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
                else req.setDestinationInExternalFilesDir(this, Environment.DIRECTORY_DOWNLOADS, name);
                ((DownloadManager)getSystemService(Context.DOWNLOAD_SERVICE)).enqueue(req);
                Toast.makeText(this, L.t("Download gestartet", "Download started", "Téléchargement démarré"), Toast.LENGTH_SHORT).show();
            } catch (Exception e) { Toast.makeText(this, L.t("Download fehlgeschlagen", "Download failed", "Échec du téléchargement"), Toast.LENGTH_LONG).show(); }
        });
        openPath = notificationPath(getIntent());
        String saved = savedServer();
        if (saved == null) promptForServer(); else loadServer(saved);
        askLogin(getIntent());
        resumeFromWidget(getIntent());
    }

    /** Play im Widget, während der Wiedergabedienst nicht läuft: das zuletzt gehörte Buch wie aus der Oberfläche starten. */
    private void resumeFromWidget(Intent intent) {
        if (intent == null || !PlayerWidget.ACTION_RESUME.equals(intent.getAction())) return;
        int bookId = intent.getIntExtra(PlayerWidget.EXTRA_BOOK, 0);
        intent.setAction(null);  // nicht noch einmal nach dem Drehen
        String server = savedServer();
        if (bookId <= 0 || server == null) return;
        String cookie = CookieManager.getInstance().getCookie(server + "/api/player/start");
        startingOrigin = server;
        startService(new Intent(this, PlaybackService.class)
            .setAction(PlaybackService.ACTION_PLAY_BOOK)
            .putExtra(PlaybackService.EXTRA_ORIGIN, server)
            .putExtra(PlaybackService.EXTRA_COOKIE, cookie == null ? "" : cookie)
            .putExtra(PlaybackService.EXTRA_BOOK, bookId));
        connectController();
    }

    /** Link «In der App anmelden»: erst nachfragen (ein fremder Link könnte auf einen anderen Server zeigen), dann den
     *  Einmal-Code beim Server gegen eine Sitzung tauschen. Ohne Code wird nur die Adresse übernommen. */
    private void askLogin(Intent intent) {
        if (intent == null || !Intent.ACTION_VIEW.equals(intent.getAction()) || intent.getData() == null) return;
        AppLogin login = AppLogin.parse(intent.getDataString());
        intent.setData(null);  // nicht noch einmal nach dem Drehen oder Zurückkehren
        if (login == null || normalize(login.server) == null) { toast(L.t("Dieser Anmelde-Link ist ungültig", "This sign-in link is invalid", "Ce lien de connexion est invalide")); return; }
        String host = Uri.parse(login.server).getHost();
        StringBuilder msg = new StringBuilder("Server: ").append(login.server);
        if (login.code != null) msg.append(L.t("\nKonto: ", "\nAccount: ", "\nCompte : ")).append(login.user == null ? L.t("aus dem Link", "from the link", "depuis le lien") : login.user);
        if (origin != null && !origin.equals(login.server)) msg.append(L.t("\n\nDie App wechselt dabei von ", "\n\nThe app switches from ", "\n\nL’application passe de ")).append(Uri.parse(origin).getHost()).append(".");
        msg.append(L.t("\n\nBestätige nur, wenn du den Knopf gerade selbst auf deiner ABW-Seite gedrückt hast.", "\n\nOnly confirm if you just pressed the button on your ABW page yourself.", "\n\nNe confirmez que si vous venez d’appuyer vous-même sur le bouton de votre page ABW."));
        new AlertDialog.Builder(this)
            .setTitle(login.code != null ? L.t("Bei " + host + " anmelden?", "Sign in to " + host + "?", "Se connecter à " + host + " ?") : L.t("Server " + host + " verwenden?", "Use server " + host + "?", "Utiliser le serveur " + host + " ?"))
            .setMessage(msg.toString())
            .setPositiveButton(login.code != null ? L.t("Anmelden", "Sign in", "Se connecter") : L.t("Verwenden", "Use", "Utiliser"), (d, w) -> {
                closeSetup();
                if (login.code != null) openPath = "/api/auth/app-login?code=" + login.code;
                loadServer(login.server);
            })
            .setNegativeButton(L.t("Abbrechen", "Cancel", "Annuler"), (d, w) -> { if (origin == null) promptForServer(); })
            .setCancelable(false)
            .show();
    }

    private static String notificationPath(Intent intent) {
        if (intent == null || !Notifier.ACTION_OPEN.equals(intent.getAction())) return null;
        String path = intent.getStringExtra(Notifier.EXTRA_PATH);
        return Notifier.safePath(path) ? path : null;
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        String path = notificationPath(intent);
        if (path != null && origin != null && setup == null) web.loadUrl(origin + path);
        askLogin(intent);
        resumeFromWidget(intent);
    }

    /** Benachrichtigungen ein: ab Android 13 zuerst die Erlaubnis holen. */
    private void enableNotifications() {
        if (android.os.Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] { android.Manifest.permission.POST_NOTIFICATIONS }, NOTIFY_REQUEST);
            return;
        }
        String cookie = CookieManager.getInstance().getCookie(origin + "/api/push/app");
        Notifier.enable(this, origin, cookie == null ? "" : cookie);
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request != NOTIFY_REQUEST || origin == null) return;
        if (results.length > 0 && results[0] == android.content.pm.PackageManager.PERMISSION_GRANTED) enableNotifications();
        else {
            Notifier.markAsked(this);
            Notifier.error = L.t("Android blockiert die Benachrichtigungen der App. Erlaube sie in den Android-Einstellungen unter Apps → AudioBook Wizarrd → Benachrichtigungen.", "Android is blocking the app’s notifications. Allow them in Android settings under Apps → AudioBook Wizarrd → Notifications.", "Android bloque les notifications de l’application. Autorisez-les dans les réglages Android sous Applications → AudioBook Wizarrd → Notifications.");
        }
    }

    private int dp(int value) {
        return (int) (value * getResources().getDisplayMetrics().density + 0.5f);
    }

    /** Gespeicherte Serveradresse. Version 2.0 las sie aus einer Datei, die nach dem Paketnamen der Klasse heisst;
     *  seit der Umbenennung des Pakets liegt die alte Adresse unter «MainActivity». Darum alle Orte prüfen. */
    private String savedServer() {
        for (android.content.SharedPreferences p : new android.content.SharedPreferences[] {
                getSharedPreferences("abw", MODE_PRIVATE), getPreferences(MODE_PRIVATE), getSharedPreferences("MainActivity", MODE_PRIVATE) }) {
            String v = p.getString("server", null);
            if (v != null && normalize(v) != null) return v;
        }
        return null;
    }

    private void removePlayerListener() {
        if (playerListenerRegistered) {
            WebViewCompat.removeWebMessageListener(web, "ABWAndroid");
            playerListenerRegistered = false;
        }
    }

    private void registerPlayerListener(String allowedOrigin) {
        // Inject only into this origin; the callback also rejects messages from iframes.
        WebViewCompat.addWebMessageListener(web, "ABWAndroid", Collections.singleton(allowedOrigin),
            (view, message, sourceOrigin, isMainFrame, replyProxy) -> {
                if (!isMainFrame || !allowedOrigin.equals(origin) || !isSameOrigin(sourceOrigin)) return;
                String data = message.getData();
                if (data == null || data.length() > 4096) return;
                runOnUiThread(() -> {
                    if (!allowedOrigin.equals(origin) || web.getUrl() == null || !isSameOrigin(Uri.parse(web.getUrl()))) return;
                    if (data.matches("[1-9][0-9]*")) {
                        try {
                            int bookId = Integer.parseInt(data);
                            String cookie = CookieManager.getInstance().getCookie(origin + "/api/player/start");
                            startingOrigin = origin;
                            startService(new Intent(this, PlaybackService.class)
                                .setAction(PlaybackService.ACTION_PLAY_BOOK)
                                .putExtra(PlaybackService.EXTRA_ORIGIN, origin)
                                .putExtra(PlaybackService.EXTRA_COOKIE, cookie == null ? "" : cookie)
                                .putExtra(PlaybackService.EXTRA_BOOK, bookId));
                            connectController();
                        } catch (NumberFormatException ignored) { /* Not a valid book ID. */ }
                        return;
                    }
                    try {
                        JSONObject command = new JSONObject(data);
                        String action = command.getString("action");
                        if ("play".equals(action)) {
                            int bookId = command.optInt("bookId", 0);
                            double speed = command.optDouble("speed", 1);
                            boolean autoplay = command.optBoolean("autoplay", true);
                            if (bookId <= 0) return;
                            String cookie = CookieManager.getInstance().getCookie(origin + "/api/player/start");
                            startingOrigin = origin;
                            startService(new Intent(this, PlaybackService.class)
                                .setAction(PlaybackService.ACTION_PLAY_BOOK)
                                .putExtra(PlaybackService.EXTRA_ORIGIN, origin)
                                .putExtra(PlaybackService.EXTRA_COOKIE, cookie == null ? "" : cookie)
                                .putExtra(PlaybackService.EXTRA_BOOK, bookId)
                                .putExtra(PlaybackService.EXTRA_SPEED, (float) (speed >= 0.5 && speed <= 3 ? speed : 1))
                                .putExtra(PlaybackService.EXTRA_AUTOPLAY, autoplay));
                            connectController();
                        } else if ("lang".equals(action)) {
                            // Sprache und Datumsformat der Oberfläche; ändert sich etwas, meldet sich die App für Push neu an, damit die Meldungen passen
                            boolean changed = L.set(this, command.optString("lang", ""));
                            changed |= L.setDateOrder(this, command.optString("date", ""));
                            if (changed && Notifier.enabled(this)) enableNotifications();
                        } else if ("server".equals(action)) {
                            promptForServer();
                        } else if ("update".equals(action)) {
                            checkUpdate(true);
                        } else if ("updateNow".equals(action)) {
                            checkUpdate(true, true);
                        } else if ("reload".equals(action)) {
                            web.reload();
                        } else if ("settings".equals(action)) {
                            PlayerPrefs.saveSettings(this, command);
                            if (PlaybackService.instance != null) PlaybackService.instance.settingsChanged();
                        } else if ("offlineSetup".equals(action)) {
                            OfflineStore.saveSetup(this, command.optString("network", ""), command.optInt("limitGb", 0));
                            syncOffline(false);
                        } else if ("offlinePin".equals(action)) {
                            int bookId = command.optInt("bookId", 0);
                            if (bookId <= 0) return;
                            OfflineStore.setPinned(this, bookId, command.optBoolean("pinned", true));
                            syncOffline(false);
                        } else if ("offlineDownload".equals(action)) {
                            int bookId = command.optInt("bookId", 0);
                            if (bookId <= 0) return;
                            OfflineStore.request(this, bookId);
                            syncOffline(false);
                        } else if ("offlineDelete".equals(action)) {
                            int bookId = command.optInt("bookId", 0);
                            PlaybackService service = PlaybackService.instance;
                            if (bookId <= 0) return;
                            // Das laufende Offline-Buch: erst anhalten und den Stand senden, dann die Dateien löschen
                            if (service != null && service.bookId() == bookId && service.offlinePlaying()) service.stopBook();
                            OfflineStore.delete(this, bookId);
                            OfflineStore.dismiss(this, bookId);
                        } else if ("notify".equals(action)) {
                            if (command.optBoolean("on", false)) enableNotifications();
                            else {
                                String cookie = CookieManager.getInstance().getCookie(origin + "/api/push/app");
                                Notifier.disable(this, origin, cookie == null ? "" : cookie);
                            }
                        } else if ("notifyPoll".equals(action)) {
                            new Thread(() -> Notifier.poll(this)).start();
                        } else if ("offlineSync".equals(action)) {
                            syncOffline(false);
                        } else if ("ack".equals(action)) {
                            org.json.JSONArray ids = command.optJSONArray("ids");
                            if (ids != null) PlayerPrefs.ackFinished(this, ids);
                        } else if ("sleep".equals(action) || "extend".equals(action)) {
                            PlaybackService service = PlaybackService.instance;
                            if (service == null) return;
                            int minutes = Math.max(1, Math.min(240, command.optInt("minutes", 30)));
                            if ("extend".equals(action)) service.extendSleep(minutes);
                            else service.setSleep(command.optString("mode", "off"), minutes);
                        } else if ("readAlong".equals(action)) {
                            int bookId = command.optInt("bookId", 0);
                            if (command.optBoolean("on", false) && bookId > 0) {
                                String cookie = CookieManager.getInstance().getCookie(origin + "/api/player/book/" + bookId + "/ebook-text");
                                ReadAlong.open(this, origin, cookie == null ? "" : cookie, bookId);
                            } else ReadAlong.close();
                        } else if ("readAlongText".equals(action)) {
                            replyProxy.postMessage(ReadAlong.section(command.optInt("section", -1)).toString());
                        } else if ("readAlongTime".equals(action)) {
                            int section = command.optInt("section", -1), offset = command.optInt("offset", -1);
                            JSONObject reply = new JSONObject().put("type", "readAlongTime").put("section", section).put("offset", offset)
                                .put("ms", ReadAlong.timeAt(section, offset));
                            replyProxy.postMessage(reply.toString());
                        } else if ("conflict".equals(action)) {
                            PlaybackService service = PlaybackService.instance;
                            if (service != null) service.resolveConflict(command.optString("choice", ""));
                        } else if ("progressBackup".equals(action)) {
                            String cookie = CookieManager.getInstance().getCookie(origin + "/api/me/progress/export");
                            backupProgress(origin, cookie == null ? "" : cookie);
                        } else if ("readAlongSeek".equals(action)) {
                            PlaybackService service = PlaybackService.instance;
                            long at = ReadAlong.timeAt(command.optInt("section", -1), command.optInt("offset", -1));
                            if (service != null && at >= 0) service.seekBook(at);
                        } else if ("readAlongModel".equals(action)) {
                            String model = command.optString("model", "");
                            String op = command.optString("op", "");
                            if ("use".equals(op)) ReadAlong.useModel(this, model);
                            else if ("download".equals(op)) ReadAlong.downloadModel(this, model, () -> {});
                            else if ("delete".equals(op)) ReadAlong.deleteModel(this, model);
                        } else if ("state".equals(action)) {
                            connectController();
                            replyProxy.postMessage(playerState().toString());
                        } else if ("stop".equals(action)) {
                            if (activePlayer() != null || allowedOrigin.equals(startingOrigin)) {
                                startingOrigin = null;
                                startService(new Intent(this, PlaybackService.class).setAction(PlaybackService.ACTION_STOP));
                            }
                        } else {
                            MediaController player = activePlayer();
                            if (player == null) return;
                            switch (action) {
                                case "toggle":
                                    if (player.getPlayWhenReady()) player.pause(); else player.play();
                                    break;
                                case "seek": {
                                    Object value = command.get("positionMs");
                                    if (!(value instanceof Number)) return;
                                    double position = ((Number) value).doubleValue();
                                    if (!Double.isFinite(position) || position < 0 || position > 365d * 24 * 3600 * 1000 || position != Math.floor(position)) return;
                                    long[] offsets = trackOffsets(player);
                                    if (offsets.length == 0) return;
                                    seekBook(player, offsets, Math.min((long) position, bookDuration(player, offsets)));
                                    break;
                                }
                                case "skip": {
                                    Object value = command.get("seconds");
                                    if (!(value instanceof Number)) return;
                                    double seconds = ((Number) value).doubleValue();
                                    if (!Double.isFinite(seconds) || Math.abs(seconds) > 300) return;
                                    long[] offsets = trackOffsets(player);
                                    if (offsets.length == 0) return;
                                    long duration = bookDuration(player, offsets);
                                    seekBook(player, offsets, Math.max(0, Math.min(duration, bookPosition(player, offsets) + (long) seconds * 1000)));
                                    break;
                                }
                                case "speed": {
                                    Object value = command.get("rate");
                                    if (!(value instanceof Number)) return;
                                    double rate = ((Number) value).doubleValue();
                                    if (!Double.isFinite(rate) || rate < 0.5 || rate > 3) return;
                                    player.setPlaybackSpeed((float) rate);
                                    PlayerPrefs.saveSpeed(this, command.optInt("bookId", 0), (float) rate);
                                    break;
                                }
                                default: break;
                            }
                        }
                    } catch (Exception ignored) { /* Ignore malformed or unsupported commands. */ }
                });
            });
        playerListenerRegistered = true;
    }
    private void connectController() {
        if (controller != null || controllerFuture != null || isFinishing() || isDestroyed()) return;
        SessionToken token = new SessionToken(this, new ComponentName(this, PlaybackService.class));
        ListenableFuture<MediaController> future = new MediaController.Builder(this, token).buildAsync();
        controllerFuture = future;
        future.addListener(() -> {
            if (controllerFuture != future) return;
            try { controller = future.get(); }
            catch (Exception ignored) { controllerFuture = null; }
        }, ContextCompat.getMainExecutor(this));
    }
    private MediaController activePlayer() {
        if (controller == null || controller.getMediaItemCount() == 0) return null;
        MediaItem item = controller.getCurrentMediaItem();
        Bundle extras = item == null ? null : item.mediaMetadata.extras;
        if (extras == null || !origin.equals(extras.getString("serverOrigin", ""))) return null;
        // Some Media3 controllers omit local playback URIs; when present verify them too (offline: only our own folder).
        if (item.localConfiguration != null && !isSameOrigin(item.localConfiguration.uri) && !isOwnFile(item.localConfiguration.uri)) return null;
        return controller;
    }
    private static long[] trackOffsets(MediaController player) {
        long[] offsets = new long[player.getMediaItemCount()];
        for (int i = 0; i < offsets.length; i++) {
            Bundle extras = player.getMediaItemAt(i).mediaMetadata.extras;
            offsets[i] = extras == null ? 0 : Math.max(0, extras.getLong("bookOffsetMs", 0));
        }
        return offsets;
    }
    /** Position im ganzen Buch: der Controller zeigt nur das laufende Kapitel (wie die Benachrichtigung), der Dienst das Buch. */
    private static long bookPosition(MediaController player, long[] offsets) {
        PlaybackService service = PlaybackService.instance;
        return service != null ? service.globalTimeMs() : PlaybackPosition.globalMs(offsets, player.getCurrentMediaItemIndex(), player.getCurrentPosition());
    }
    private static void seekBook(MediaController player, long[] offsets, long target) {
        PlaybackService service = PlaybackService.instance;
        if (service != null) service.seekBook(target);
        else player.seekTo(PlaybackPosition.trackFor(offsets, target), PlaybackPosition.localMs(offsets, target));
    }
    private static long bookDuration(MediaController player, long[] offsets) {
        long[] durations = new long[offsets.length];
        long declared = 0;
        for (int i = 0; i < offsets.length; i++) {
            Bundle extras = player.getMediaItemAt(i).mediaMetadata.extras;
            if (extras != null) {
                durations[i] = Math.max(0, extras.getLong("trackDurationMs", 0));
                declared = Math.max(declared, extras.getLong("bookDurationMs", 0));
            }
        }
        return PlaybackPosition.totalMs(offsets, durations, declared);
    }
    private JSONObject playerState() {
        JSONObject state = new JSONObject();
        MediaController player = activePlayer();
        MediaItem item = player == null ? null : player.getCurrentMediaItem();
        Bundle extras = item == null ? null : item.mediaMetadata.extras;
        String cover = extras == null ? "" : extras.getString("coverUrl", "");
        if (!cover.matches("/api/cover/[A-Za-z0-9_-]{1,128}")) cover = "";
        long[] offsets = player == null ? new long[0] : trackOffsets(player);
        long duration = player == null ? 0 : bookDuration(player, offsets);
        long position = player == null ? 0 : bookPosition(player, offsets);
        try {
            state.put("type", "playerState");
            state.put("active", player != null);
            state.put("playing", player != null && player.isPlaying());
            // Gewollter Zustand: beim Puffern schon «spielt», damit ein zweiter Tipp pausiert statt neu zu starten
            state.put("wanted", player != null && player.getPlayWhenReady());
            state.put("title", item == null || item.mediaMetadata.title == null ? "" : item.mediaMetadata.title.toString());
            state.put("author", item == null || item.mediaMetadata.artist == null ? "" : item.mediaMetadata.artist.toString());
            state.put("coverUrl", cover);
            state.put("positionMs", duration > 0 ? Math.min(position, duration) : position);
            state.put("durationMs", duration);
            state.put("speed", player == null ? 1 : player.getPlaybackParameters().speed);
            // Bridge 2: Timer, Sync-Stand und fertig gehörte Bücher für die neue Oberfläche
            // Bridge 4: Offline-Bücher mit Assistent, Anheften und Löschen
            // Bridge 5: Buch laden ohne Abspielen ("autoplay": false)
            // Bridge 6: Benachrichtigungen der App
            // Bridge 7: Mitlesen im E-Book (Spracherkennung im Gerät)
            // Bridge 8: bereitstehende App-Version ("update") und Befehl "updateNow"
            // Bridge 9: gewollter Zustand ("wanted"), Hörstand-Konflikt ("conflict"), Sicherung der Hörstände, Zeit zu einer Textstelle
            state.put("bridge", 10);
            state.put("update", Updater.available(this));
            state.put("readAlong", ReadAlong.state(this));
            state.put("notify", Notifier.status(this));
            long now = android.os.SystemClock.elapsedRealtime();
            if (offlineState == null || now - offlineAt > 2000) { offlineState = OfflineStore.status(this); offlineAt = now; }
            state.put("offline", offlineState);
            state.put("finished", PlayerPrefs.finished(this));
            PlaybackService service = PlaybackService.instance;
            if (service != null) {
                state.put("bookId", service.bookId());
                state.put("loading", service.loading);
                state.put("error", service.error);
                state.put("syncedAt", service.syncedAt);
                state.put("pending", service.pending());
                JSONObject conflict = service.conflict;
                state.put("conflict", conflict == null ? JSONObject.NULL : conflict);
                JSONObject sleep = new JSONObject();
                sleep.put("mode", service.sleepMode());
                sleep.put("remainingMs", service.sleepTarget() >= 0 ? JSONObject.NULL : service.sleepRemaining() >= 0 ? (Object) service.sleepRemaining() : JSONObject.NULL);
                sleep.put("targetMs", service.sleepTarget() >= 0 ? (Object) service.sleepTarget() : JSONObject.NULL);
                state.put("sleep", sleep);
            }
        } catch (org.json.JSONException ignored) { /* Primitive values cannot fail serialization. */ }
        return state;
    }
    private static String normalize(String text) {
        try {
            Uri u = Uri.parse(text.trim());
            String scheme = u.getScheme();
            String host = u.getHost();
            if (host == null || u.getEncodedAuthority() == null || u.getEncodedAuthority().contains("@") || !("https".equals(scheme) || "http".equals(scheme))) return null;
            if ("http".equals(scheme) && !privateHost(host)) return null;
            if (u.getPort() < -1 || u.getPort() > 65535) return null;
            return scheme + "://" + host + (u.getPort() == -1 ? "" : ":" + u.getPort());
        } catch (Exception e) { return null; }
    }
    private static boolean privateHost(String host) {
        if ("localhost".equalsIgnoreCase(host)) return true;
        // No DNS-based exception: avoid allowing a public hostname that resolves to a private address today.
        String[] parts = host.split("\\.", -1);
        if (parts.length != 4) return false;
        try {
            int[] p = new int[4];
            for (int i = 0; i < 4; i++) {
                if (!parts[i].matches("[0-9]{1,3}")) return false;
                p[i] = Integer.parseInt(parts[i]);
                if (p[i] > 255) return false;
            }
            return p[0] == 10 || p[0] == 192 && p[1] == 168 || p[0] == 172 && p[1] >= 16 && p[1] <= 31;
        } catch (NumberFormatException e) { return false; }
    }
    private boolean isOwnFile(Uri uri) {
        if (!"file".equals(uri.getScheme()) || uri.getPath() == null) return false;
        try {
            return new java.io.File(uri.getPath()).getCanonicalPath().startsWith(OfflineStore.root(this).getCanonicalPath() + "/");
        } catch (java.io.IOException e) { return false; }
    }
    /** Offline-Abgleich mit der Sitzung der Weboberfläche (Plan holen, löschen, laden, offline Gehörtes senden). */
    private void syncOffline(boolean afterFinish) {
        if (origin == null) return;
        offlineState = null;
        String cookie = CookieManager.getInstance().getCookie(origin + "/api/player/offline/plan");
        if (cookie != null && !cookie.isEmpty()) OfflineStore.sync(this, origin, cookie, afterFinish);
    }
    @Override protected void onResume() {
        super.onResume();
        syncOffline(false);
        Notifier.ensureScheduled(this);
        NightRefresh.ensureScheduled(getApplicationContext());
        Notifier.pollSoon(this);
        if (pendingUpdate != null && getPackageManager().canRequestPackageInstalls()) startUpdate(pendingUpdate);
        else if (origin != null) checkUpdate(false);
    }
    private boolean isSameOrigin(Uri uri) {
        if (origin == null || uri.getHost() == null) return false;
        String current = normalize(uri.toString());
        return origin.equals(current);
    }
    /** Eigene Seite im Stil der Weboberfläche statt eines Systemdialogs. */
    private void promptForServer() {
        if (setup != null) { setup.setVisibility(View.VISIBLE); return; }
        final int bg = Color.rgb(10, 12, 17), surface = Color.rgb(18, 21, 29), line = Color.rgb(39, 44, 58);
        final int text = Color.rgb(236, 238, 244), muted = Color.rgb(154, 163, 181), faint = Color.rgb(107, 116, 135);
        android.widget.LinearLayout box = new android.widget.LinearLayout(this);
        box.setOrientation(android.widget.LinearLayout.VERTICAL);
        box.setPadding(dp(24), dp(48), dp(24), dp(32));
        box.setGravity(android.view.Gravity.CENTER_HORIZONTAL);

        android.widget.ImageView icon = new android.widget.ImageView(this);
        icon.setImageResource(R.drawable.icon);
        icon.setClipToOutline(true);
        icon.setOutlineProvider(new android.view.ViewOutlineProvider() {
            @Override public void getOutline(View v, android.graphics.Outline o) { o.setRoundRect(0, 0, v.getWidth(), v.getHeight(), dp(20)); }
        });
        box.addView(icon, new android.widget.LinearLayout.LayoutParams(dp(88), dp(88)));

        android.widget.TextView title = label("AudioBook Wizarrd", 26, text);
        title.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        title.setGravity(android.view.Gravity.CENTER);
        box.addView(title, wide(dp(20)));
        android.widget.TextView lead = label(L.t("Verbinde die App mit deinem Server.", "Connect the app to your server.", "Connectez l’application à votre serveur."), 15, muted);
        lead.setGravity(android.view.Gravity.CENTER);
        box.addView(lead, wide(dp(6)));

        box.addView(label(L.t("Serveradresse", "Server address", "Adresse du serveur"), 13, muted), wide(dp(36)));
        EditText input = new EditText(this);
        input.setSingleLine(true);
        input.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        input.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_GO);
        input.setHint(L.t("https://abw.dein-server.ch", "https://abw.your-server.com", "https://abw.votre-serveur.com"));
        input.setTextColor(text);
        input.setHintTextColor(faint);
        input.setTextSize(16);
        input.setPadding(dp(16), dp(14), dp(16), dp(14));
        input.setBackground(rounded(surface, line));
        String saved = savedServer();
        input.setText(saved == null ? "" : saved);
        box.addView(input, wide(dp(8)));

        android.widget.TextView error = label("", 13, Color.rgb(255, 107, 107));
        error.setVisibility(View.GONE);
        box.addView(error, wide(dp(8)));
        box.addView(label(L.t("Unterwegs brauchst du eine HTTPS-Adresse. Im WLAN zu Hause geht auch die LAN-Adresse, "
            + "zum Beispiel http://192.168.1.5:8790.", "Away from home you need an HTTPS address. On your home Wi-Fi the LAN address "
            + "works too, for example http://192.168.1.5:8790.",
            "Hors de chez vous, il vous faut une adresse HTTPS. Sur votre Wi-Fi à la maison, l’adresse LAN fonctionne aussi, "
            + "par exemple http://192.168.1.5:8790."), 13, faint), wide(dp(8)));

        android.widget.TextView connect = label(L.t("Verbinden", "Connect", "Se connecter"), 16, Color.WHITE);
        connect.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        connect.setGravity(android.view.Gravity.CENTER);
        connect.setBackground(new android.graphics.drawable.RippleDrawable(
            android.content.res.ColorStateList.valueOf(Color.argb(60, 255, 255, 255)), rounded(Color.rgb(124, 92, 255), 0), null));
        android.widget.LinearLayout.LayoutParams clp = new android.widget.LinearLayout.LayoutParams(-1, dp(52));
        clp.topMargin = dp(28);
        box.addView(connect, clp);
        Runnable submit = () -> {
            String valid = normalize(input.getText().toString());
            if (valid == null) {
                error.setText(L.t("Bitte eine HTTPS-Adresse eingeben oder eine LAN-Adresse mit http://.", "Please enter an HTTPS address or a LAN address with http://.", "Veuillez saisir une adresse HTTPS ou une adresse LAN avec http://."));
                error.setVisibility(View.VISIBLE);
                return;
            }
            ((android.view.inputmethod.InputMethodManager) getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(input.getWindowToken(), 0);
            closeSetup();
            loadServer(valid);
        };
        connect.setOnClickListener(v -> submit.run());
        input.setOnEditorActionListener((v, id, e) -> { submit.run(); return true; });
        input.addTextChangedListener(new android.text.TextWatcher() {
            @Override public void beforeTextChanged(CharSequence c, int a, int b, int d) {}
            @Override public void onTextChanged(CharSequence c, int a, int b, int d) { error.setVisibility(View.GONE); }
            @Override public void afterTextChanged(android.text.Editable e) {}
        });
        if (origin != null) {
            android.widget.TextView cancel = label(L.t("Abbrechen", "Cancel", "Annuler"), 15, muted);
            cancel.setGravity(android.view.Gravity.CENTER);
            cancel.setPadding(0, dp(14), 0, dp(14));
            cancel.setOnClickListener(v -> closeSetup());
            box.addView(cancel, wide(dp(8)));
        }

        android.widget.ScrollView scroll = new android.widget.ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(bg);
        scroll.setClickable(true);
        android.widget.FrameLayout.LayoutParams blp = new android.widget.FrameLayout.LayoutParams(-1, -2, android.view.Gravity.CENTER);
        android.widget.FrameLayout holder = new android.widget.FrameLayout(this);
        holder.addView(box, blp);
        scroll.addView(holder, new android.widget.FrameLayout.LayoutParams(-1, -1));
        setup = scroll;
        content.addView(setup, new android.widget.FrameLayout.LayoutParams(-1, -1));
    }
    private void closeSetup() {
        if (setup == null) return;
        content.removeView(setup);
        setup = null;
    }

    /** Server nicht erreichbar: geladene Bücher zum Abspielen, dazu Erneut versuchen und Serveradresse.
     *  Kommt das Netz zurück, lädt die App die Oberfläche von selbst neu. */
    private void showOffline(String reason) {
        closeOffline();
        final int bg = Color.rgb(10, 12, 17), surface = Color.rgb(18, 21, 29), line = Color.rgb(39, 44, 58);
        final int text = Color.rgb(236, 238, 244), muted = Color.rgb(154, 163, 181), faint = Color.rgb(107, 116, 135);
        final int accent = Color.rgb(124, 92, 255);
        android.widget.LinearLayout box = new android.widget.LinearLayout(this);
        box.setOrientation(android.widget.LinearLayout.VERTICAL);
        box.setPadding(dp(20), dp(40), dp(20), dp(32));

        android.widget.TextView title = label(L.t("Kein Netz", "No network", "Pas de réseau"), 26, text);
        title.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        box.addView(title, wide(0));
        java.util.List<JSONObject> books = OfflineStore.readyBooks(this);
        box.addView(label(books.isEmpty()
            ? L.t("Der Server ist nicht erreichbar, und auf dem Handy sind keine Bücher geladen.", "The server can’t be reached, and no books are downloaded on this phone.", "Le serveur est injoignable et aucun livre n’est téléchargé sur ce téléphone.")
            : L.t("Der Server ist nicht erreichbar. Diese Bücher sind auf dem Handy und spielen trotzdem.", "The server can’t be reached. These books are on this phone and still play.", "Le serveur est injoignable. Ces livres sont sur ce téléphone et restent lisibles."), 15, muted), wide(dp(6)));

        java.util.List<Runnable> updates = new java.util.ArrayList<>();
        for (JSONObject e : books) {
            final int id = e.optInt("id");
            android.widget.LinearLayout row = new android.widget.LinearLayout(this);
            row.setOrientation(android.widget.LinearLayout.HORIZONTAL);
            row.setGravity(android.view.Gravity.CENTER_VERTICAL);
            row.setPadding(dp(12), dp(12), dp(12), dp(12));
            row.setBackground(new android.graphics.drawable.RippleDrawable(
                android.content.res.ColorStateList.valueOf(Color.argb(40, 255, 255, 255)), rounded(surface, line), null));
            android.widget.ImageView cover = new android.widget.ImageView(this);
            cover.setScaleType(android.widget.ImageView.ScaleType.CENTER_CROP);
            cover.setBackground(rounded(line, 0));
            cover.setClipToOutline(true);
            String item = CarShelf.coverItem(e.optString("cover", ""));
            java.io.File art = item.isEmpty() ? null : CoverProvider.cached(this, item);
            if (art != null && art.isFile()) cover.setImageURI(Uri.fromFile(art));
            row.addView(cover, new android.widget.LinearLayout.LayoutParams(dp(56), dp(56)));
            android.widget.LinearLayout info = new android.widget.LinearLayout(this);
            info.setOrientation(android.widget.LinearLayout.VERTICAL);
            info.setPadding(dp(12), 0, dp(8), 0);
            android.widget.TextView name = label(e.optString("title", ""), 15, text);
            name.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
            name.setMaxLines(2);
            name.setEllipsize(android.text.TextUtils.TruncateAt.END);
            info.addView(name);
            long duration = Math.round(e.optDouble("duration", 0) * 1000), pos = e.optLong("positionMs", 0);
            String sub = e.optString("author", "");
            if (duration > 0) sub += (sub.isEmpty() ? "" : " · ") + CarShelf.left(Math.max(0, (duration - pos) / 60_000));
            android.widget.TextView meta = label(sub, 13, muted);
            meta.setSingleLine(true);
            meta.setEllipsize(android.text.TextUtils.TruncateAt.END);
            info.addView(meta);
            row.addView(info, new android.widget.LinearLayout.LayoutParams(0, -2, 1));
            android.widget.TextView state = label("▶", 20, Color.WHITE);
            state.setGravity(android.view.Gravity.CENTER);
            state.setBackground(rounded(accent, 0));
            row.addView(state, new android.widget.LinearLayout.LayoutParams(dp(44), dp(44)));
            updates.add(() -> state.setText(playingBook() == id ? "❚❚" : "▶"));
            row.setOnClickListener(v -> {
                PlaybackService service = PlaybackService.instance;
                if (service != null && service.bookId() == id && controller != null) {
                    if (controller.getPlayWhenReady()) controller.pause(); else controller.play();
                } else {
                    String cookie = CookieManager.getInstance().getCookie(origin + "/api/player/start");
                    startingOrigin = origin;
                    startService(new Intent(this, PlaybackService.class)
                        .setAction(PlaybackService.ACTION_PLAY_BOOK)
                        .putExtra(PlaybackService.EXTRA_ORIGIN, origin)
                        .putExtra(PlaybackService.EXTRA_COOKIE, cookie == null ? "" : cookie)
                        .putExtra(PlaybackService.EXTRA_BOOK, id));
                    connectController();
                }
            });
            box.addView(row, wide(dp(12)));
        }

        android.widget.TextView retry = label(L.t("Erneut versuchen", "Try again", "Réessayer"), 16, Color.WHITE);
        retry.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        retry.setGravity(android.view.Gravity.CENTER);
        retry.setBackground(new android.graphics.drawable.RippleDrawable(
            android.content.res.ColorStateList.valueOf(Color.argb(60, 255, 255, 255)), rounded(books.isEmpty() ? accent : surface, books.isEmpty() ? 0 : line), null));
        android.widget.LinearLayout.LayoutParams rlp = new android.widget.LinearLayout.LayoutParams(-1, dp(52));
        rlp.topMargin = dp(28);
        box.addView(retry, rlp);
        retry.setOnClickListener(v -> retryOnline());
        android.widget.TextView address = label(L.t("Serveradresse", "Server address", "Adresse du serveur"), 15, muted);
        address.setGravity(android.view.Gravity.CENTER);
        address.setPadding(0, dp(14), 0, dp(14));
        address.setOnClickListener(v -> { closeOffline(); promptForServer(); });
        box.addView(address, wide(dp(4)));
        if (reason != null && !reason.isEmpty()) box.addView(label(reason, 12, faint), wide(dp(8)));

        android.widget.ScrollView scroll = new android.widget.ScrollView(this);
        scroll.setBackgroundColor(bg);
        scroll.setClickable(true);
        scroll.addView(box, new android.widget.FrameLayout.LayoutParams(-1, -2));
        offline = scroll;
        content.addView(offline, new android.widget.FrameLayout.LayoutParams(-1, -1));
        // Knöpfe dem Stand der Wiedergabe nachführen, solange die Ansicht offen ist
        Runnable tick = new Runnable() {
            @Override public void run() {
                if (offline != scroll) return;
                for (Runnable u : updates) u.run();
                scroll.postDelayed(this, 1000);
            }
        };
        tick.run();
        watchNetwork();
    }
    /** Hörstände sichern: Stände und Lesezeichen vom Server (wenn erreichbar) und die noch nicht übertragenen Stände
     *  dieses Geräts, als JSON-Datei im Ordner «Downloads». */
    private void backupProgress(String origin, String cookie) {
        new Thread(() -> {
            JSONObject data;
            try { data = OfflineStore.request(origin, cookie, "GET", "/api/me/progress/export", null, 15000); }
            catch (Exception e) {
                data = new JSONObject();
                try { data.put("format", "abw-progress").put("version", 1).put("books", new org.json.JSONArray()).put("offline", true); }
                catch (org.json.JSONException ignored) { /* bleibt leer */ }
            }
            String msg;
            try {
                data.put("device", OfflineStore.deviceProgress(this));
                String name = "abw-hoerstaende-" + new java.text.SimpleDateFormat("yyyy-MM-dd-HHmm", java.util.Locale.ROOT).format(new java.util.Date()) + ".json";
                byte[] bytes = data.toString(1).getBytes(java.nio.charset.StandardCharsets.UTF_8);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    android.content.ContentValues v = new android.content.ContentValues();
                    v.put(android.provider.MediaStore.Downloads.DISPLAY_NAME, name);
                    v.put(android.provider.MediaStore.Downloads.MIME_TYPE, "application/json");
                    Uri uri = getContentResolver().insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                    if (uri == null) throw new java.io.IOException("MediaStore");
                    try (java.io.OutputStream out = getContentResolver().openOutputStream(uri)) { if (out == null) throw new java.io.IOException("MediaStore"); out.write(bytes); }
                } else {
                    java.io.File dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                    if (dir == null) throw new java.io.IOException(L.t("Speicher nicht verfügbar", "Storage not available", "Stockage indisponible"));
                    dir.mkdirs();
                    try (java.io.FileOutputStream out = new java.io.FileOutputStream(new java.io.File(dir, name))) { out.write(bytes); }
                }
                msg = L.t("Gesichert in «Downloads»: ", "Saved to Downloads: ", "Enregistré dans Téléchargements : ") + name
                    + (data.optBoolean("offline") ? L.t(" (ohne Server, nur dieses Gerät)", " (no server, this device only)", " (sans serveur, cet appareil uniquement)") : "");
            } catch (Exception e) {
                msg = L.t("Sichern fehlgeschlagen", "Backup failed", "Échec de la sauvegarde");
            }
            final String text = msg;
            runOnUiThread(() -> Toast.makeText(this, text, Toast.LENGTH_LONG).show());
        }).start();
    }
    /** Laufendes Buch des Dienstes, 0 wenn nichts spielt. */
    private int playingBook() {
        PlaybackService service = PlaybackService.instance;
        return service != null && controller != null && controller.isPlaying() ? service.bookId() : 0;
    }
    private void retryOnline() {
        closeOffline();
        if (origin != null) web.loadUrl(origin + "/"); else promptForServer();
    }
    private void closeOffline() {
        if (offline == null) return;
        content.removeView(offline);
        offline = null;
    }
    /** Einmal je Aktivität: meldet Android wieder ein Netz, lädt eine offene Offline-Ansicht die Oberfläche neu. */
    private void watchNetwork() {
        if (networkWatch != null) return;
        android.net.ConnectivityManager cm = (android.net.ConnectivityManager) getSystemService(CONNECTIVITY_SERVICE);
        if (cm == null) return;
        networkWatch = new android.net.ConnectivityManager.NetworkCallback() {
            @Override public void onAvailable(android.net.Network n) {
                // Android meldet ein bestehendes Netz gleich beim Anmelden; das ist kein zurückgekehrtes Netz
                if (System.currentTimeMillis() - networkWatchSince < 1000) return;
                // Kurz warten: direkt nach dem Verbinden steht DNS oft noch nicht
                web.postDelayed(() -> { if (offline != null && !isFinishing()) retryOnline(); }, 1500);
            }
        };
        networkWatchSince = System.currentTimeMillis();
        try { cm.registerDefaultNetworkCallback(networkWatch); } catch (RuntimeException e) { networkWatch = null; }
    }
    private android.widget.TextView label(String value, int sp, int color) {
        android.widget.TextView t = new android.widget.TextView(this);
        t.setText(value);
        t.setTextSize(sp);
        t.setTextColor(color);
        return t;
    }
    private android.widget.LinearLayout.LayoutParams wide(int top) {
        android.widget.LinearLayout.LayoutParams lp = new android.widget.LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = top;
        return lp;
    }
    private android.graphics.drawable.GradientDrawable rounded(int fill, int stroke) {
        android.graphics.drawable.GradientDrawable d = new android.graphics.drawable.GradientDrawable();
        d.setColor(fill);
        d.setCornerRadius(dp(12));
        if (stroke != 0) d.setStroke(dp(1), stroke);
        return d;
    }
    private void loadServer(String url) {
        String valid = normalize(url);
        if (valid == null) { promptForServer(); return; }
        closeOffline();
        removePlayerListener();
        startingOrigin = null;
        if (controllerFuture != null) MediaController.releaseFuture(controllerFuture);
        controllerFuture = null;
        controller = null;
        origin = valid;
        if (!valid.equals(getSharedPreferences("abw", MODE_PRIVATE).getString("server", valid))) ShellCache.clearData(this);  // Daten des vorigen Servers
        getSharedPreferences("abw", MODE_PRIVATE).edit().putString("server", valid).apply();
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            // No unsafe bridge fallback: open the site in the regular browser instead.
            web.loadUrl("about:blank");
            Toast.makeText(this, L.t("WebView zu alt: im Browser öffnen", "WebView too old: opening in the browser", "WebView trop ancienne : ouverture dans le navigateur"), Toast.LENGTH_LONG).show();
            try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(valid + "/"))); }
            catch (Exception e) { Toast.makeText(this, L.t("Kein Browser verfügbar", "No browser available", "Aucun navigateur disponible"), Toast.LENGTH_LONG).show(); }
            return;
        }
        registerPlayerListener(valid);
        // Benachrichtigungen gehören zu einem Server: bei einem anderen Server neu einschalten
        String notifyOrigin = Notifier.origin(this);
        if (notifyOrigin != null && !notifyOrigin.equals(valid)) Notifier.forget(this);
        web.loadUrl(valid + (openPath != null ? openPath : "/"));
        openPath = null;
        syncOffline(false);
        checkUpdate(false);
    }
    private void checkUpdate(boolean manual) { checkUpdate(manual, false); }
    /** Neue App-Version aus den GitHub-Releases suchen; automatisch nur alle paar Stunden und nicht beim Hören oder Einschlafen.
     *  Mit direct startet das Update ohne Rückfrage (Knopf «Aktualisieren» in der Oberfläche). */
    private void checkUpdate(boolean manual, boolean direct) {
        if (!Updater.enabled()) { if (manual) toast(L.t("Diese App-Fassung hat keine Update-Quelle", "This app build has no update source", "Cette version de l’application n’a pas de source de mise à jour")); return; }
        if (!manual && (!Updater.due(this) || quietForUpdate())) return;
        new Thread(() -> {
            try {
                Updater.Release release = Updater.latest(this);
                if (release == null || release.code <= Updater.installedCode(this)) {
                    if (manual) toast(L.t("Die App ist aktuell", "The app is up to date", "L’application est à jour"));
                    return;
                }
                runOnUiThread(() -> {
                    if (isFinishing()) return;
                    if (direct) { startUpdate(release); return; }
                    new AlertDialog.Builder(this).setTitle(L.t("Neue App-Version ", "New app version ", "Nouvelle version de l’application ") + release.name)
                        .setMessage(L.t("Die App lädt die neue Version von GitHub und installiert sie. Eine laufende Wiedergabe stoppt dabei kurz.", "The app downloads the new version from GitHub and installs it. Playback stops briefly.", "L’application télécharge la nouvelle version depuis GitHub et l’installe. La lecture s’interrompt brièvement."))
                        .setPositiveButton(L.t("Aktualisieren", "Update", "Mettre à jour"), (d, w) -> startUpdate(release))
                        .setNegativeButton(L.t("Später", "Later", "Plus tard"), null).show();
                });
            } catch (Exception e) { if (manual) toast(L.t("Update-Prüfung nicht möglich", "Could not check for updates", "Impossible de vérifier les mises à jour")); /* Sonst normale Nutzung. */ }
        }).start();
    }
    private boolean quietForUpdate() {
        MediaController player = activePlayer();
        PlaybackService service = PlaybackService.instance;
        return Updater.quiet(player != null && player.isPlaying(), service == null ? null : service.sleepMode(), service != null && service.stoppedBySleep());
    }
    private void startUpdate(Updater.Release release) {
        if (!getPackageManager().canRequestPackageInstalls()) {
            // Einmalig: Android muss der App erlauben, Updates zu installieren. Danach geht es in onResume weiter.
            pendingUpdate = release;
            new AlertDialog.Builder(this).setTitle(L.t("Installieren erlauben", "Allow installing", "Autoriser l’installation"))
                .setMessage(L.t("Android fragt einmal, ob diese App Updates installieren darf. Schalte «Dieser Quelle vertrauen» ein und kehre dann zurück.", "Android asks once whether this app may install updates. Turn on “Allow from this source” and come back.", "Android demande une fois si cette application peut installer des mises à jour. Activez « Autoriser cette source » puis revenez."))
                .setPositiveButton(L.t("Weiter", "Continue", "Continuer"), (d, w) -> {
                    try { startActivity(new Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + getPackageName()))); }
                    catch (Exception e) { pendingUpdate = null; toast(L.t("Einstellung nicht gefunden", "Setting not found", "Réglage introuvable")); }
                })
                .setNegativeButton(L.t("Abbrechen", "Cancel", "Annuler"), (d, w) -> pendingUpdate = null).show();
            return;
        }
        pendingUpdate = null;
        ProgressBar bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        bar.setIndeterminate(true);
        bar.setMax(100);
        bar.setPadding(dp(24), dp(16), dp(24), 0);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle(L.t("Update wird geladen", "Downloading update", "Téléchargement de la mise à jour")).setView(bar).setCancelable(false).show();
        new Thread(() -> {
            try {
                Updater.install(this, release, percent -> runOnUiThread(() -> {
                    if (percent >= 0) { bar.setIndeterminate(false); bar.setProgress(percent); }
                }));
                runOnUiThread(dialog::dismiss);
            } catch (Exception e) {
                runOnUiThread(() -> { dialog.dismiss(); toast(L.t("Update fehlgeschlagen: ", "Update failed: ", "Échec de la mise à jour : ") + e.getMessage()); });
            }
        }).start();
    }

    private void toast(String text) {
        runOnUiThread(() -> Toast.makeText(this, text, Toast.LENGTH_SHORT).show());
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == FILE_PICKER_REQUEST && uploadCallback != null) {
            uploadCallback.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
            uploadCallback = null;
        }
    }
    @Override public void onBackPressed() {
        if (setup != null && origin != null) closeSetup();
        else if (offline != null) super.onBackPressed();
        else if (setup == null && web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
    @Override protected void onStop() {
        // Mitlesen nur bei sichtbarer Ansicht; die Oberfläche meldet sich beim Zurückkommen wieder an
        ReadAlong.close();
        super.onStop();
    }
    @Override protected void onDestroy() {
        removePlayerListener();
        if (networkWatch != null) {
            try { ((android.net.ConnectivityManager) getSystemService(CONNECTIVITY_SERVICE)).unregisterNetworkCallback(networkWatch); } catch (RuntimeException ignored) { }
            networkWatch = null;
        }
        if (controllerFuture != null) MediaController.releaseFuture(controllerFuture);
        web.destroy(); super.onDestroy();
    }
}
