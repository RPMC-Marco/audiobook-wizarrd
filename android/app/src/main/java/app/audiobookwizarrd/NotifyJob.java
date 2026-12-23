package app.audiobookwizarrd;

import android.app.job.JobParameters;
import android.app.job.JobService;

/** Arbeit im Hintergrund: neue Meldungen abholen (geplant von Notifier) und nachts die Übersicht auffrischen (NightRefresh). */
public class NotifyJob extends JobService {
    @Override public boolean onStartJob(JobParameters params) {
        L.load(this);
        new Thread(() -> {
            boolean night = params.getJobId() == NightRefresh.JOB;
            if (night) NightRefresh.run(this); else Notifier.poll(this);
            jobFinished(params, false);
            if (night) NightRefresh.schedule(getApplicationContext());  // erst nach dem Ende: Neuplanen bricht einen laufenden Auftrag ab
        }).start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) {
        return true;
    }
}
