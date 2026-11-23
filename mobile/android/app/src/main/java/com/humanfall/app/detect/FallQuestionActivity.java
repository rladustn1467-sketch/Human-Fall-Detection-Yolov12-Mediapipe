package com.humanfall.app.detect;

import android.app.Activity;
import android.app.Notification;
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
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import androidx.core.app.NotificationCompat;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;
import com.humanfall.app.R;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;

/**
 * Injury questions on the detector phone right after it detected a fall (2-2단계, server injury.py).
 *
 * - Opened by a full-screen notification (works with the screen off or locked, when the phone allows full-screen
 *   notifications) and, when this app is on screen, directly. Without that permission Android shows only the
 *   notification: it carries 네·아니요·모르겠어요 buttons for the yes/no questions (FallAnswerReceiver, 결정 17), and the
 *   own phone also asks after 30 s.
 * - Only this small screen is shown over the lock screen (showWhenLocked); the app itself stays locked. It never shows
 *   names, medicines, conditions or anything about the family.
 * - Buttons only (voice comes later). Stops when the person answered '괜찮아요' on their own phone, on a warning answer,
 *   or when the questions or the incident ended. An answer that cannot be sent is kept and sent again with the time it
 *   was given. Nothing here contacts 119.
 */
public class FallQuestionActivity extends Activity {
    static final String TAG = "FallQuestion";
    static final String EXTRA_INCIDENT = "incident_id";
    static final String CHANNEL = "fall_question";
    static final int NOTIFICATION_ID = 51;
    private static final long POLL_MS = 3000;
    private static final long CLOSE_AFTER_MS = 6000;

    // 질문 문구 (웹앱 emergency.js 와 같음, 진단이 아닌 참고용)
    static final Map<String, String> Q = new LinkedHashMap<>();
    static {
        Q.put("breath", "숨쉬기 힘들거나 가슴이 아프세요?");
        Q.put("head", "넘어질 때 머리를 부딪히셨어요?");
        Q.put("spine", "목·허리·엉덩이(고관절)가 많이 아프세요?");
        Q.put("bleed", "피가 많이 나세요?");
        Q.put("weak", "팔이나 다리에 힘이 빠지거나 저린 곳이 있으세요?");
        Q.put("dizzy", "어지러우세요?");
        Q.put("nausea", "속이 메스꺼우세요?");
        Q.put("vomit", "토하셨어요?");
        Q.put("pain", "아픈 곳이 있나요?");
        Q.put("getup", "혼자 일어날 수 있을 것 같으세요?");
    }
    static final String[][] PAIN_SITES = {{"head", "머리"}, {"neck_back", "목·허리"}, {"hip_leg", "엉덩이·다리"}, {"arm", "팔"}};

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private DeviceLink link;
    private String incidentId;
    private String current;          // 지금 보이는 질문
    private boolean finished;
    private final List<String[]> pending = new ArrayList<>();   // 보내지 못한 답: {item, answer, uid, at}
    private final Map<String, String> pain = new LinkedHashMap<>();
    private TextView title, question, status;
    private LinearLayout buttons;

    private final Runnable poll = new Runnable() {
        @Override
        public void run() {
            refresh();
            if (!finished) main.postDelayed(this, POLL_MS);
        }
    };

    /** Called by the detection service right after a fall was sent (only for a spare detector phone, not '이 휴대폰'). */
    static void open(Context context, String incidentId) {
        post(context, incidentId, "낙상이 감지됐어요 · " + Q.get("breath"), "아래 버튼으로 답하거나, 눌러서 질문 화면을 열어 주세요", "breath", true);
        try {
            context.startActivity(screenIntent(context, incidentId));   // 앱 화면이 보이고 있으면 바로 열림 (안 보이면 안드로이드가 막고 위 알림이 대신 함)
        } catch (RuntimeException e) {
            Log.w(TAG, "질문 화면을 바로 열지 못함 (알림으로 대신)", e);
        }
    }

    // ---- 알림 (전체 화면 알림, 권한이 없을 때는 버튼 달린 알림: 결정 17) ----
    /** 알림 버튼으로 물을 수 있는 네·아니요 질문 (아픈 곳·혼자 일어나기는 질문 화면에서) */
    static final java.util.Set<String> YES_NO = new java.util.HashSet<>(java.util.Arrays.asList(
            "breath", "head", "spine", "bleed", "weak", "dizzy", "nausea", "vomit"));

    private static Intent screenIntent(Context context, String incidentId) {
        return new Intent(context, FallQuestionActivity.class)
                .putExtra(EXTRA_INCIDENT, incidentId)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_NO_USER_ACTION);
    }

    /** 다음 네·아니요 질문을 버튼과 함께 (note: 질문 아래 한 줄) */
    static void notifyQuestion(Context context, String incidentId, String item, String note) {
        if (YES_NO.contains(item)) {
            post(context, incidentId, Q.get(item), note != null ? note : "아프거나 움직이기 어려우면 무리하게 일어나지 마세요", item, false);
        } else {
            post(context, incidentId, "남은 질문이 있어요", "눌러서 질문 화면에서 답해 주세요", null, false);
        }
    }

    /** 끝났거나 보내는 중: 버튼 없이 (done: 잠시 뒤 사라짐) */
    static void notifyStatus(Context context, String incidentId, String title, String text, boolean done) {
        post(context, incidentId, title, text, null, false);
        if (done) {
            new Handler(Looper.getMainLooper()).postDelayed(() -> cancelNotification(context), 15_000);
        }
    }

    /** 서버가 알려 준 상태({ask, next, reason, red})대로 알림을 바꿈 */
    static void notifyFromState(Context context, String incidentId, JSONObject st, String answered) {
        String reason = st.optString("reason", "");
        if (st.optBoolean("red") || "red".equals(reason)) {
            notifyStatus(context, incidentId, "움직이지 말고 기다리세요", "가족에게 알렸어요. 위험하면 119에 직접 전화하세요.", false);
        } else if ("own_phone".equals(reason)) {
            notifyStatus(context, incidentId, "본인 휴대폰에서 응답했어요", "남은 질문은 본인 휴대폰에서 이어서 해요.", true);
        } else if ("done".equals(reason)) {
            notifyStatus(context, incidentId, "확인을 마쳤어요", "이상이 생기면 바로 도움을 요청하세요.", true);
        } else if (st.optBoolean("ask") && !st.optString("next", "").isEmpty()) {
            notifyQuestion(context, incidentId, st.optString("next"), null);
        } else {
            notifyStatus(context, incidentId, "확인이 끝났어요", "", true);
        }
    }

    static void cancelNotification(Context context) {
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        if (nm != null) nm.cancel(NOTIFICATION_ID);
    }

    private static void post(Context context, String incidentId, String title, String text, String item, boolean fullScreen) {
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        if (nm == null || !nm.areNotificationsEnabled()) return;
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, "낙상 직후 부상 확인", NotificationManager.IMPORTANCE_HIGH);
            ch.setDescription("감지 폰이 낙상을 감지하면 화면에 부상 확인 질문을 띄워요");
            nm.createNotificationChannel(ch);
        }
        PendingIntent pi = PendingIntent.getActivity(context, incidentId.hashCode(), screenIntent(context, incidentId),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        NotificationCompat.Builder b = new NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.mipmap.ic_launcher)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(text))
                .setPriority(NotificationCompat.PRIORITY_MAX)
                .setCategory(NotificationCompat.CATEGORY_ALARM)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)   // 잠금 화면에도 (이름·건강 정보 없음)
                .setContentIntent(pi)
                .setOnlyAlertOnce(!fullScreen)
                .setTimeoutAfter(10 * 60_000);
        if (fullScreen) b.setFullScreenIntent(pi, true);
        if (item != null) {
            String[][] choices = {{"yes", "네"}, {"no", "아니요"}, {"unknown", "모르겠어요"}};
            for (int k = 0; k < choices.length; k++) {
                Intent a = new Intent(context, FallAnswerReceiver.class).setAction(FallAnswerReceiver.ACTION)
                        .putExtra(EXTRA_INCIDENT, incidentId)
                        .putExtra(FallAnswerReceiver.EXTRA_ITEM, item)
                        .putExtra(FallAnswerReceiver.EXTRA_ANSWER, choices[k][0]);
                PendingIntent ap = PendingIntent.getBroadcast(context, (incidentId + item).hashCode() * 4 + k, a,
                        PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
                b.addAction(0, choices[k][1], ap);   // 잠금을 풀지 않아도 눌림 (setAuthenticationRequired 기본 false)
            }
        }
        nm.notify(NOTIFICATION_ID, b.build());
    }

    /** Android 14+: whether this phone lets the app show full-screen notifications (needed over the lock screen). */
    static boolean canShowOverLock(Context context) {
        if (Build.VERSION.SDK_INT < 34) return true;
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        return nm != null && nm.canUseFullScreenIntent();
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
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        link = DetectorRuntime.link(this);
        incidentId = getIntent().getStringExtra(EXTRA_INCIDENT);
        setContentView(buildView());
        voice = new VoiceHelper(this);
        showWaiting("질문을 불러오는 중…");
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        String id = intent.getStringExtra(EXTRA_INCIDENT);
        if (id != null && !id.equals(incidentId)) {
            incidentId = id;
            finished = false;
            current = null;
            pain.clear();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) nm.cancel(NOTIFICATION_ID);
        main.removeCallbacks(poll);
        main.post(poll);
        // 2026-11-23 점검: 화면이 잠깐 가려졌다 돌아오면 지금 질문을 다시 읽고 다시 들음 (전에는 음성이 멈춘 채로 남았음)
        if (current != null && !finished) {
            spoken = null;
            speakQuestion(current);
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        main.removeCallbacks(poll);
        voice.pause();       // 화면이 앞에 있을 때만 말하고 들음
        spoken = null;       // 다시 앞으로 오면 지금 질문을 다시 읽음
    }

    @Override
    protected void onDestroy() {
        io.shutdown();
        voice.release();
        super.onDestroy();
    }

    // ---- 화면 ----
    private View buildView() {
        ScrollView scroll = new ScrollView(this);
        GradientDrawable bg = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[]{0xFF2F8A91, 0xFF0F3F45});
        scroll.setBackground(bg);
        scroll.setFillViewport(true);
        ViewCompat.setOnApplyWindowInsetsListener(scroll, (v, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars());
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return WindowInsetsCompat.CONSUMED;
        });
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = DetectUi.dp(this, 22);
        root.setPadding(pad, pad, pad, pad);
        scroll.addView(root);
        title = DetectUi.text(this, 16, 0xFFD8F0F2, true);
        title.setText("부상 확인");
        root.addView(title);
        question = DetectUi.text(this, 30, 0xFFFFFFFF, true);
        question.setPadding(0, DetectUi.dp(this, 14), 0, DetectUi.dp(this, 10));
        question.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        root.addView(question);
        status = DetectUi.text(this, 16, 0xFFE6F4F5, false);
        root.addView(status);
        buttons = new LinearLayout(this);
        buttons.setOrientation(LinearLayout.VERTICAL);
        buttons.setPadding(0, DetectUi.dp(this, 18), 0, 0);
        root.addView(buttons);
        return scroll;
    }

    private Button big(String label, boolean primary) {
        Button b = DetectUi.button(this, label, false);
        b.setTextSize(22);
        b.setMinHeight(DetectUi.dp(this, 72));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, DetectUi.dp(this, 72));
        lp.topMargin = DetectUi.dp(this, 12);
        b.setLayoutParams(lp);
        if (primary) {
            GradientDrawable d = new GradientDrawable();
            d.setCornerRadius(DetectUi.dp(this, 14));
            d.setColor(0xFFFFFFFF);
            b.setBackground(d);
            b.setTextColor(0xFF1F6B45);
        }
        return b;
    }

    private void showWaiting(String text) {
        question.setText("");
        status.setText(text);
        buttons.removeAllViews();
    }

    private VoiceHelper voice;
    private String spoken;   // 이미 읽어 준 질문 (아픈 곳을 고를 때마다 다시 읽지 않게)

    /** '도와 주세요' 버튼과 음성 '도와줘' (6단계): 가족에게 알림. 119 에는 연락하지 않음 */
    private Button helpButton() {
        Button b = big("도와 주세요 (가족에게 알리기)", false);
        b.setOnClickListener(v -> help());
        return b;
    }

    private void help() {
        showWaiting("가족에게 알리는 중…");
        io.execute(() -> {
            try {
                link.injuryHelp(incidentId);
                main.post(() -> showEnd("가족에게 알렸어요", "움직이지 말고 기다리세요. 위급하면 119에 직접 전화하세요.", true));
            } catch (Exception e) {
                Log.w(TAG, "도움 요청을 보내지 못함", e);
                main.post(() -> {
                    status.setText("보내지 못했어요. 인터넷 연결을 확인하고 다시 눌러 주세요.");
                    buttons.removeAllViews();
                    buttons.addView(helpButton());
                });
            }
        });
    }

    private void speakQuestion(String item) {
        if (item.equals(spoken)) return;
        spoken = item;
        if ("pain".equals(item)) {
            voice.ask(Q.get(item) + " 화면에서 아픈 곳을 눌러 주세요.", false, null);
        } else {
            voice.ask((Q.containsKey(item) ? Q.get(item) : item) + " 네, 아니요, 모르겠어요로 답해 주세요.", true, w -> {
                if ("help".equals(w)) help();
                else send(item, w);
            });
        }
    }

    private void showQuestion(String item) {
        if (item.equals(current) && buttons.getChildCount() > 0 && !"pain".equals(item)) return;
        speakQuestion(item);
        current = item;
        question.setText(Q.containsKey(item) ? Q.get(item) : item);
        status.setText(("getup".equals(item) ? "억지로 일어나지 마세요. 어렵다면 '아니요'를 눌러 주세요.\n" : "")
                + "아프거나 움직이기 어려우면 무리하게 일어나지 마세요.");
        buttons.removeAllViews();
        if ("pain".equals(item)) {
            for (String[] site : PAIN_SITES) {
                LinearLayout row = new LinearLayout(this);
                row.setOrientation(LinearLayout.HORIZONTAL);
                TextView name = DetectUi.text(this, 20, 0xFFFFFFFF, true);
                name.setText(site[1]);
                row.addView(name, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
                for (String[] lv : new String[][]{{"little", "조금"}, {"much", "많이"}}) {
                    boolean on = lv[0].equals(pain.get(site[0]));
                    Button b = big(lv[1], on);
                    LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(DetectUi.dp(this, 96), DetectUi.dp(this, 60));
                    lp.leftMargin = DetectUi.dp(this, 8);
                    b.setLayoutParams(lp);
                    b.setOnClickListener(v -> {
                        if (lv[0].equals(pain.get(site[0]))) pain.remove(site[0]);
                        else pain.put(site[0], lv[0]);
                        showQuestion("pain");
                    });
                    row.addView(b);
                }
                LinearLayout.LayoutParams rp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
                rp.topMargin = DetectUi.dp(this, 10);
                buttons.addView(row, rp);
            }
            Button next = big("다음", true);
            next.setOnClickListener(v -> {
                if (pain.isEmpty()) {
                    status.setText("아픈 곳을 고르거나 '아픈 곳 없어요'를 눌러 주세요.");
                    return;
                }
                StringBuilder sb = new StringBuilder();
                for (Map.Entry<String, String> e : pain.entrySet()) {
                    if (sb.length() > 0) sb.append(',');
                    sb.append(e.getKey()).append(':').append(e.getValue());
                }
                send("pain", sb.toString());
            });
            buttons.addView(next);
            Button none = big("아픈 곳 없어요", false);
            none.setOnClickListener(v -> send("pain", "none"));
            buttons.addView(none);
            buttons.addView(helpButton());
            return;
        }
        String[][] choices = {{"yes", "네"}, {"no", "아니요"}, {"unknown", "모르겠어요"}};
        for (String[] c : choices) {
            Button b = big(c[1], false);
            b.setOnClickListener(v -> send(item, c[0]));
            buttons.addView(b);
        }
        buttons.addView(helpButton());
    }

    private void showEnd(String head, String body, boolean red) {
        finished = true;
        current = null;
        voice.say(head + ". " + body);
        question.setText(head);
        status.setText(body);
        buttons.removeAllViews();
        if (red) {
            title.setText("부상 확인 · 가족에게 알렸어요");
            // 화면은 그대로 두되, 2분 뒤에는 화면 켜 둠을 풀어 잠금 화면 위에서 계속 켜져 있지 않게
            main.postDelayed(() -> getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON), 120_000);
        } else {
            main.postDelayed(this::finishAndLock, CLOSE_AFTER_MS);
        }
        Button close = big("닫기", false);
        close.setOnClickListener(v -> finishAndLock());
        buttons.addView(close);
    }

    private void finishAndLock() {
        if (isFinishing()) return;
        finish();   // 잠금 화면 위에서 열렸으면 잠금은 그대로 남음 (잠금을 풀지 않음)
    }

    // ---- 서버 ----
    private void send(String item, String answer) {
        String uid = UUID.randomUUID().toString().replace("-", "");
        synchronized (pending) {
            for (String[] p : pending) {
                if (p[0].equals(item)) return;   // 같은 질문에 버튼과 음성이 겹쳐도 한 번만
            }
            pending.add(new String[]{item, answer, uid, String.valueOf(System.currentTimeMillis())});
        }
        if ("pain".equals(item)) pain.clear();
        showWaiting("보내는 중…");
        io.execute(this::flushAndRefresh);
    }

    private void refresh() {
        if (incidentId == null) {
            showEnd("확인할 사고가 없어요", "", false);
            return;
        }
        if (busy.get()) return;   // 앞의 확인이 끝나지 않았으면 쌓지 않음 (인터넷이 끊겼을 때 요청이 쌓이지 않게)
        if (!io.isShutdown()) io.execute(this::flushAndRefresh);
    }

    private final java.util.concurrent.atomic.AtomicBoolean busy = new java.util.concurrent.atomic.AtomicBoolean();

    /** Background: send kept answers in order, then ask the server what to show. */
    private void flushAndRefresh() {
        busy.set(true);
        try {
            while (true) {
                String[] p;
                synchronized (pending) {
                    if (pending.isEmpty()) break;
                    p = pending.get(0);
                }
                long age = System.currentTimeMillis() - Long.parseLong(p[3]);
                JSONObject r = link.injuryAnswer(incidentId, p[0], p[1], p[2], age > 2000 ? age : 0);
                synchronized (pending) {
                    pending.remove(0);
                }
                if (r.optBoolean("red")) {
                    main.post(() -> showEnd("움직이지 말고 기다리세요", "가족에게 알렸어요. 위험하면 119에 직접 전화하세요.", true));
                    return;
                }
            }
            JSONObject st = link.injuryState(incidentId);
            main.post(() -> show(st));
        } catch (DeviceLink.Revoked e) {
            main.post(() -> showEnd("이 휴대폰의 연결이 해제됐어요", "", false));
        } catch (Exception e) {
            Log.w(TAG, "부상 질문 서버 연결 실패 (다시 시도)", e);
            main.post(() -> {
                if (!finished) status.setText("인터넷 연결을 기다리는 중이에요. 답은 보관했다가 보내요.");
            });
        } finally {
            busy.set(false);
        }
    }

    private void show(JSONObject st) {
        if (finished) return;
        synchronized (pending) {
            if (!pending.isEmpty()) return;   // 답을 보내는 중에 온 예전 상태로 같은 질문을 다시 그리지 않음 (두 번 답하지 않게)
        }
        String reason = st.optString("reason", "");
        if (st.has("error")) {
            return;   // 409 등: 다음 확인에서 상태를 다시 받음
        }
        switch (reason) {
            case "own_phone":
                showEnd("본인 휴대폰에서 응답했어요", "남은 질문은 본인 휴대폰에서 이어서 해요.", false);
                return;
            case "red":
                showEnd("움직이지 말고 기다리세요", "가족에게 알렸어요. 위험하면 119에 직접 전화하세요.", true);
                return;
            case "done":
                showEnd("확인을 마쳤어요", "이상이 생기면 바로 도움을 요청하세요.", false);
                return;
            case "closed":
            case "none":
                showEnd("확인이 끝났어요", "", false);
                return;
            default:
                break;
        }
        String next = st.optString("next", "");
        if (st.optBoolean("ask") && !next.isEmpty()) showQuestion(next);
    }
}
