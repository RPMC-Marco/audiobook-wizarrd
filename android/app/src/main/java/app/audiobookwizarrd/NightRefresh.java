package app.audiobookwizarrd;

import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Context;
import android.webkit.CookieManager;

import java.time.Duration;
import java.time.ZonedDateTime;

/** Holt die Serienübersicht einmal in der Nacht aufs Gerät, damit sie am Morgen und nach einem Server-Update sofort dasteht.
 *  Läuft im ersten Wartungsfenster nach zwei Uhr; schläft das Gerät tief, kann Android das auf später verschieben. */
final class NightRefresh {
    static final int JOB = 42;
    private static final int HOUR = 2;

    private NightRefresh() {}

    /** Zeit bis zum nächsten Lauf: heute oder morgen um zwei Uhr, nach der Uhr des Geräts. */
    static long delayMs(ZonedDateTime now) {
        ZonedDateTime next = now.toLocalDate().atTime(HOUR, 0).atZone(now.getZone());
        if (!next.isAfter(now)) next = now.toLocalDate().plusDays(1).atTime(HOUR, 0).atZone(now.getZone());
        return Duration.between(now, next).toMillis();
    }

    static void schedule(Context c) {
        jobs(c).schedule(new JobInfo.Builder(JOB, new ComponentName(c, NotifyJob.class))
            .setMinimumLatency(delayMs(ZonedDateTime.now()))
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
            .setPersisted(true)
            .build());
    }

    /** Beim Öffnen der App: nach der Installation und nach «Beenden erzwingen» fehlt der Auftrag. */
    static void ensureScheduled(Context c) {
        if (jobs(c).getPendingJob(JOB) == null) schedule(c);
    }

    /** Läuft im Hintergrund-Thread. */
    static void run(Context c) {
        String origin = c.getSharedPreferences("abw", Context.MODE_PRIVATE).getString("server", "");
        if (origin.isEmpty()) return;
        String cookie = CookieManager.getInstance().getCookie(origin + "/");
        if (cookie != null && !cookie.isEmpty()) ShellCache.night(c, origin, cookie);
    }

    private static JobScheduler jobs(Context c) { return (JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE); }
}
