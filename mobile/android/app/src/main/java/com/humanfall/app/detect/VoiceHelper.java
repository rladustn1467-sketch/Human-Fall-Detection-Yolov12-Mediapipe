package com.humanfall.app.detect;

import android.Manifest;
import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.util.Log;
import androidx.core.content.ContextCompat;
import com.humanfall.app.BuildConfig;
import java.util.ArrayList;
import java.util.Locale;

/**
 * Voice on the detector phone's question screens (6단계, 사용자 결정 2026-11-20).
 *
 * - Reads the question aloud (Android text-to-speech, Korean). Without a Korean voice it stays silent.
 * - Listens only for 네 / 아니요 / 모르겠어요 / 도와줘, only with the phone's ON-DEVICE recognizer (the sound never
 *   leaves the phone; a phone without on-device Korean recognition only reads aloud), only while the question screen
 *   is in front (Android 14+ does not allow starting the microphone from the background), and only after the person
 *   allowed the microphone on the detector screen. No audio is kept.
 * - Not understood: asks once more, then stops listening for that question (the buttons always stay).
 * Debug builds only: a broadcast com.humanfall.app.TEST_HEARD (extra "text") stands in for the microphone in tests.
 */
final class VoiceHelper {
    static final String TAG = "Voice";
    static final String TEST_ACTION = "com.humanfall.app.TEST_HEARD";

    /** What was heard: "yes" / "no" / "unknown" / "help". */
    interface Listener {
        void heard(String word);
    }

    private final Activity activity;
    private TextToSpeech tts;
    private boolean ttsReady;
    private SpeechRecognizer recognizer;
    private Listener current;
    private boolean listenAfterSpeech;
    private int tries;
    private boolean active;
    private BroadcastReceiver testReceiver;

    VoiceHelper(Activity activity) {
        this.activity = activity;
        Log.i(TAG, "마이크 " + (micAllowed(activity) ? "허용" : "허용 안 됨") + ", 기기 안 인식 " + (onDevice(activity) ? "가능" : "불가 (읽어 주기만)"));
        tts = new TextToSpeech(activity, status -> {
            TextToSpeech engine = tts;
            if (status != TextToSpeech.SUCCESS || engine == null) {
                // 2026-11-23 점검: 읽어 주기 엔진이 없어도 듣기는 되게 (전에는 기다리기만 하고 듣지 않았음)
                Log.w(TAG, "읽어 주기 엔진을 쓸 수 없음 (듣기만)");
                activity.runOnUiThread(() -> {
                    ttsInitDone = true;
                    String[] p = pending;
                    pending = null;
                    if (p != null) speak(p[0], p[1]);
                });
                return;
            }
            int r = engine.setLanguage(Locale.KOREAN);
            ttsReady = r != TextToSpeech.LANG_MISSING_DATA && r != TextToSpeech.LANG_NOT_SUPPORTED;
            ttsInitDone = true;
            Log.i(TAG, "읽어 주기 한국어 " + (ttsReady ? "사용 가능" : "없음 (소리 없이 버튼만)"));
            engine.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                @Override
                public void onStart(String id) {
                }

                @Override
                public void onDone(String id) {
                    Log.i(TAG, "읽기 끝: " + id);
                    activity.runOnUiThread(() -> afterSpeech());
                }

                @Override
                public void onError(String id) {
                    activity.runOnUiThread(() -> afterSpeech());
                }
            });
            // 엔진이 준비되기 전에 온 질문은 지금 읽음 (화면이 처음 뜰 때)
            activity.runOnUiThread(() -> {
                String[] p = pending;
                pending = null;
                if (p != null) speak(p[0], p[1]);
            });
        });
        if (BuildConfig.DEBUG) {
            testReceiver = new BroadcastReceiver() {
                @Override
                public void onReceive(Context c, Intent i) {
                    deliver(i.getStringExtra("text"));
                }
            };
            ContextCompat.registerReceiver(activity, testReceiver, new IntentFilter(TEST_ACTION), ContextCompat.RECEIVER_EXPORTED);
        }
    }

    /** Microphone allowed and the phone can recognise speech on the device (no sound sent anywhere). */
    static boolean canListen(Context c) {
        return micAllowed(c) && onDevice(c);
    }

    static boolean micAllowed(Context c) {
        return ContextCompat.checkSelfPermission(c, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
    }

    static boolean onDevice(Context c) {
        return Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(c);
    }

    /** Text heard -> yes / no / unknown / help, or null. Help first (a call for help must never read as an answer). */
    static String parse(String text) {
        if (text == null) return null;
        String t = text.replace(" ", "");
        if (t.isEmpty()) return null;
        // '도움 필요 없어요'는 아니요 (도움 요청으로 듣지 않음)
        if (t.contains("필요없") || t.contains("필요하지않") || t.contains("안필요")) return "no";
        if (t.contains("도와") || t.contains("살려") || t.contains("도움")) return "help";
        if (t.contains("몰라") || t.contains("모르") || t.contains("글쎄")) return "unknown";
        // '아니'가 어디 있든 아니요 ('어 아니요'를 네로 듣지 않게). '어'는 '어지러워요'와 헷갈려 네로 보지 않음
        if (t.contains("아니") || t.contains("아뇨") || t.startsWith("안") || t.equals("노") || t.contains("없어")) return "no";
        if (t.startsWith("네") || t.startsWith("예") || t.startsWith("응") || t.startsWith("그래") || t.startsWith("맞아")) return "yes";
        return null;
    }

    /** Read the text aloud; then, when listen is true and possible, listen for an answer for this listener. */
    void ask(String text, boolean listen, Listener listener) {
        stopListening();
        current = listener;
        listenAfterSpeech = listen;
        tries = 0;
        active = true;
        speak(text, "q");
    }

    /** Read aloud only (end screens). */
    void say(String text) {
        stopListening();
        current = null;
        listenAfterSpeech = false;
        speak(text, "say");
    }

    private boolean ttsInitDone;
    private String[] pending;   // 엔진 준비 전에 온 {글, id}

    private void speak(String text, String id) {
        if (!ttsInitDone) {
            pending = new String[]{text, id};   // 준비되면 읽고, 그 뒤에 들음
            return;
        }
        if (ttsReady && tts != null) {
            tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, id);
        } else {
            afterSpeech();
        }
    }

    private void afterSpeech() {
        if (!active || !listenAfterSpeech || current == null) return;
        if (!canListen(activity)) return;
        listen();
    }

    private void listen() {
        try {
            if (recognizer == null) {
                recognizer = SpeechRecognizer.createOnDeviceSpeechRecognizer(activity);
                recognizer.setRecognitionListener(new Rl());
            }
            Intent i = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                    .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ko-KR")
                    .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
                    .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3);
            recognizer.startListening(i);
            Log.i(TAG, "듣는 중 (기기 안 인식)");
        } catch (RuntimeException e) {
            Log.w(TAG, "듣기를 시작하지 못함 (버튼만)", e);
        }
    }

    private void deliver(String text) {
        String word = parse(text);
        Log.i(TAG, "들음: " + (word == null ? "알아듣지 못함" : word));
        Listener l = current;
        if (word != null && l != null) {
            current = null;
            stopListening();
            l.heard(word);
        } else if (word == null && l != null) {
            retry();
        }
    }

    private void retry() {
        if (++tries >= 2) {
            Log.i(TAG, "두 번 알아듣지 못해 버튼으로");
            current = null;   // 이 질문은 더 듣지 않음 (버튼은 그대로)
            stopListening();
            return;
        }
        listenAfterSpeech = true;
        speak("잘 못 알아들었어요. 한 번 더 말씀해 주세요.", "again");
    }

    private void stopListening() {
        if (recognizer != null) {
            try {
                recognizer.cancel();
            } catch (RuntimeException ignored) {
                // 이미 멈춤
            }
        }
    }

    /** Screen no longer in front: stop speaking and listening (the microphone is only used in front). */
    void pause() {
        active = false;
        stopListening();
        if (tts != null) tts.stop();
    }

    void release() {
        pause();
        if (recognizer != null) recognizer.destroy();
        recognizer = null;
        if (tts != null) tts.shutdown();
        tts = null;
        if (testReceiver != null) {
            try {
                activity.unregisterReceiver(testReceiver);
            } catch (RuntimeException ignored) {
                // 이미 해제
            }
        }
    }

    private class Rl implements RecognitionListener {
        @Override
        public void onResults(Bundle results) {
            ArrayList<String> list = results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
            String hit = null;
            if (list != null) {
                for (String s : list) {
                    if (parse(s) != null) {
                        hit = s;
                        break;
                    }
                }
            }
            deliver(hit);
        }

        @Override
        public void onError(int error) {
            Log.i(TAG, "인식 오류 " + error);
            if (error == SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED || error == SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE
                    || error == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS) {
                current = null;   // 이 폰에서는 한국어로 들을 수 없음: 버튼만
                return;
            }
            if (current != null) retry();
        }

        @Override
        public void onReadyForSpeech(Bundle params) {
        }

        @Override
        public void onBeginningOfSpeech() {
        }

        @Override
        public void onRmsChanged(float rmsdB) {
        }

        @Override
        public void onBufferReceived(byte[] buffer) {
        }

        @Override
        public void onEndOfSpeech() {
        }

        @Override
        public void onPartialResults(Bundle partialResults) {
        }

        @Override
        public void onEvent(int eventType, Bundle params) {
        }
    }
}
