package com.humanfall.app.location;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

/**
 * The two server calls of family location sharing, made by the native service with the web app's login cookie
 * (server/location.py, the same API the web screen uses): send the latest position, and turn sharing off on the
 * server (which deletes the stored position). Plain Java so it can be unit tested against a fake server.
 *
 * The cookie is passed in for each call and never stored, logged or put into an exception message.
 */
public final class LocationUpload {
    static final int TIMEOUT_MS = 10_000;

    /** What the service should do after a call. */
    public enum Result {
        OK,          // 저장됨
        SKIPPED,     // 서버가 저장하지 않고 넘김 (5초 안에 또 옴): 잠시 뒤 최신 위치로 다시
        STOP,        // 공유가 끝남: 401 로그인 풀림, 409 꺼짐·다른 기기·그룹 없음, 403·404 이 연결/서버에서 못 씀
        RETRY,       // 네트워크·서버 오류: 최신 위치로 나중에 다시
        BAD_VALUE    // 400: 이 위치 값은 버림 (다시 보내지 않음)
    }

    public static final class Fix {
        public final double lat, lng;
        public final Double accuracy;
        public final long ageMs;

        public Fix(double lat, double lng, Double accuracy, long ageMs) {
            this.lat = lat;
            this.lng = lng;
            this.accuracy = accuracy;
            this.ageMs = ageMs;
        }
    }

    private final String base;

    /** base: the server origin the app loads, e.g. https://fallguard.kdt2025.com */
    public LocationUpload(String base) {
        this.base = base;
    }

    /** POST /api/v2/me/location */
    public Result send(Fix f, String cookie) {
        if (cookie == null || cookie.isEmpty()) return Result.STOP;
        String body = String.format(Locale.ROOT, "{\"lat\":%.7f,\"lng\":%.7f,\"accuracy\":%s,\"ageMs\":%d}",
                f.lat, f.lng, f.accuracy == null ? "null" : String.format(Locale.ROOT, "%.1f", f.accuracy), Math.max(0, f.ageMs));
        StringBuilder reply = new StringBuilder();
        int status = call("POST", "/api/v2/me/location", body, cookie, reply);
        if (status == 200) return reply.toString().replaceAll("\\s", "").contains("\"saved\":false") ? Result.SKIPPED : Result.OK;
        if (status == 400 || status == 422) return Result.BAD_VALUE;
        if (status == 401 || status == 403 || status == 404 || status == 409) return Result.STOP;
        return Result.RETRY;
    }

    /**
     * DELETE /api/v2/me/location-share. Done when the server says it is off now, or that there is nothing to turn
     * off for this login any more (401 logged out: the server already deleted the share with the session; 404 the
     * feature is off). Only a network or server error asks for another try.
     */
    public boolean stopOnServer(String cookie) {
        if (cookie == null || cookie.isEmpty()) return true;   // 로그인 쿠키가 없음 = 로그아웃됨 (서버가 이미 지움)
        int status = call("DELETE", "/api/v2/me/location-share", null, cookie, null);
        return status == 200 || status == 401 || status == 404;
    }

    /** HTTP status, or -1 when the server could not be reached. reply (optional) gets the response body. */
    private int call(String method, String path, String body, String cookie, StringBuilder reply) {
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(base + path).openConnection();
            c.setRequestMethod(method);
            c.setConnectTimeout(TIMEOUT_MS);
            c.setReadTimeout(TIMEOUT_MS);
            c.setUseCaches(false);
            c.setInstanceFollowRedirects(false);
            c.setRequestProperty("Accept", "application/json");
            c.setRequestProperty("Cookie", cookie);
            if (body != null) {
                byte[] b = body.getBytes(StandardCharsets.UTF_8);
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                c.setFixedLengthStreamingMode(b.length);
                try (OutputStream os = c.getOutputStream()) {
                    os.write(b);
                }
            }
            int status = c.getResponseCode();
            InputStream in = status >= 400 ? c.getErrorStream() : c.getInputStream();
            if (in != null) {
                byte[] buf = new byte[1024];
                int n;
                while ((n = in.read(buf)) > 0) {
                    if (reply != null && reply.length() < 4096) reply.append(new String(buf, 0, n, StandardCharsets.UTF_8));
                }
                in.close();
            }
            return status;
        } catch (IOException e) {
            return -1;
        } finally {
            if (c != null) c.disconnect();
        }
    }
}
