package com.humanfall.app.detect;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;
import java.util.UUID;
import org.json.JSONObject;

/**
 * Answer buttons on the injury-question notification (2-2단계, 확정된 결정 17). Used when the phone does not allow
 * full-screen notifications (the question screen cannot open over the lock screen) or when a heads-up notification
 * is shown instead of the screen. The buttons work on the lock screen without unlocking. Each press sends one answer
 * and the notification then shows the next yes/no question, or how it ended. Pain sites and '혼자 일어날 수 있나요'
 * are not asked on the notification (tapping it opens the question screen). Nothing here contacts 119.
 */
public class FallAnswerReceiver extends BroadcastReceiver {
    static final String ACTION = "com.humanfall.app.FALL_ANSWER";
    static final String EXTRA_ITEM = "item";
    static final String EXTRA_ANSWER = "answer";

    @Override
    public void onReceive(Context context, Intent intent) {
        String incident = intent.getStringExtra(FallQuestionActivity.EXTRA_INCIDENT);
        String item = intent.getStringExtra(EXTRA_ITEM);
        String answer = intent.getStringExtra(EXTRA_ANSWER);
        if (incident == null || item == null || answer == null) return;
        Context app = context.getApplicationContext();
        PendingResult async = goAsync();
        FallQuestionActivity.notifyStatus(app, incident, "보내는 중…", "", false);
        new Thread(() -> {
            try {
                DeviceLink link = DetectorRuntime.link(app);
                JSONObject r = link.injuryAnswer(incident, item, answer, UUID.randomUUID().toString().replace("-", ""), 0);
                if (r.has("error")) r = link.injuryState(incident);   // 이미 끝났거나 본인 폰이 답함: 지금 상태로
                FallQuestionActivity.notifyFromState(app, incident, r, item);
            } catch (DeviceLink.Revoked e) {
                FallQuestionActivity.cancelNotification(app);
            } catch (Exception e) {
                Log.w(FallQuestionActivity.TAG, "알림 버튼 답을 보내지 못함", e);
                FallQuestionActivity.notifyQuestion(app, incident, item, "보내지 못했어요. 인터넷 연결을 확인하고 다시 눌러 주세요.");
            } finally {
                async.finish();
            }
        }, "fall-answer").start();
    }
}
