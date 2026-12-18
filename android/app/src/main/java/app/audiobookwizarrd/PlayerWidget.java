package app.audiobookwizarrd;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.view.View;
import android.widget.RemoteViews;

/** Widget 4 × 1: Cover, Titel, Kapitel mit Restzeit, zurück, Play/Pause, vor. Der Wiedergabedienst meldet jeden Wechsel
 *  (show); ohne laufenden Dienst zeigt es das zuletzt gehörte Buch, und Play öffnet die App, die es weiterspielt. */
public final class PlayerWidget extends AppWidgetProvider {
    static final String ACTION_COMMAND = "app.audiobookwizarrd.WIDGET_COMMAND";
    static final String ACTION_RESUME = "app.audiobookwizarrd.WIDGET_RESUME";
    static final String EXTRA_COMMAND = "command", EXTRA_BOOK = "book";
    /** Unter dieser Breite (dp) fallen die Sprungknöpfe weg. */
    private static final int NARROW_DP = 220;

    private static SharedPreferences prefs(Context c) { return c.getApplicationContext().getSharedPreferences("widget", Context.MODE_PRIVATE); }

    /** Stand vom Wiedergabedienst: merken und alle Widgets neu zeichnen. */
    static void show(Context c, int bookId, String title, String line, int progress, String coverItem, boolean playing, boolean live) {
        SharedPreferences.Editor e = prefs(c).edit().putBoolean("playing", playing).putBoolean("live", live);
        if (bookId > 0) e.putInt("book", bookId).putString("title", title).putString("line", line).putInt("progress", progress).putString("cover", coverItem);
        e.apply();
        redraw(c);
    }
    /** Nur «läuft der Dienst» ändern, etwa wenn er endet. */
    static void live(Context c, boolean live) {
        prefs(c).edit().putBoolean("live", live).putBoolean("playing", live && prefs(c).getBoolean("playing", false)).apply();
        redraw(c);
    }
    static int lastBook(Context c) { return prefs(c).getInt("book", 0); }

    static void redraw(Context c) {
        AppWidgetManager m = AppWidgetManager.getInstance(c);
        if (m == null) return;
        int[] ids = m.getAppWidgetIds(new ComponentName(c, PlayerWidget.class));
        for (int id : ids) m.updateAppWidget(id, views(c, m.getAppWidgetOptions(id)));
    }

    @Override public void onUpdate(Context c, AppWidgetManager m, int[] ids) {
        for (int id : ids) m.updateAppWidget(id, views(c, m.getAppWidgetOptions(id)));
    }
    @Override public void onAppWidgetOptionsChanged(Context c, AppWidgetManager m, int id, Bundle options) {
        m.updateAppWidget(id, views(c, options));
    }
    @Override public void onReceive(Context c, Intent intent) {
        super.onReceive(c, intent);
        if (!ACTION_COMMAND.equals(intent.getAction())) return;
        PlaybackService s = PlaybackService.instance;
        if (s != null) s.widgetCommand(intent.getStringExtra(EXTRA_COMMAND));
        else live(c, false);
    }

    private static RemoteViews views(Context c, Bundle options) {
        L.load(c);
        SharedPreferences p = prefs(c);
        RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget_player);
        int book = p.getInt("book", 0);
        boolean live = p.getBoolean("live", false) && PlaybackService.instance != null, playing = live && p.getBoolean("playing", false);
        boolean narrow = options != null && options.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH, 300) < NARROW_DP;
        Intent open = new Intent(c, MainActivity.class).setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        v.setOnClickPendingIntent(R.id.widget_text, PendingIntent.getActivity(c, 0, open, PendingIntent.FLAG_IMMUTABLE));
        v.setOnClickPendingIntent(R.id.widget_cover, PendingIntent.getActivity(c, 0, open, PendingIntent.FLAG_IMMUTABLE));
        if (book <= 0) {
            v.setTextViewText(R.id.widget_title, L.t("Noch nichts gehört", "Nothing played yet", "Rien écouté pour l’instant"));
            v.setTextViewText(R.id.widget_line, L.t("Tippen, um ABW zu öffnen", "Tap to open ABW", "Touchez pour ouvrir ABW"));
            v.setImageViewResource(R.id.widget_cover, R.drawable.ic_widget_headphones);
            v.setViewVisibility(R.id.widget_progress, View.GONE);
            for (int id : new int[]{R.id.widget_back, R.id.widget_play, R.id.widget_forward}) v.setViewVisibility(id, View.GONE);
            return v;
        }
        v.setTextViewText(R.id.widget_title, p.getString("title", ""));
        v.setTextViewText(R.id.widget_line, live ? p.getString("line", "") : L.t("Pausiert", "Paused", "En pause"));
        v.setViewVisibility(R.id.widget_progress, View.VISIBLE);
        v.setProgressBar(R.id.widget_progress, 1000, Math.max(0, Math.min(1000, p.getInt("progress", 0))), false);
        Bitmap cover = CoverProvider.small(c, p.getString("cover", ""), 160);
        if (cover != null) v.setImageViewBitmap(R.id.widget_cover, cover); else v.setImageViewResource(R.id.widget_cover, R.drawable.ic_widget_headphones);
        v.setViewVisibility(R.id.widget_play, View.VISIBLE);
        v.setImageViewResource(R.id.widget_play, playing ? androidx.media3.session.R.drawable.media3_icon_pause : androidx.media3.session.R.drawable.media3_icon_play);
        v.setInt(R.id.widget_play, "setColorFilter", 0xFF24121F);  // dunkles Symbol auf dem hellen Knopf
        v.setContentDescription(R.id.widget_play, playing ? L.t("Pause", "Pause", "Pause") : L.t("Abspielen", "Play", "Lecture"));
        if (live) v.setOnClickPendingIntent(R.id.widget_play, command(c, "toggle", 1));
        else v.setOnClickPendingIntent(R.id.widget_play, PendingIntent.getActivity(c, 2,
            new Intent(c, MainActivity.class).setAction(ACTION_RESUME).putExtra(EXTRA_BOOK, book)
                .setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
        // Sprünge nur bei laufendem Dienst und genug Platz
        int skip = live && !narrow ? View.VISIBLE : View.GONE;
        PlayerPrefs.Settings s = PlayerPrefs.settings(c);
        v.setViewVisibility(R.id.widget_back, skip);
        v.setViewVisibility(R.id.widget_forward, skip);
        v.setImageViewResource(R.id.widget_back, skipDrawable(s.skipBack, false));
        v.setImageViewResource(R.id.widget_forward, skipDrawable(s.skipForward, true));
        v.setContentDescription(R.id.widget_back, L.t(s.skipBack + " Sekunden zurück", s.skipBack + " seconds back", s.skipBack + " secondes en arrière"));
        v.setContentDescription(R.id.widget_forward, L.t(s.skipForward + " Sekunden vor", s.skipForward + " seconds forward", s.skipForward + " secondes en avant"));
        v.setOnClickPendingIntent(R.id.widget_back, command(c, "back", 3));
        v.setOnClickPendingIntent(R.id.widget_forward, command(c, "forward", 4));
        return v;
    }

    private static PendingIntent command(Context c, String cmd, int request) {
        Intent i = new Intent(c, PlayerWidget.class).setAction(ACTION_COMMAND).putExtra(EXTRA_COMMAND, cmd);
        return PendingIntent.getBroadcast(c, request, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    /** Symbol mit Sekundenzahl, wenn Media3 eines hat (5, 10, 15, 30), sonst das allgemeine. */
    private static int skipDrawable(int seconds, boolean forward) {
        switch (seconds) {
            case 5: return forward ? androidx.media3.session.R.drawable.media3_icon_skip_forward_5 : androidx.media3.session.R.drawable.media3_icon_skip_back_5;
            case 10: return forward ? androidx.media3.session.R.drawable.media3_icon_skip_forward_10 : androidx.media3.session.R.drawable.media3_icon_skip_back_10;
            case 15: return forward ? androidx.media3.session.R.drawable.media3_icon_skip_forward_15 : androidx.media3.session.R.drawable.media3_icon_skip_back_15;
            case 30: return forward ? androidx.media3.session.R.drawable.media3_icon_skip_forward_30 : androidx.media3.session.R.drawable.media3_icon_skip_back_30;
            default: return forward ? androidx.media3.session.R.drawable.media3_icon_skip_forward : androidx.media3.session.R.drawable.media3_icon_skip_back;
        }
    }
}
