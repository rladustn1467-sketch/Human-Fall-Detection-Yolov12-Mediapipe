package com.humanfall.app.location;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.net.ConnectivityManager;
import android.net.Network;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.util.Log;
import androidx.annotation.Nullable;
import androidx.core.app.NotificationCompat;
import androidx.core.app.ServiceCompat;
import androidx.core.content.ContextCompat;
import com.humanfall.app.MainActivity;
import com.humanfall.app.R;
import com.humanfall.app.detect.DetectorRuntime;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Family location sharing that keeps going with the screen off, in other apps and on the home screen (user request
 * 2026-11-11): a foreground service of type "location" with an ongoing notification and a "공유 끄기" button.
 *
 * - Started only from the app screen (LocationSharePlugin), so the "while using the app" permission is enough
 *   (no background location permission). Not restarted by the system after it is killed (START_NOT_STICKY): the app
 *   resumes it the next time it is opened (ResumeRule), never after the person or the server ended sharing.
 * - Positions: LocationSource (Android's LocationManager now), measured and sent every 3 minutes while moving (full
 *   accuracy) and every 10 minutes while staying (power-saving accuracy); MotionRule decides (50 m, GPS wobble
 *   ignored). Sent to the existing API with the web app's login (ShareState.cookieForShare), the latest one only.
 *   Starting or resuming sends a position at once (one measured in the last 2 minutes, or the first new one).
 * - The server ending the share (401/409/403/404: logout, withdrawal, leaving or removal, another phone, feature off)
 *   stops it here and it is not resumed. The person turning it off stops it at once and deletes the position on the
 *   server (PendingDelete retries without network).
 * - Never on a phone connected as a fall detector (that phone's position is the home's, not a person's).
 * - The web screen does not send positions itself while this exists (js/location.js), so nothing is sent twice.
 */
public class LocationShareService extends Service implements LocationSource.Listener {
    private static final String TAG = "LocationShare";
    public static final String ACTION_STOP = "com.humanfall.app.location.STOP";   // 알림의 '공유 끄기'
    static final String CHANNEL = "location_share";
    static final int NOTIFICATION_ID = 4201;
    static final int ENDED_ID = 4202;
    static final long NO_FIX_EXTRA_MS = 60_000;   // 간격 두 번 + 1분 동안 위치가 없으면 '위치를 찾는 중'
    static final String TEST_SCALE_FILE = "location_test_scale";   // debug 빌드 시험 전용: 간격을 줄임 (에뮬레이터)
    static final long MAX_FIX_AGE_MS = 600_000;   // 서버가 받는 위치의 나이 상한 (그보다 오래된 위치는 버림)
    static final long[] RETRY_MS = {10_000, 30_000, 60_000};
    static final long SKIPPED_RETRY_MS = 6_000;   // 서버는 5초에 한 번만 저장함

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private LocationSource source;
    private LocationUpload upload;
    private PowerManager.WakeLock wakeLock;
    private ConnectivityManager.NetworkCallback netCallback;
    private boolean started, sending;
    private double[] latest;          // {lat, lng, accuracy(-1 = 없음)}
    private long latestAt;            // 휴대폰 시각(ms)으로 위치를 잰 때
    private long lastFixAt;
    private final MotionRule motion = new MotionRule();
    private double scale = 1;         // 간격 배율 (배포용 빌드는 늘 1)
    private boolean sendNext = true;  // 다음 위치는 간격을 기다리지 않고 보냄 (시작·이어 감·움직이기 시작)
    private int retryStep;

    // ---- 바깥에서 부르는 것 ----

    /** Permissions this needs: location (precise or approximate) and, on Android 13+, notifications. */
    public static boolean permissionsOk(Context c) {
        boolean location = granted(c, Manifest.permission.ACCESS_FINE_LOCATION) || granted(c, Manifest.permission.ACCESS_COARSE_LOCATION);
        boolean notify = Build.VERSION.SDK_INT < 33 || granted(c, Manifest.permission.POST_NOTIFICATIONS);
        return location && notify;
    }

    static boolean granted(Context c, String p) {
        return ContextCompat.checkSelfPermission(c, p) == PackageManager.PERMISSION_GRANTED;
    }

    static boolean isDetector(Context c) {
        return DetectorRuntime.link(c).isPaired();
    }

    /**
     * Start (or keep) the service. Call only while the app is on screen (Android 12+ refuses a foreground service
     * started from the background). Returns null when started, else why not (shown to the person).
     */
    public static String start(Context c) {
        if (isDetector(c)) return "이 휴대폰은 낙상 감지 기기로 연결되어 있어 위치 공유를 켤 수 없어요.";
        if (!permissionsOk(c)) return "위치와 알림 권한이 있어야 위치를 공유할 수 있어요.";
        if (!ShareState.wanted(c) || ShareState.login(c) == null) return "위치 공유가 꺼져 있어요.";
        try {
            ContextCompat.startForegroundService(c, new Intent(c, LocationShareService.class));
            return null;
        } catch (RuntimeException e) {   // 백그라운드에서 시작 불가 등
            Log.w(TAG, "위치 공유 서비스를 시작하지 못함: " + e.getClass().getSimpleName());
            return "위치 공유를 시작하지 못했어요. 앱을 연 상태에서 다시 시도해 주세요.";
        }
    }

    /**
     * End sharing on this phone: it is not resumed later. deleteOnServer: the person turned it off (or this phone can
     * no longer share), so the server must drop the position too (retried without network). Without it: the server
     * already ended it (logout, withdrawal, leaving, removal). endedText: a one-time notice for the person, or null.
     */
    public static void end(Context c, boolean deleteOnServer, @Nullable String endedText) {
        Context app = c.getApplicationContext();
        boolean was = ShareState.wanted(app) || ShareState.running;
        ShareState.setWanted(app, false);
        if (deleteOnServer && ShareState.login(app) != null) PendingDelete.request(app);
        app.stopService(new Intent(app, LocationShareService.class));
        ShareState.running = false;
        if (endedText != null && was) notifyEnded(app, endedText);
    }

    // ---- 서비스 ----

    @Override
    public void onCreate() {
        super.onCreate();
        createChannel(this);
        source = new PlatformLocationSource(this);
        upload = new LocationUpload(ShareState.base(this));
        PowerManager pm = getSystemService(PowerManager.class);
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "humanfall:location-upload");
        wakeLock.setReferenceCounted(false);
    }

    @Override
    public int onStartCommand(@Nullable Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            end(this, true, null);
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!ShareState.wanted(this) || !permissionsOk(this) || isDetector(this) || ShareState.base(this) == null) {
            ShareState.running = false;
            stopSelf();
            return START_NOT_STICKY;
        }
        try {
            int type = Build.VERSION.SDK_INT >= 29 ? ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION : 0;
            ServiceCompat.startForeground(this, NOTIFICATION_ID, notification(), type);
        } catch (RuntimeException e) {   // 권한이 없거나 백그라운드에서 시작됨 (Android 14+)
            Log.w(TAG, "위치 공유 알림을 띄우지 못해 멈춤: " + e.getClass().getSimpleName());
            ShareState.running = false;
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!started) {
            started = true;
            ShareState.running = true;
            ShareState.problem = "searching";
            ShareState.mode = motion.mode().name();
            scale = testScale();
            lastFixAt = System.currentTimeMillis();
            sendNext = true;   // 시작·이어 감: 첫 위치는 바로
            try {
                source.start(this, interval(), false, true);
            } catch (SecurityException e) {   // 그사이 권한이 거둬짐
                end(this, true, "위치 권한이 없어 위치 공유를 멈췄어요.");
                return START_NOT_STICKY;
            }
            if (!source.locationEnabled()) ShareState.problem = "gps_off";
            watchNetwork();
            main.postDelayed(this::checkNoFix, 30_000);
            updateNotification();
        }
        return START_NOT_STICKY;   // 시스템이 정리하면 다시 시작하지 않음: 다음에 앱을 열 때 이어 감
    }

    @Override
    public void onDestroy() {
        started = false;   // 2026-11-23 점검: 보내던 중에 멈추면 늦게 온 결과가 알림을 다시 띄우거나 멈춘 실행기에 일을 넣었음
        main.removeCallbacksAndMessages(null);
        if (source != null) source.stop();
        if (netCallback != null) {
            try {
                getSystemService(ConnectivityManager.class).unregisterNetworkCallback(netCallback);
            } catch (RuntimeException ignored) {
                // 이미 해제됨
            }
        }
        io.shutdown();
        if (wakeLock.isHeld()) wakeLock.release();
        ShareState.running = false;
        super.onDestroy();
    }

    @Nullable
    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    // ---- 위치 ----

    @Override
    public void onFix(double lat, double lng, Float accuracyM, long elapsedMs) {
        long now = System.currentTimeMillis();
        if (elapsedMs > MAX_FIX_AGE_MS) return;
        latest = new double[]{lat, lng, accuracyM == null ? -1 : accuracyM};
        latestAt = now - elapsedMs;
        lastFixAt = now;
        if ("searching".equals(ShareState.problem) || "gps_off".equals(ShareState.problem)) ShareState.problem = null;
        MotionRule.Mode before = motion.mode();
        if (motion.onFix(lat, lng, latest[2])) {
            // 움직이기 시작함 → 3분 간격(정확하게), 머무름 → 10분 간격(절전). 움직이기 시작하면 이 위치는 바로 보냄
            ShareState.mode = motion.mode().name();
            if (motion.mode() == MotionRule.Mode.MOVING && before == MotionRule.Mode.STILL) sendNext = true;
            restartSource();
        }
        updateNotification();
        // 간격마다 한 번만 보냄 (여러 위치 제공자가 같은 간격에 겹쳐 줄 수 있으므로 간격의 80% 안에 온 것은 넘김)
        if (sendNext || now - ShareState.lastSentAt >= interval() * 8 / 10) {
            sendNext = false;
            sendLatest();
        }
    }

    /** The measuring and sending interval of the current mode (scaled only by the debug-build test file). */
    long interval() {
        return Math.max(5_000, (long) (motion.intervalMs() * scale));
    }

    private void restartSource() {
        try {
            source.start(this, interval(), motion.mode() == MotionRule.Mode.STILL, false);
        } catch (SecurityException e) {
            end(this, true, "위치 권한이 없어 위치 공유를 멈췄어요.");
        }
    }

    /** debug builds only: a file written by the emulator test shortens the intervals (e.g. 0.1 = 18 s / 60 s). */
    private double testScale() {
        if ((getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) == 0) return 1;
        java.io.File f = new java.io.File(getFilesDir(), TEST_SCALE_FILE);
        if (!f.exists()) return 1;
        try (java.io.BufferedReader r = new java.io.BufferedReader(new java.io.FileReader(f))) {
            double v = Double.parseDouble(r.readLine().trim());
            return v > 0 && v <= 1 ? v : 1;
        } catch (java.io.IOException | RuntimeException e) {
            return 1;
        }
    }

    @Override
    public void onLocationEnabled(boolean enabled) {
        if (!enabled) ShareState.problem = "gps_off";
        else if ("gps_off".equals(ShareState.problem)) ShareState.problem = "searching";
        updateNotification();
    }

    private void checkNoFix() {
        if (!started) return;
        if (System.currentTimeMillis() - lastFixAt >= 2 * interval() + NO_FIX_EXTRA_MS && ShareState.problem == null) {
            ShareState.problem = source.locationEnabled() ? "searching" : "gps_off";
            updateNotification();
        }
        main.postDelayed(this::checkNoFix, 30_000);
    }

    static double distance(double[] a, double[] b) {
        return MotionRule.distance(a, b);
    }

    // ---- 보내기 ----

    private void sendLatest() {
        if (sending || latest == null || !started || io.isShutdown()) return;
        long age = System.currentTimeMillis() - latestAt;
        if (age > MAX_FIX_AGE_MS) return;   // 너무 오래된 위치는 보내지 않음 (새 위치를 기다림)
        String cookie = ShareState.cookieForShare(this);   // 공유를 켠 로그인일 때만 (주 스레드에서 읽음)
        if (cookie == null) {   // 로그아웃했거나 다른 계정으로 로그인함: 서버는 이미 공유를 끝냄
            end(this, false, "로그인이 바뀌어 위치 공유를 멈췄어요.");
            return;
        }
        sending = true;
        double[] pos = latest;
        LocationUpload.Fix fix = new LocationUpload.Fix(pos[0], pos[1], pos[2] < 0 ? null : pos[2], age);
        io.execute(() -> {
            wakeLock.acquire(30_000);   // 화면이 꺼져 있어도 보내는 동안은 깨어 있게 (최대 30초)
            LocationUpload.Result r;
            try {
                r = upload.send(fix, cookie);
            } finally {
                if (wakeLock.isHeld()) wakeLock.release();
            }
            main.post(() -> afterSend(r, pos));
        });
    }

    private void afterSend(LocationUpload.Result r, double[] pos) {
        sending = false;
        if (!started) return;
        switch (r) {
            case OK:
                ShareState.lastSentAt = System.currentTimeMillis();
                retryStep = 0;
                if ("network".equals(ShareState.problem)) ShareState.problem = null;
                break;
            case BAD_VALUE:
                break;
            case SKIPPED:
                // 서버가 이번 위치를 저장하지 않음 (바로 전에 보낸 위치와 5초 안): 보낸 것으로 치지 않고 잠시 뒤 최신 위치로 다시
                main.postDelayed(this::sendLatest, SKIPPED_RETRY_MS);
                break;
            case STOP:
                // 서버에서 공유가 끝남 (로그아웃·탈퇴·그룹 나가기·내보내짐·다른 기기에서 켬·기능 꺼짐): 다시 켜지 않음
                end(this, false, "가족 위치 공유가 서버에서 끝나 이 휴대폰도 멈췄어요. 다시 공유하려면 앱에서 켜 주세요.");
                return;
            case RETRY:
                ShareState.problem = "network";
                long delay = RETRY_MS[Math.min(retryStep, RETRY_MS.length - 1)];
                retryStep++;
                main.postDelayed(this::sendLatest, delay);
                break;
        }
        updateNotification();
    }

    private void watchNetwork() {
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        netCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(Network network) {
                main.post(() -> {
                    if ("network".equals(ShareState.problem)) sendLatest();   // 연결되면 기다리지 않고 최신 위치를 보냄
                });
            }
        };
        try {
            cm.registerDefaultNetworkCallback(netCallback);
        } catch (RuntimeException e) {
            netCallback = null;
        }
    }

    // ---- 알림 ----

    static void createChannel(Context c) {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, "가족 위치 공유", NotificationManager.IMPORTANCE_LOW);
            ch.setDescription("가족에게 내 위치를 공유하는 동안 보이는 알림");
            c.getSystemService(NotificationManager.class).createNotificationChannel(ch);
        }
    }

    private String statusText() {
        String p = ShareState.problem;
        boolean approximate = !granted(this, Manifest.permission.ACCESS_FINE_LOCATION);
        String text = "gps_off".equals(p) ? "휴대폰 위치(GPS)가 꺼져 있어요. 켜면 다시 보내요."
                : "searching".equals(p) ? "위치를 찾는 중이에요."
                : "network".equals(p) ? "인터넷 연결을 기다리는 중이에요. 연결되면 최신 위치를 보내요."
                : motion.mode() == MotionRule.Mode.MOVING ? "움직이는 중: 3분마다 위치를 보내요. 화면이 꺼져 있어도 계속 보내요."
                : "머무는 중: 배터리를 아끼려고 10분마다 위치를 보내요. 막 출발했다면 최대 10분쯤 늦게 반영될 수 있어요.";
        return approximate ? text + " (대략적 위치)" : text;
    }

    private Notification notification() {
        Intent open = new Intent(this, MainActivity.class).setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent openPi = PendingIntent.getActivity(this, 1, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Intent stop = new Intent(this, LocationShareService.class).setAction(ACTION_STOP);
        PendingIntent stopPi = PendingIntent.getService(this, 2, stop, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        NotificationCompat.Builder b = new NotificationCompat.Builder(this, CHANNEL)
                .setSmallIcon(R.mipmap.ic_launcher)
                .setContentTitle("가족에게 위치 공유 중")
                .setContentText(statusText())
                .setStyle(new NotificationCompat.BigTextStyle().bigText(statusText()))
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setCategory(NotificationCompat.CATEGORY_SERVICE)
                .setContentIntent(openPi)
                .addAction(0, "공유 끄기", stopPi);
        if (ShareState.lastSentAt > 0) b.setWhen(ShareState.lastSentAt).setShowWhen(true).setSubText("마지막 전송");
        else b.setShowWhen(false);
        return b.build();
    }

    private void updateNotification() {
        if (!started) return;
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.notify(NOTIFICATION_ID, notification());
    }

    static void notifyEnded(Context c, String text) {
        if (Build.VERSION.SDK_INT >= 33 && !granted(c, Manifest.permission.POST_NOTIFICATIONS)) return;
        createChannel(c);
        Intent open = new Intent(c, MainActivity.class);
        PendingIntent pi = PendingIntent.getActivity(c, 3, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification n = new NotificationCompat.Builder(c, CHANNEL)
                .setSmallIcon(R.mipmap.ic_launcher)
                .setContentTitle("가족 위치 공유를 멈췄어요")
                .setContentText(text)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(text))
                .setAutoCancel(true)
                .setContentIntent(pi)
                .build();
        c.getSystemService(NotificationManager.class).notify(ENDED_ID, n);
    }
}
