package com.humanfall.app.detect;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * This phone's connection to the server as a detection device (same rules as the PC's pc/dashboard/device_link.py).
 *
 * The family member gets a 6-character pairing code in the app ('기기 추가' → 안 쓰는 휴대폰); it is entered once on
 * this phone and the server gives it its own device token, kept only in the app's private storage (never in Git,
 * never shown). With the token: a status signal every minute (camera working or not), falls with the silhouette
 * photo, and turning detection on/off. Detection is turned on/off only on this phone: the family app can not change
 * it (the server refuses), and this phone never follows the server's flag; it tells the server its own value.
 * If the family deletes the device in the app, the server answers 401: the token is dropped and a 'revoked' mark
 * is kept so nothing is sent until the phone is connected again.
 *
 * A fall that could not be sent (no network, server error) is kept in memory with the same event id and sent again
 * after the next successful status signal (the server makes one incident per event id), for up to 10 minutes.
 */
public final class DeviceLink {
    /** Where the token and connection info are kept (app-private SharedPreferences on the phone). */
    public interface Store {
        String get(String key);

        void putAll(Map<String, String> values);

        void clear();
    }

    /** Waits between retries (replaced in tests). */
    public interface Sleeper {
        void sleep(long millis) throws InterruptedException;
    }

    public static final class Revoked extends Exception {
        Revoked(String message) {
            super(message);
        }
    }

    public static final String APP_VERSION = "android-2c";
    public static final int DEFAULT_HEARTBEAT_SECONDS = 60;
    static final long[] RETRY_DELAYS_MS = {1000, 2000, 4000};   // PC 프로그램과 같은 재시도 간격
    static final long PENDING_MAX_AGE_MS = 10 * 60 * 1000;
    static final int PENDING_MAX = 5;
    static final int TIMEOUT_MS = 8000;

    /** 통신 오류의 종류만 기록 (주소·토큰·내용은 남기지 않음). 안드로이드에서는 logcat 의 DeviceLink 태그로 보임 */
    private static final java.util.logging.Logger LOG = java.util.logging.Logger.getLogger("DeviceLink");

    private static void logFailure(String what, Exception e) {
        Throwable root = e;
        while (root.getCause() != null && root.getCause() != root) root = root.getCause();
        LOG.warning(what + " 실패: " + e.getClass().getSimpleName() + (root != e ? " (원인: " + root.getClass().getSimpleName() + ")" : ""));
    }

    private final Store store;
    private Sleeper sleeper = Thread::sleep;
    private final List<Pending> pending = new ArrayList<>();

    public volatile boolean enabled = true;         // 이 기기에서 정한 감지 켜기/끄기 (기준. 서버 값은 따르지 않음)
    private volatile boolean syncToSend;            // 서버의 켜짐/꺼짐이 이 기기와 달라 다시 알려야 함
    public volatile long lastOkAt = 0;              // 서버와 마지막으로 통신에 성공한 시각 (ms)
    public volatile String lastError = null;        // 사람에게 보여 줄 마지막 통신 문제

    private static final class Pending {
        final String eventId;
        final byte[] jpeg;
        final long at;

        Pending(String eventId, byte[] jpeg, long at) {
            this.eventId = eventId;
            this.jpeg = jpeg;
            this.at = at;
        }
    }

    public DeviceLink(Store store) {
        this.store = store;
        String on = store.get("enabled");
        enabled = on == null || !on.equals("0");
        loadPending();
    }

    // ---- 보내지 못한 낙상: 앱 전용 저장소에도 둠 (앱이 꺼졌다 켜져도 남음) ----
    private void loadPending() {
        String saved = store.get("pending");
        if (saved == null || saved.isEmpty()) return;
        try {
            JSONArray a = new JSONArray(saved);
            for (int i = 0; i < a.length(); i++) {
                JSONObject o = a.getJSONObject(i);
                String photo = o.optString("jpeg", "");
                pending.add(new Pending(o.getString("eventId"), photo.isEmpty() ? null : unbase64(photo), o.getLong("at")));
            }
        } catch (JSONException | IllegalArgumentException e) {
            LOG.warning("보관한 낙상을 읽지 못함: " + e.getClass().getSimpleName());
            pending.clear();
        }
    }

    /** Call while holding this object's lock. */
    private void savePending() {
        JSONArray a = new JSONArray();
        try {
            for (Pending p : pending) {
                JSONObject o = new JSONObject();
                o.put("eventId", p.eventId);
                o.put("at", p.at);
                if (p.jpeg != null) o.put("jpeg", base64(p.jpeg));
                a.put(o);
            }
        } catch (JSONException e) {
            return;
        }
        Map<String, String> v = new HashMap<>();
        v.put("pending", a.toString());
        store.putAll(v);
    }

    void setSleeper(Sleeper sleeper) {
        this.sleeper = sleeper;
    }

    public synchronized boolean isPaired() {
        String t = store.get("token");
        return t != null && !t.isEmpty();
    }

    public synchronized boolean isRevoked() {
        return "1".equals(store.get("revoked"));
    }

    /**
     * Logout hold: the person who used this phone for detection ('이 휴대폰으로 감지하기') logged out. Detection stays
     * off on this phone, whatever the server flag says, until it is turned on again on this phone (setEnabled(true)).
     * The server is told 'off' (now, or with the next status signal when it could not be reached).
     */
    public synchronized boolean isHeld() {
        return "1".equals(store.get("hold"));
    }


    public synchronized String location() {
        return store.get("location");
    }

    public synchronized String deviceId() {
        return store.get("deviceId");
    }

    public synchronized String base() {
        return store.get("base");
    }

    synchronized int pendingCount() {
        return pending.size();
    }

    // ---- HTTP ----
    static final class Response {
        final int status;
        final JSONObject body;

        Response(int status, JSONObject body) {
            this.status = status;
            this.body = body;
        }

        String message(String fallback) {
            String m = body.optString("message", "");
            return m.isEmpty() ? fallback : m;
        }
    }

    static Response post(String base, String path, JSONObject body, String token) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(base + path).openConnection();
        try {
            c.setConnectTimeout(TIMEOUT_MS);
            c.setReadTimeout(TIMEOUT_MS);
            c.setRequestMethod("POST");
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json");
            if (token != null) c.setRequestProperty("Authorization", "Bearer " + token);
            byte[] data = body.toString().getBytes(StandardCharsets.UTF_8);
            try (OutputStream o = c.getOutputStream()) {
                o.write(data);
            }
            int status = c.getResponseCode();
            InputStream in = status >= 400 ? c.getErrorStream() : c.getInputStream();
            String text = "";
            if (in != null) {
                try (InputStream i = in; ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                    byte[] buf = new byte[4096];
                    int n;
                    while ((n = i.read(buf)) > 0) out.write(buf, 0, n);
                    text = out.toString("UTF-8");
                }
            }
            JSONObject json;
            try {
                json = text.trim().startsWith("{") ? new JSONObject(text) : new JSONObject();
            } catch (JSONException e) {
                json = new JSONObject();
            }
            return new Response(status, json);
        } finally {
            c.disconnect();
        }
    }

    private void markRevoked() {
        Map<String, String> v = new HashMap<>();
        v.put("revoked", "1");
        synchronized (this) {
            store.clear();          // 토큰은 지우고 '해제됨'만 남김
            store.putAll(v);
            pending.clear();
        }
        enabled = true;
        syncToSend = false;
        lastError = "앱의 기기 목록에서 이 기기가 삭제돼 연결이 해제됐어요";
    }

    // ---- 연결 · 해제 ----
    /** Sends the pairing code once. Returns null on success, else the message for the person. */
    public String pair(String base, String code) {
        return pair(base, code, false);
    }

    /** ownPhone: 'this phone' of the logged-in person, which the server removes when that person leaves the group. */
    public String pair(String base, String code, boolean ownPhone) {
        String c = code == null ? "" : code.replaceAll("\\s+", "").toUpperCase();
        if (c.isEmpty()) return "연결 코드를 입력해 주세요.";
        Response r;
        try {
            JSONObject body = new JSONObject();
            body.put("code", c);
            body.put("appVersion", APP_VERSION);
            if (ownPhone) body.put("mode", "self");
            r = post(base, "/api/v2/device/pair", body, null);
        } catch (IOException | JSONException e) {
            logFailure("연결 코드 전송", e);
            return "서버에 연결할 수 없어요. 네트워크를 확인해 주세요.";
        }
        String token = r.body.optString("deviceToken", "");
        if (r.status != 200 || token.isEmpty()) return r.message("연결하지 못했어요 (HTTP " + r.status + ").");
        Map<String, String> v = new HashMap<>();
        v.put("base", base);
        v.put("token", token);
        v.put("deviceId", r.body.optString("deviceId"));
        v.put("type", r.body.optString("type"));
        v.put("location", r.body.optString("location"));
        v.put("enabled", "1");
        synchronized (this) {
            store.clear();
            store.putAll(v);
            pending.clear();
        }
        enabled = true;
        syncToSend = false;
        lastError = null;
        lastOkAt = System.currentTimeMillis();
        return null;
    }

    /** Forget the connection on this phone only (the device stays in the app until deleted there). */
    public void forget() {
        synchronized (this) {
            store.clear();
            pending.clear();
        }
        enabled = true;
        syncToSend = false;
        lastError = null;
    }

    private synchronized String token() {
        return store.get("token");
    }

    private synchronized void remember(String key, String value) {
        Map<String, String> v = new HashMap<>();
        v.put(key, value);
        store.putAll(v);
    }

    /** 서버가 열린 사고 동안 자세 요약을 상태 신호에 붙여 달라고 함 (4단계). 자기 낙상을 보낸 직후에도 켬 */
    public volatile boolean reportPosture;
    /** 서버가 알려 준 지금 답할 낙상 뒤 확인 {incidentId, followupId, phase} (5-2단계). 없으면 null */
    public volatile JSONObject followupDue;
    /** 하루 첫 모습 확인 (9단계): 서버가 '잘 지내세요?'를 물어 달라고 함 (상태 신호 응답에만 있음) */
    public volatile boolean dailyAsk;

    private void applyAnswer(JSONObject body) {
        if (body.has("postureReport")) reportPosture = body.optBoolean("postureReport", false);
        if (body.has("postureReport")) followupDue = body.optJSONObject("followupDue");   // 상태 신호 응답에만 있음
        if (body.has("postureReport")) dailyAsk = body.optBoolean("dailyAsk", false);
        // 서버의 켜짐/꺼짐은 따르지 않음 (감지는 이 기기에서만 켜고 끔). 다르면 이 기기의 값을 서버에 다시 알림
        if (body.has("enabled") && body.optBoolean("enabled", true) != enabled) syncToSend = true;
        String loc = body.optString("location", "");
        if (!loc.isEmpty() && !loc.equals(location())) remember("location", loc);
        lastOkAt = System.currentTimeMillis();
        lastError = null;
    }

    /**
     * Logout / withdrawal on this phone: detection off here at once (held until turned on here again), and the
     * server is told. Returns true when the server also got 'off' (else it is sent with a later status signal).
     */
    public boolean holdForLogout() {
        remember("hold", "1");
        if (token() == null) {
            enabled = false;
            remember("enabled", "0");
            return false;
        }
        setEnabled(false);
        return !syncToSend && isPaired();
    }

    // ---- 상태 신호 · 켜기/끄기 ----
    /** Battery and heat sent with the status signal. battery -1 = unknown. */
    public static final class Health {
        public int battery = -1;
        public boolean charging, hot;
    }

    public int heartbeat(boolean cameraOk) {
        return heartbeat(cameraOk, null);
    }

    /** One status signal; never throws. Returns seconds until the next one. */
    public int heartbeat(boolean cameraOk, Health health) {
        return heartbeat(cameraOk, health, null);
    }

    /** posture: PostureWindow summary, only while an incident is open (null = not asked). */
    public int heartbeat(boolean cameraOk, Health health, JSONObject posture) {
        return heartbeat(cameraOk, health, posture, -1);
    }

    /** firstSeenAt: 하루 첫 모습 확인 — today's first sighting time (ms), -1 = not seen today. */
    public int heartbeat(boolean cameraOk, Health health, JSONObject posture, long firstSeenAt) {
        String token = token();
        if (token == null) return DEFAULT_HEARTBEAT_SECONDS;
        Response r;
        try {
            JSONObject body = new JSONObject();
            body.put("cameraOk", cameraOk);
            body.put("appVersion", APP_VERSION);
            if (health != null) {
                if (health.battery >= 0) body.put("batteryPercent", health.battery);
                body.put("charging", health.charging);
                body.put("hot", health.hot);
            }
            if (posture != null) body.put("posture", posture);
            if (firstSeenAt > 0) body.put("firstSeenAt", firstSeenAt);
            r = post(base(), "/api/v2/device/heartbeat", body, token);
        } catch (IOException | JSONException e) {
            logFailure("상태 신호", e);
            lastError = "서버에 연결할 수 없어요";
            return 10;   // 끊겼으면 조금 자주 다시 시도
        }
        if (r.status == 401) {
            markRevoked();
            return DEFAULT_HEARTBEAT_SECONDS;
        }
        if (r.status != 200) {
            lastError = r.message("서버 응답 오류 (HTTP " + r.status + ")");
            return 10;
        }
        applyAnswer(r.body);
        if (syncToSend) sendEnabled(enabled);   // 서버를 이 기기의 값에 맞춤
        flushPending();
        return r.body.optInt("heartbeatSeconds", DEFAULT_HEARTBEAT_SECONDS);
    }

    /**
     * Turn detection on/off on this phone (the only place it can be changed). Applied here at once; the server is told
     * now or with a later status signal. Returns null when the server got it too, else a message for the person.
     */
    public String setEnabled(boolean on) {
        if (token() == null) return "먼저 이 휴대폰을 연결해 주세요.";
        enabled = on;
        remember("enabled", on ? "1" : "0");
        if (on) remember("hold", "0");   // 이 휴대폰에서 직접 다시 켬 → 로그아웃 정지 풀림
        return sendEnabled(on);
    }

    /** Tell the server this phone's on/off. Returns null on success, else a message. */
    private String sendEnabled(boolean on) {
        String token = token();
        if (token == null) return "먼저 이 휴대폰을 연결해 주세요.";
        Response r;
        try {
            JSONObject body = new JSONObject();
            body.put("enabled", on);
            r = post(base(), "/api/v2/device/enabled", body, token);
        } catch (IOException | JSONException e) {
            logFailure("감지 켜기/끄기 전송", e);
            lastError = "서버에 연결할 수 없어요";
            syncToSend = true;
            return (on ? "감지를 켰어요" : "감지를 껐어요") + ". 서버에는 연결되면 알려요.";
        }
        if (r.status == 401) {
            markRevoked();
            return "앱의 기기 목록에서 이 기기가 삭제돼 연결이 해제됐어요. 다시 연결해 주세요.";
        }
        if (r.status != 200) {
            syncToSend = true;   // 이 기기에는 이미 적용됨, 서버에는 다음 상태 신호 때 다시
            lastError = r.message("서버 응답 오류 (HTTP " + r.status + ")");
            return (on ? "감지를 켰어요" : "감지를 껐어요") + ". 서버에는 연결되면 알려요.";
        }
        syncToSend = false;
        lastOkAt = System.currentTimeMillis();
        lastError = null;
        return null;
    }

    /** Withdrawal: remove this phone's device from the server (device token) and forget it here. Never throws. */
    public boolean unpairAndForget() {
        String token = token();
        boolean removed = false;
        if (token != null) {
            try {
                Response r = post(base(), "/api/v2/device/unpair", new JSONObject(), token);
                removed = r.status == 200 || r.status == 401;   // 401 = 이미 삭제됨
            } catch (IOException e) {
                logFailure("기기 삭제", e);
            }
        }
        forget();
        return removed;
    }

    private static final String B64_TEXT = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    private static final char[] B64 = B64_TEXT.toCharArray();

    /** Standard base64 (java.util.Base64 needs Android 8; this app also runs on Android 7). */
    static String base64(byte[] data) {
        StringBuilder sb = new StringBuilder((data.length + 2) / 3 * 4);
        for (int i = 0; i < data.length; i += 3) {
            int b0 = data[i] & 0xff;
            int b1 = i + 1 < data.length ? data[i + 1] & 0xff : 0;
            int b2 = i + 2 < data.length ? data[i + 2] & 0xff : 0;
            sb.append(B64[b0 >> 2]).append(B64[((b0 & 3) << 4) | (b1 >> 4)]);
            sb.append(i + 1 < data.length ? B64[((b1 & 15) << 2) | (b2 >> 6)] : '=');
            sb.append(i + 2 < data.length ? B64[b2 & 63] : '=');
        }
        return sb.toString();
    }

    /** Standard base64 back to bytes (android.util.Base64 is not available in JVM tests; java.util.Base64 needs API 26). */
    static byte[] unbase64(String text) {
        String t = text.replace("=", "");
        byte[] out = new byte[t.length() * 3 / 4];
        int buf = 0, bits = 0, n = 0;
        for (int i = 0; i < t.length(); i++) {
            int v = B64_TEXT.indexOf(t.charAt(i));
            if (v < 0) throw new IllegalArgumentException("not base64");
            buf = (buf << 6) | v;
            bits += 6;
            if (bits >= 8) {
                bits -= 8;
                out[n++] = (byte) (buf >> bits);
            }
        }
        return n == out.length ? out : java.util.Arrays.copyOf(out, n);
    }

    // ---- 낙상 직후 부상 질문 (2-2단계, 서버 injury.py) ----
    /** What the question screen shows for this incident: {ask, next, stop, reason}. */
    public JSONObject injuryState(String incidentId) throws Revoked, IOException {
        JSONObject body = new JSONObject();
        try {
            body.put("incident_id", incidentId);
        } catch (JSONException e) {
            throw new IOException(e);
        }
        return injuryCall("/api/v2/device/injury/state", body);
    }

    /** One answer from this phone (uid: same on retries; ageMs: how long ago it was given, when sent late). */
    public JSONObject injuryAnswer(String incidentId, String item, String answer, String uid, long ageMs) throws Revoked, IOException {
        JSONObject body = new JSONObject();
        try {
            body.put("incident_id", incidentId);
            body.put("item", item);
            body.put("answer", answer);
            body.put("uid", uid);
            if (ageMs > 0) body.put("ageMs", ageMs);
        } catch (JSONException e) {
            throw new IOException(e);
        }
        return injuryCall("/api/v2/device/injury/answer", body);
    }

    // ---- 낙상 뒤 24·48·72시간 확인 (5-2단계, 서버 followups.py) ----
    /** {ask, followupId, phase, questions, reason}: what this phone may ask for the incident now. */
    public JSONObject followupState(String incidentId) throws Revoked, IOException {
        JSONObject body = new JSONObject();
        try {
            body.put("incident_id", incidentId);
        } catch (JSONException e) {
            throw new IOException(e);
        }
        return injuryCall("/api/v2/device/followup/state", body);
    }

    /** One whole check answered on this phone (uid: same on retries, saved once). */
    public JSONObject followupAnswer(String incidentId, long followupId, JSONObject answers, String uid) throws Revoked, IOException {
        JSONObject body = new JSONObject();
        try {
            body.put("incident_id", incidentId);
            body.put("followup_id", followupId);
            body.put("answers", answers);
            body.put("uid", uid);
        } catch (JSONException e) {
            throw new IOException(e);
        }
        return injuryCall("/api/v2/device/followup/answer", body);
    }

    // ---- 하루 첫 모습 확인 (9단계, 서버 daily_check.py) ----
    /** "네, 괜찮아요" on this phone. */
    public JSONObject dailyAnswer() throws Revoked, IOException {
        JSONObject r = injuryCall("/api/v2/device/daily/answer", new JSONObject());
        if (r.has("error")) throw new IOException("daily " + r.optInt("error"));
        return r;
    }

    /** Today's first sighting kept on this phone (survives an app restart): {day, at} or null. */
    public String[] savedFirstSeen() {
        String day = store.get("first_seen_day"), at = store.get("first_seen_at");
        return day == null || at == null ? null : new String[]{day, at};
    }

    public void saveFirstSeen(String day, long at) {
        Map<String, String> v = new HashMap<>();
        v.put("first_seen_day", day);
        v.put("first_seen_at", Long.toString(at));
        store.putAll(v);
    }

    /** '도와 주세요' 버튼·음성 '도와줘' (6단계): 넘어진 직후면 사고의 도움 요청, 낙상 뒤 확인이면 가족에게 알림 */
    public JSONObject injuryHelp(String incidentId) throws Revoked, IOException {
        return helpCall("/api/v2/device/injury/help", incidentId);
    }

    public JSONObject followupHelp(String incidentId) throws Revoked, IOException {
        return helpCall("/api/v2/device/followup/help", incidentId);
    }

    private JSONObject helpCall(String path, String incidentId) throws Revoked, IOException {
        JSONObject body = new JSONObject();
        try {
            body.put("incident_id", incidentId);
        } catch (JSONException e) {
            throw new IOException(e);
        }
        JSONObject r = injuryCall(path, body);
        if (r.has("error")) throw new IOException("help " + r.optInt("error"));
        return r;
    }

    private JSONObject injuryCall(String path, JSONObject body) throws Revoked, IOException {
        String token = token();
        if (token == null) throw new Revoked("not paired");
        Response r = post(base(), path, body, token);
        if (r.status == 401) {
            markRevoked();
            throw new Revoked(r.message("401"));
        }
        if (r.status >= 500) throw new IOException("HTTP " + r.status);
        if (r.status != 200) {
            JSONObject err = new JSONObject();
            try {
                err.put("error", r.status);
                err.put("message", r.message("HTTP " + r.status));
            } catch (JSONException e) {
                throw new IOException(e);
            }
            return err;   // 409 (이미 끝남·본인 폰 응답) 등: 화면이 상태를 다시 물어봄
        }
        return r.body;
    }

    // ---- 낙상 ----
    /**
     * Send one fall (same event id on every retry). Returns the server answer.
     * When the server ignores it because detection is off there but this phone is on (the server was not told yet),
     * the phone's 'on' is sent first and the same event is sent once more; if the server can not be told now,
     * IOException, so the caller keeps the fall for later.
     *
     * @throws Revoked     the token was refused (401, not retried)
     * @throws IOException no network / server error after the retries (the caller may keep it for later)
     */
    public JSONObject sendFall(String eventId, boolean isTest, byte[] jpeg) throws Revoked, IOException {
        return sendFall(eventId, isTest, jpeg, 0);
    }

    /** ageMs: how long ago the fall was seen, for one that could only be sent later (0 = just now). */
    private JSONObject sendFall(String eventId, boolean isTest, byte[] jpeg, long ageMs) throws Revoked, IOException {
        JSONObject r = sendFallOnce(eventId, isTest, jpeg, ageMs);
        if (isTest || !enabled || !"off".equals(r.optString("ignored"))) return r;
        if (sendEnabled(true) != null) {
            if (isRevoked()) throw new Revoked("revoked");
            throw new IOException("server still has detection off");
        }
        return sendFallOnce(eventId, isTest, jpeg, ageMs);
    }

    private JSONObject sendFallOnce(String eventId, boolean isTest, byte[] jpeg, long ageMs) throws Revoked, IOException {
        String token = token();
        if (token == null) throw new Revoked("not paired");
        JSONObject body = new JSONObject();
        try {
            body.put("event_id", eventId);
            body.put("fall_type", LegacyFallLogic.DEFAULT_FALL_TYPE);
            body.put("is_test", isTest);
            if (jpeg != null) body.put("image_jpeg_base64", base64(jpeg));
            if (ageMs > 0) body.put("ageMs", ageMs);
        } catch (JSONException e) {
            throw new IOException(e);
        }
        IOException last = null;
        for (int attempt = 0; attempt <= RETRY_DELAYS_MS.length; attempt++) {
            if (attempt > 0) {
                try {
                    sleeper.sleep(RETRY_DELAYS_MS[attempt - 1]);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    throw new IOException("interrupted");
                }
            }
            Response r;
            try {
                r = post(base(), "/api/v2/device/events", body, token);
            } catch (IOException e) {
                logFailure("낙상 전송", e);
                last = e;   // 네트워크 오류: 다시 시도
                continue;
            }
            if (r.status == 401) {
                markRevoked();
                throw new Revoked(r.message("401"));
            }
            if (r.status >= 500) {
                last = new IOException("HTTP " + r.status);
                continue;
            }
            if (r.status != 200 || !r.body.optBoolean("ok")) {
                throw new IllegalStateException(r.message("HTTP " + r.status));   // 잘못된 요청: 다시 보내도 같음
            }
            lastOkAt = System.currentTimeMillis();
            return r.body;
        }
        throw last != null ? last : new IOException("send failed");
    }

    /** Send now; if the network/server is down, keep it to send again after the next good status signal. */
    public JSONObject sendFallOrKeep(String eventId, byte[] jpeg) throws Revoked {
        try {
            return sendFall(eventId, false, jpeg);
        } catch (IOException e) {
            synchronized (this) {
                pending.add(new Pending(eventId, jpeg, System.currentTimeMillis()));
                while (pending.size() > PENDING_MAX) pending.remove(0);
                savePending();
            }
            lastError = "서버에 연결할 수 없어요 (낙상 기록을 보관했다가 다시 보내요)";
            return null;
        }
    }

    /**
     * Resend kept falls (same event ids, so the server never makes a second incident). A fall the server refuses
     * as a bad request (4xx; sending it again gives the same answer) is dropped so the others behind it still go.
     */
    void flushPending() {
        List<Pending> todo;
        synchronized (this) {
            long now = System.currentTimeMillis();
            int before = pending.size();
            for (Iterator<Pending> it = pending.iterator(); it.hasNext(); ) {
                if (now - it.next().at > PENDING_MAX_AGE_MS) it.remove();
            }
            if (pending.size() != before) savePending();
            todo = new ArrayList<>(pending);
        }
        for (Pending p : todo) {
            try {
                sendFall(p.eventId, false, p.jpeg, System.currentTimeMillis() - p.at);
            } catch (Revoked e) {
                return;
            } catch (IllegalStateException e) {
                logFailure("보관한 낙상 (서버가 거절해 버림)", e);
            } catch (IOException | RuntimeException e) {
                return;   // 아직 안 됨: 다음 상태 신호 때 다시
            }
            synchronized (this) {
                pending.remove(p);
                savePending();
            }
        }
    }
}
