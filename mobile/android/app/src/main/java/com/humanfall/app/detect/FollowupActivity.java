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
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * The 24/48/72-hour check after a fall, answered on the spare detector phone (5-2단계, server followups.py).
 *
 * For a person who was out (their phone cannot reach the server over LTE in this prototype) and answers at home
 * (결정 4). The server says through the status signal when a check is due; this phone then shows a notification and a
 * button on the detector screen. Only the questions are shown, never names, medicines or family information; a check
 * whose person is not known yet ("누가 넘어졌나요?") is left to the family's phones. Buttons only. Nothing here
 * contacts 119.
 */
public class FollowupActivity extends Activity {
    static final String TAG = "Followup";
    static final String EXTRA_INCIDENT = "incident_id";
    static final String CHANNEL = "fall_followup";
    static final int NOTIFICATION_ID = 52;

    // 위험 신호 (질병관리청·서울아산병원·서울대병원 근거, 웹 followup.js 와 같은 문구)
    static final Map<String, String> RED = new LinkedHashMap<>();
    static {
        RED.put("headache_worse", "머리가 점점 더 아파지나요?");
        RED.put("vomit", "토한 적이 있나요?");
        RED.put("nausea", "속이 계속 메슥거리나요?");
        RED.put("drowsy", "자꾸 잠이 오거나, 깨우기 힘들다는 말을 들었나요?");
        RED.put("confused", "말이 어눌해지거나 헷갈리거나, 평소와 다르게 행동한다는 말을 들었나요?");
        RED.put("weak_side", "한쪽 팔이나 다리에 힘이 빠지거나 저린가요?");
        RED.put("seizure", "몸이 떨리며 경련(발작)이 있었나요?");
        RED.put("vision", "물체가 두 개로 보이거나, 잘 안 보이거나, 잘 안 들리나요?");
        RED.put("leg", "다리에 힘을 주고 서기 어렵거나, 한쪽 다리가 짧아 보이거나 바깥으로 돌아가 있나요?");
        RED.put("urine", "소변 색이 콜라처럼 진한 갈색인가요?");
    }
    static final String[][] SITES = {{"head", "머리"}, {"neck_back", "목·허리"}, {"hip_leg", "엉덩이·다리"}, {"arm", "팔"}};
    static final Map<String, String> SITE = new LinkedHashMap<>();
    static {
        for (String[] s : SITES) SITE.put(s[0], s[1]);
    }

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private DeviceLink link;
    private String incidentId;
    private long followupId;
    private JSONObject questions;
    private final List<String> steps = new ArrayList<>();
    private int step;
    // 답
    private String head, daily, care, longLie;
    private final Set<String> red = new LinkedHashSet<>();
    private final Map<String, String> pain = new LinkedHashMap<>();
    private boolean noPain;
    private final Map<String, String> cmp = new LinkedHashMap<>();
    private String uid;
    private TextView title, question, status;
    private LinearLayout buttons;

    /** A check is due (status signal answer): a normal notification that opens this screen. */
    static void notifyDue(Context context, String incidentId, int phase) {
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        if (nm == null || !nm.areNotificationsEnabled()) return;
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, "낙상 뒤 확인", NotificationManager.IMPORTANCE_HIGH);
            ch.setDescription("낙상 24·48·72시간 뒤 확인 질문이 있으면 알려요");
            nm.createNotificationChannel(ch);
        }
        Intent i = new Intent(context, FollowupActivity.class).putExtra(EXTRA_INCIDENT, incidentId)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pi = PendingIntent.getActivity(context, incidentId.hashCode() + 7, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Notification n = new NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.mipmap.ic_launcher)
                .setContentTitle("낙상 뒤 확인 시간이에요")
                .setContentText((phase == 99 ? "한 번 더 확인" : phase + "시간 확인") + " · 눌러서 몇 가지만 답해 주세요")
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)   // 잠금 화면에도 (이름·건강 정보 없음)
                .setContentIntent(pi)
                .setAutoCancel(true)
                .build();
        nm.notify(NOTIFICATION_ID, n);
    }

    static void cancelNotification(Context context) {
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        if (nm != null) nm.cancel(NOTIFICATION_ID);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        link = DetectorRuntime.link(this);
        incidentId = getIntent().getStringExtra(EXTRA_INCIDENT);
        setContentView(buildView());
        voice = new VoiceHelper(this);
        showWaiting("질문을 불러오는 중…");
        cancelNotification(this);
        load();
    }

    @Override
    protected void onPause() {
        super.onPause();
        voice.pause();       // 화면이 앞에 있을 때만 말하고 들음
        spokenStep = -1;
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (!steps.isEmpty() && step < steps.size() && buttons.getChildCount() > 0 && questions != null && !ended) speakStep();
    }

    @Override
    protected void onDestroy() {
        io.shutdown();
        voice.release();
        super.onDestroy();
    }

    private VoiceHelper voice;
    private int spokenStep = -1;
    private boolean ended;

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
                link.followupHelp(incidentId);
                main.post(() -> showEnd("가족에게 알렸어요", "혼자 움직이지 말고 기다리세요. 위급하면 119에 직접 전화하세요."));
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

    /** 이 단계 질문을 한 번 읽어 줌. 네·아니요로 답하는 질문(머리 부딪힘, 평소 생활)만 음성으로 들음 */
    private void speakStep() {
        if (spokenStep == step) return;
        spokenStep = step;
        String st = steps.get(step);
        String q = question.getText().toString();
        VoiceHelper.Listener onWord = null;
        if (st.equals("head")) {
            onWord = w -> {
                if ("help".equals(w)) help();
                else {
                    head = w;
                    next();
                }
            };
        } else if (st.equals("longlie")) {
            onWord = w -> {
                if ("help".equals(w)) help();
                else {
                    longLie = w;
                    next();
                }
            };
        } else if (st.equals("daily")) {
            onWord = w -> {
                if ("help".equals(w)) help();
                else if (!"unknown".equals(w)) {
                    daily = w;
                    next();
                }
            };
        }
        if (onWord != null) voice.ask(q + (!st.equals("daily") ? " 네, 아니요, 모르겠어요로 답해 주세요." : " 네, 아니요로 답해 주세요."), true, onWord);
        else voice.ask(q + " 화면에서 골라 주세요.", false, null);
    }

    // ---- 화면 ----
    private View buildView() {
        ScrollView scroll = new ScrollView(this);
        scroll.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[]{0xFF2F8A91, 0xFF0F3F45}));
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
        title.setText("낙상 뒤 확인");
        root.addView(title);
        question = DetectUi.text(this, 26, 0xFFFFFFFF, true);
        question.setPadding(0, DetectUi.dp(this, 14), 0, DetectUi.dp(this, 10));
        question.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        root.addView(question);
        status = DetectUi.text(this, 16, 0xFFE6F4F5, false);
        root.addView(status);
        buttons = new LinearLayout(this);
        buttons.setOrientation(LinearLayout.VERTICAL);
        buttons.setPadding(0, DetectUi.dp(this, 16), 0, 0);
        root.addView(buttons);
        return scroll;
    }

    private Button big(String label, boolean on) {
        Button b = DetectUi.button(this, label, false);
        b.setTextSize(20);
        b.setAllCaps(false);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = DetectUi.dp(this, 10);
        b.setLayoutParams(lp);
        b.setMinHeight(DetectUi.dp(this, 64));
        if (on) {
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

    private void showEnd(String head, String body) {
        ended = true;
        voice.say(head + ". " + body);
        question.setText(head);
        status.setText(body);
        buttons.removeAllViews();
        Button close = big("닫기", false);
        close.setOnClickListener(v -> finish());
        buttons.addView(close);
    }

    private void choices(String[][] options, String current, java.util.function.Consumer<String> pick) {
        for (String[] o : options) {
            Button b = big(o[1], o[0].equals(current));
            b.setOnClickListener(v -> pick.accept(o[0]));
            buttons.addView(b);
        }
    }

    /** 받침이 있으면 '이', 없으면 '가' (팔이, 머리가) */
    static String iGa(String word) {
        if (word == null || word.isEmpty()) return "가";
        char c = word.charAt(word.length() - 1);
        return c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28 != 0 ? "이" : "가";
    }

    private void back() {
        if (step > 0) {
            Button b = big("← 이전", false);
            b.setOnClickListener(v -> {
                step--;
                render();
            });
            buttons.addView(b);
        }
    }

    private void next() {
        if (step < steps.size() - 1) {
            step++;
            render();
        } else {
            send();
        }
    }

    private void render() {
        buttons.removeAllViews();
        String st = steps.get(step);
        status.setText((step + 1) + " / " + steps.size() + "   참고용 확인이에요. 위급하면 119에 직접 전화하세요.");
        switch (st) {
            case "head":
                question.setText("넘어질 때 머리를 부딪히셨나요?");
                choices(new String[][]{{"yes", "네"}, {"no", "아니요"}, {"unknown", "모르겠어요"}}, head, v -> {
                    head = v;
                    next();
                });
                break;
            case "longlie":
                question.setText("넘어진 뒤 혼자 일어나기까지 1시간 넘게 걸렸나요?");
                choices(new String[][]{{"yes", "네"}, {"no", "아니요"}, {"unknown", "모르겠어요"}}, longLie, v -> {
                    longLie = v;
                    next();
                });
                break;
            case "red":
                question.setText("지금 아래 중 해당하는 것이 있나요? 해당하는 것을 모두 누르세요.");
                for (Map.Entry<String, String> e : RED.entrySet()) {
                    boolean on = red.contains(e.getKey());
                    Button b = big((on ? "☑ " : "☐ ") + e.getValue(), on);
                    b.setTextSize(17);
                    b.setOnClickListener(v -> {
                        if (!red.remove(e.getKey())) red.add(e.getKey());
                        render();
                    });
                    buttons.addView(b);
                }
                Button none = big("없어요", false);
                none.setOnClickListener(v -> {
                    red.clear();
                    next();
                });
                buttons.addView(none);
                if (!red.isEmpty()) {
                    Button go = big("다음", true);
                    go.setOnClickListener(v -> next());
                    buttons.addView(go);
                }
                break;
            case "pain":
                question.setText("지금 아픈 곳이 있나요?");
                for (String[] s : SITES) {
                    LinearLayout row = new LinearLayout(this);
                    row.setOrientation(LinearLayout.HORIZONTAL);
                    TextView name = DetectUi.text(this, 18, 0xFFFFFFFF, true);
                    name.setText(s[1]);
                    row.addView(name, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
                    for (String[] lv : new String[][]{{"little", "조금"}, {"much", "많이"}}) {
                        Button b = big(lv[1], lv[0].equals(pain.get(s[0])));
                        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(DetectUi.dp(this, 92), DetectUi.dp(this, 56));
                        lp.leftMargin = DetectUi.dp(this, 8);
                        b.setLayoutParams(lp);
                        b.setOnClickListener(v -> {
                            if (lv[0].equals(pain.get(s[0]))) pain.remove(s[0]);
                            else pain.put(s[0], lv[0]);
                            noPain = false;
                            render();
                        });
                        row.addView(b);
                    }
                    LinearLayout.LayoutParams rp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
                    rp.topMargin = DetectUi.dp(this, 8);
                    buttons.addView(row, rp);
                }
                Button noneP = big("아픈 곳 없어요", false);
                noneP.setOnClickListener(v -> {
                    pain.clear();
                    noPain = true;
                    next();
                });
                buttons.addView(noneP);
                if (!pain.isEmpty()) {
                    Button go = big("다음", true);
                    go.setOnClickListener(v -> next());
                    buttons.addView(go);
                }
                break;
            default:
                if (st.startsWith("cmp:")) {
                    String site = st.substring(4);
                    String level = st.endsWith(":much") ? "많이" : "조금";
                    String siteKey = site.split(":")[0];
                    question.setText((questions.optString("compareWith").equals("fall") ? "낙상 당시 " : "지난 확인 때 ")
                            + SITE.get(siteKey) + iGa(SITE.get(siteKey)) + " " + level + " 아프다고 하셨어요. 지금은 어떤가요?");
                    choices(new String[][]{{"better", "좋아짐"}, {"same", "같음"}, {"worse", "나빠짐"}}, cmp.get(siteKey), v -> {
                        cmp.put(siteKey, v);
                        next();
                    });
                } else if (st.equals("daily")) {
                    question.setText("걷기·화장실·잠이 평소와 같나요?");
                    choices(new String[][]{{"yes", "네, 평소와 같아요"}, {"no", "아니요, 달라요"}}, daily, v -> {
                        daily = v;
                        next();
                    });
                } else if (st.equals("care")) {
                    question.setText("넘어진 뒤 진료를 받으셨나요?");
                    choices(new String[][]{{"er", "응급실"}, {"clinic", "병원·의원"}, {"not_yet", "아직"}}, care, v -> {
                        care = v;
                        next();
                    });
                }
        }
        buttons.addView(helpButton());
        back();
        speakStep();
    }

    // ---- 서버 ----
    private void load() {
        if (incidentId == null) {
            showEnd("확인할 것이 없어요", "");
            return;
        }
        io.execute(() -> {
            try {
                JSONObject st = link.followupState(incidentId);
                main.post(() -> start(st));
            } catch (DeviceLink.Revoked e) {
                main.post(() -> showEnd("이 휴대폰의 연결이 해제됐어요", ""));
            } catch (Exception e) {
                Log.w(TAG, "확인 질문을 불러오지 못함", e);
                main.post(() -> showEnd("질문을 불러오지 못했어요", "인터넷 연결을 확인하고 다시 열어 주세요."));
            }
        });
    }

    private void start(JSONObject st) {
        if (!st.optBoolean("ask")) {
            String reason = st.optString("reason", "");
            showEnd(reason.equals("who_unknown") ? "가족 휴대폰에서 답해 주세요" : "지금 답할 확인이 없어요",
                    reason.equals("who_unknown") ? "누가 넘어졌는지 먼저 정해야 해서 이 휴대폰에서는 답할 수 없어요." : "");
            return;
        }
        followupId = st.optLong("followupId");
        questions = st.optJSONObject("questions");
        if (questions == null) {
            showEnd("지금 답할 확인이 없어요", "");
            return;
        }
        int phase = st.optInt("phase");
        title.setText("낙상 뒤 확인 · " + (phase == 99 ? "한 번 더 확인" : phase + "시간 확인"));
        uid = UUID.randomUUID().toString().replace("-", "");
        steps.clear();
        if (questions.optBoolean("askHead")) steps.add("head");
        if (questions.optBoolean("askLongLie")) steps.add("longlie");
        steps.add("red");
        steps.add("pain");
        JSONArray c = questions.optJSONArray("compare");
        for (int i = 0; c != null && i < c.length(); i++) {
            JSONObject o = c.optJSONObject(i);
            steps.add("cmp:" + o.optString("site") + ":" + o.optString("level"));
        }
        steps.add("daily");
        steps.add("care");
        step = 0;
        render();
    }

    private void send() {
        showWaiting("보내는 중…");
        JSONObject answers = new JSONObject();
        try {
            if (head != null) answers.put("head", head);
            if (longLie != null) answers.put("longLie", longLie);
            answers.put("redFlags", new JSONArray(red));
            if (noPain || pain.isEmpty()) answers.put("pain", "none");
            else {
                StringBuilder sb = new StringBuilder();
                for (Map.Entry<String, String> e : pain.entrySet()) {
                    if (sb.length() > 0) sb.append(',');
                    sb.append(e.getKey()).append(':').append(e.getValue());
                }
                answers.put("pain", sb.toString());
            }
            answers.put("compare", new JSONObject(cmp));
            answers.put("daily", daily);
            answers.put("care", care);
        } catch (Exception e) {
            showEnd("답을 만들지 못했어요", "");
            return;
        }
        io.execute(() -> {
            try {
                JSONObject r = link.followupAnswer(incidentId, followupId, answers, uid);
                main.post(() -> result(r));
            } catch (DeviceLink.Revoked e) {
                main.post(() -> showEnd("이 휴대폰의 연결이 해제됐어요", ""));
            } catch (Exception e) {
                Log.w(TAG, "확인 답을 보내지 못함", e);
                main.post(() -> {
                    showEnd("보내지 못했어요", "인터넷 연결을 확인하고 다시 눌러 주세요.");
                    Button again = big("다시 보내기", true);
                    again.setOnClickListener(v -> send());   // 같은 uid 라 두 번 저장되지 않음
                    buttons.addView(again, 0);
                });
            }
        });
    }

    private void result(JSONObject r) {
        if (r.has("error")) {
            showEnd("이미 답했거나 지금 답할 수 없는 확인이에요", r.optString("message", ""));
            return;
        }
        switch (r.optString("result")) {
            case "now":
                showEnd("지금 바로 진료가 필요해요", "위험 신호가 있어요. 가족에게 알렸어요. 혼자 움직이지 말고, 위급하면 119에 직접 전화하세요.");
                break;
            case "today":
                showEnd("오늘 진료를 받아 보세요", "가족에게도 알렸어요.");
                break;
            default:
                showEnd("기록했어요", "이상이 생기면 바로 진료를 받으세요. 참고용 확인이며 진단이 아니에요.");
        }
    }
}
