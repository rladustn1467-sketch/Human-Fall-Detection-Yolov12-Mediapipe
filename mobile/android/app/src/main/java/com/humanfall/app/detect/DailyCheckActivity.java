package com.humanfall.app.detect;

import android.app.Activity;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import androidx.core.app.NotificationCompat;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;
import com.humanfall.app.R;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 하루 첫 모습 확인 (9단계, 서버 daily_check.py): "잘 지내세요?" on the detection phone when nobody was seen by the
 * home's deadline (the status signal answer dailyAsk).
 *
 * - Opened by a full-screen notification (screen off or locked, when the phone allows it) and directly when the app
 *   is on screen. Over the lock screen only this screen is shown; it shows no name and nothing about the family.
 * - One big button "네, 괜찮아요", and the voice: it reads the question and listens for 네 (VoiceHelper). It asks
 *   again every ASK_EVERY_MS, ASK_TIMES times in all, then stays quietly on screen.
 * - Closes by itself when the server no longer asks (a person was seen, answered elsewhere, or the family checked).
 * Nothing here contacts 119.
 */
public class DailyCheckActivity extends Activity {
    static final String TAG = "DailyCheck";
    static final String CHANNEL = "daily_check";
    static final int NOTIFICATION_ID = 61;
    static final long ASK_EVERY_MS = 5 * 60_000L;
    static final int ASK_TIMES = 3;
    private static final long POLL_MS = 2000;
    static final String QUESTION = "잘 지내세요? 괜찮으시면 '네'라고 말하거나 아래 버튼을 눌러 주세요.";

    /** Set by the detection service from each status signal: the server still asks. */
    static volatile boolean wanted;

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private DeviceLink link;
    private VoiceHelper voice;
    private TextView status;
    private Button ok;
    private int asked;
    private boolean done;

    private final Runnable poll = new Runnable() {
        @Override
        public void run() {
            if (!wanted && !done) {
                finishQuietly();
                return;
            }
            if (!done) main.postDelayed(this, POLL_MS);
        }
    };
    private final Runnable askAgain = new Runnable() {
        @Override
        public void run() {
            if (done || asked >= ASK_TIMES) return;
            ask();
            main.postDelayed(this, ASK_EVERY_MS);
        }
    };

    /** Called by the detection service when the server starts asking (once per day). */
    static void open(Context context) {
        wanted = true;
        post(context);
        try {
            context.startActivity(screenIntent(context));   // 앱 화면이 보이고 있으면 바로 열림 (안 보이면 위 알림이 대신)
        } catch (RuntimeException e) {
            Log.w(TAG, "안부 화면을 바로 열지 못함 (알림으로 대신)", e);
        }
    }

    static void cancel(Context context) {
        wanted = false;
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        if (nm != null) nm.cancel(NOTIFICATION_ID);
    }

    private static Intent screenIntent(Context context) {
        return new Intent(context, DailyCheckActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_NO_USER_ACTION);
    }

    private static void post(Context context) {
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        if (nm == null || !nm.areNotificationsEnabled()) return;
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, "하루 안부 확인", NotificationManager.IMPORTANCE_HIGH);
            ch.setDescription("정한 시각까지 모습이 보이지 않으면 감지 폰 화면에 '잘 지내세요?'를 띄워요");
            nm.createNotificationChannel(ch);
        }
        PendingIntent pi = PendingIntent.getActivity(context, 61, screenIntent(context),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        NotificationCompat.Builder b = new NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.mipmap.ic_launcher)
                .setContentTitle("잘 지내세요?")
                .setContentText("괜찮으시면 눌러서 '네, 괜찮아요'를 눌러 주세요")
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setCategory(NotificationCompat.CATEGORY_REMINDER)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)   // 이름·건강 정보 없음
                .setContentIntent(pi)
                .setFullScreenIntent(pi, true)
                .setTimeoutAfter(2 * 3600_000L);
        nm.notify(NOTIFICATION_ID, b.build());
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (Build.VERSION.SDK_INT >= 27) {
            setShowWhenLocked(true);
            setTurnScreenOn(true);
        } else {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON);
        }
        link = DetectorRuntime.link(this);
        setContentView(buildView());
        voice = new VoiceHelper(this);
    }

    @Override
    protected void onResume() {
        super.onResume();
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) nm.cancel(NOTIFICATION_ID);
        main.removeCallbacks(poll);
        main.post(poll);
        if (!done) {
            main.removeCallbacks(askAgain);
            if (asked < ASK_TIMES) main.post(askAgain);   // 화면이 다시 앞에 오면 다시 묻기 (남은 횟수만큼)
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        main.removeCallbacks(poll);
        main.removeCallbacks(askAgain);
        voice.pause();
    }

    @Override
    protected void onDestroy() {
        io.shutdown();
        voice.release();
        super.onDestroy();
    }

    private View buildView() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER_VERTICAL);
        root.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[]{0xFF3E8F6A, 0xFF184A36}));
        int pad = DetectUi.dp(this, 26);
        ViewCompat.setOnApplyWindowInsetsListener(root, (v, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars());
            v.setPadding(pad + bars.left, pad + bars.top, pad + bars.right, pad + bars.bottom);
            return WindowInsetsCompat.CONSUMED;
        });
        TextView label = DetectUi.text(this, 16, 0xFFD9F2E6, true);
        label.setText("하루 안부 확인");
        root.addView(label);
        TextView q = DetectUi.text(this, 34, 0xFFFFFFFF, true);
        q.setText("잘 지내세요?");
        q.setPadding(0, DetectUi.dp(this, 12), 0, DetectUi.dp(this, 8));
        root.addView(q);
        status = DetectUi.text(this, 18, 0xFFEAF6EF, false);
        status.setText("오늘 아직 모습이 보이지 않았어요. 괜찮으시면 '네'라고 말하거나 아래 버튼을 눌러 주세요.");
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        root.addView(status);
        ok = DetectUi.button(this, "네, 괜찮아요", false);
        ok.setTextSize(26);
        GradientDrawable d = new GradientDrawable();
        d.setCornerRadius(DetectUi.dp(this, 16));
        d.setColor(0xFFFFFFFF);
        ok.setBackground(d);
        ok.setTextColor(0xFF1F6B45);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, DetectUi.dp(this, 96));
        lp.topMargin = DetectUi.dp(this, 28);
        ok.setLayoutParams(lp);
        ok.setOnClickListener(v -> answer());
        root.addView(ok);
        return root;
    }

    private void ask() {
        asked++;
        voice.ask(QUESTION, true, word -> {
            if ("yes".equals(word)) answer();
        });
    }

    private void answer() {
        if (done) return;
        done = true;
        main.removeCallbacks(askAgain);
        voice.pause();
        ok.setEnabled(false);
        status.setText("보내는 중…");
        io.execute(() -> {
            boolean sent;
            try {
                link.dailyAnswer();
                sent = true;
            } catch (Exception e) {
                Log.w(TAG, "안부 답을 보내지 못함", e);
                sent = false;
            }
            boolean ok2 = sent;
            main.post(() -> {
                if (ok2) {
                    wanted = false;
                    status.setText("고마워요. 가족에게 괜찮다고 전할게요.");
                    voice.say("고마워요. 좋은 하루 보내세요.");
                    main.postDelayed(this::finishQuietly, 5000);
                } else {
                    done = false;
                    ok.setEnabled(true);
                    status.setText("보내지 못했어요. 인터넷 연결을 확인하고 다시 눌러 주세요.");
                }
            });
        });
    }

    private void finishQuietly() {
        done = true;
        main.removeCallbacks(askAgain);
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) nm.cancel(NOTIFICATION_ID);
        finish();
    }
}
