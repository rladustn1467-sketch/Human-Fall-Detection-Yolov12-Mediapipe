package com.humanfall.app.location;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Turning sharing off must also delete the position on the server. When there is no network at that moment the
 * phone has already stopped sending; this job (Android's own JobScheduler, no extra library) tries again as soon as
 * a network is there, also after a reboot. It only ever turns sharing OFF on the server, never on, and only with the
 * login sharing was turned on with: if that login is gone (logout), the server already deleted the share with it, and
 * another account logged in on this phone later is never touched (LocationUpload.stopOnServer: no cookie = done).
 */
public final class PendingDelete extends JobService {
    static final int JOB_ID = 7301;
    private static final ExecutorService IO = Executors.newSingleThreadExecutor();

    /** Remember that the server still has to be told, and try at once. */
    static void request(Context c) {
        ShareState.setPendingDelete(c, true);
        tryNow(c, null);
    }

    /** Try once now (in the background) if a delete is still owed; on failure the job waits for a network. */
    static void tryNow(Context c, Runnable done) {
        Context app = c.getApplicationContext();
        if (!ShareState.pendingDelete(app)) {
            if (done != null) done.run();
            return;
        }
        String base = ShareState.base(app);
        String cookie = ShareState.cookieForShare(app);   // 공유를 켠 로그인일 때만 (주 스레드에서 읽음)
        IO.execute(() -> {
            boolean ok = base == null || new LocationUpload(base).stopOnServer(cookie);
            if (ok) {
                ShareState.setPendingDelete(app, false);
                JobScheduler js = app.getSystemService(JobScheduler.class);
                if (js != null) js.cancel(JOB_ID);
            } else {
                schedule(app);
            }
            if (done != null) done.run();
        });
    }

    private static void schedule(Context c) {
        JobScheduler js = c.getSystemService(JobScheduler.class);
        if (js == null) return;
        JobInfo job = new JobInfo.Builder(JOB_ID, new ComponentName(c, PendingDelete.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setBackoffCriteria(30_000, JobInfo.BACKOFF_POLICY_EXPONENTIAL)
                .setPersisted(true)
                .build();
        js.schedule(job);
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        if (!ShareState.pendingDelete(this)) return false;
        String base = ShareState.base(this);
        String cookie = ShareState.cookieForShare(this);
        IO.execute(() -> {
            boolean ok = base == null || new LocationUpload(base).stopOnServer(cookie);
            if (ok) ShareState.setPendingDelete(this, false);
            jobFinished(params, !ok);   // 실패하면 시스템이 다시 시도
        });
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return ShareState.pendingDelete(this);
    }
}
