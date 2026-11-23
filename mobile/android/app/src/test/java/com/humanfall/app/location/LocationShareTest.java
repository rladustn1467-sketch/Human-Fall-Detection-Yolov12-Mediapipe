package com.humanfall.app.location;

import static com.humanfall.app.location.ResumeRule.Action.END_AND_DELETE;
import static com.humanfall.app.location.ResumeRule.Action.END_LOCAL;
import static com.humanfall.app.location.ResumeRule.Action.NONE;
import static com.humanfall.app.location.ResumeRule.Action.RESUME;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import com.humanfall.app.detect.FakeHttpServer;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.Test;

/** Background location sharing: the resume rule, the server calls (against a fake server) and the login check. */
public class LocationShareTest {
    private static final LocationUpload.Fix FIX = new LocationUpload.Fix(37.0, 127.0, 12.0, 1500);   // 가짜 좌표

    // ---- 앱을 다시 열 때 ----
    @Test
    public void resumesOnlyWhatWasOnAndIsStillValid() {
        // (서버 공유, 이 기기, 켜 둠, 실행 중, 권한, 감지 기기)
        assertEquals(RESUME, ResumeRule.decide(true, true, true, false, true, false));
        assertEquals(NONE, ResumeRule.decide(true, true, true, true, true, false));
    }

    @Test
    public void neverTurnsBackOnWhatThePersonTurnedOff() {
        assertEquals(END_AND_DELETE, ResumeRule.decide(true, true, false, false, true, false));   // 서버에 아직 남음 → 지움
        assertEquals(NONE, ResumeRule.decide(false, false, false, false, true, false));
        assertEquals(END_LOCAL, ResumeRule.decide(false, false, false, true, true, false));
    }

    @Test
    public void serverEndedItStaysEnded() {
        // 로그아웃·탈퇴·그룹 나가기·내보내짐 (서버에 공유 없음), 다른 기기에서 켬 (이 기기 아님)
        assertEquals(END_LOCAL, ResumeRule.decide(false, false, true, false, true, false));
        assertEquals(END_LOCAL, ResumeRule.decide(true, false, true, true, true, false));
    }

    @Test
    public void noPermissionOrDetectorPhoneEndsIt() {
        assertEquals(END_AND_DELETE, ResumeRule.decide(true, true, true, false, false, false));
        assertEquals(END_AND_DELETE, ResumeRule.decide(true, true, true, true, true, true));
    }

    // ---- 서버 호출 ----
    private static class Server implements AutoCloseable {
        final List<String> calls = new ArrayList<>();
        final List<Map<String, String>> headers = new ArrayList<>();
        final List<String> bodies = new ArrayList<>();
        int status = 200;
        String reply = "{\"ok\":true}";
        final FakeHttpServer http;

        Server() throws Exception {
            http = new FakeHttpServer((method, path, h, body) -> {
                calls.add(method + " " + path);
                headers.add(h);
                bodies.add(body);
                return new Object[]{status, reply};
            });
        }

        String base() {
            return "http://127.0.0.1:" + http.port();
        }

        @Override
        public void close() throws Exception {
            http.close();
        }
    }

    @Test
    public void sendsTheLatestPositionWithTheLoginCookie() throws Exception {
        try (Server s = new Server()) {
            assertEquals(LocationUpload.Result.OK, new LocationUpload(s.base()).send(FIX, "fd_session=abc"));
            assertEquals("POST /api/v2/me/location", s.calls.get(0));
            assertEquals("fd_session=abc", s.headers.get(0).get("cookie"));
            assertNull(s.headers.get(0).get("origin"));
            assertTrue(s.bodies.get(0), s.bodies.get(0).contains("\"lat\":37.0000000") && s.bodies.get(0).contains("\"ageMs\":1500"));
        }
    }

    @Test
    public void serverAnswersMapToStopRetryOrDrop() throws Exception {
        try (Server s = new Server()) {
            LocationUpload u = new LocationUpload(s.base());
            for (int code : new int[]{401, 403, 404, 409}) {
                s.status = code;
                assertEquals("HTTP " + code, LocationUpload.Result.STOP, u.send(FIX, "fd_session=abc"));
            }
            s.status = 500;
            assertEquals(LocationUpload.Result.RETRY, u.send(FIX, "fd_session=abc"));
            s.status = 400;
            assertEquals(LocationUpload.Result.BAD_VALUE, u.send(FIX, "fd_session=abc"));
            // 서버가 5초 제한으로 넘긴 위치는 보낸 것으로 치지 않음
            s.status = 200;
            s.reply = "{\"ok\": true, \"saved\": false}";
            assertEquals(LocationUpload.Result.SKIPPED, u.send(FIX, "fd_session=abc"));
            s.reply = "{\"ok\": true, \"saved\": true}";
            assertEquals(LocationUpload.Result.OK, u.send(FIX, "fd_session=abc"));
        }
        // 서버에 닿지 않음 (닫힌 포트) = 다시 시도
        assertEquals(LocationUpload.Result.RETRY, new LocationUpload("http://127.0.0.1:1").send(FIX, "fd_session=abc"));
        // 로그인 쿠키 없음 = 보낼 수 없음 (공유 끝)
        assertEquals(LocationUpload.Result.STOP, new LocationUpload("http://127.0.0.1:1").send(FIX, null));
    }

    @Test
    public void turningOffIsDoneOnlyWhenTheServerHasNothingLeftForThisLogin() throws Exception {
        try (Server s = new Server()) {
            LocationUpload u = new LocationUpload(s.base());
            assertTrue(u.stopOnServer("fd_session=abc"));
            assertEquals("DELETE /api/v2/me/location-share", s.calls.get(0));
            s.status = 401;   // 로그아웃됨: 서버가 이미 지움
            assertTrue(u.stopOnServer("fd_session=abc"));
            s.status = 503;
            assertFalse(u.stopOnServer("fd_session=abc"));
        }
        assertFalse(new LocationUpload("http://127.0.0.1:1").stopOnServer("fd_session=abc"));   // 네트워크 없음 → 다시
        assertTrue(new LocationUpload("http://127.0.0.1:1").stopOnServer(null));                 // 로그인 없음 → 할 일 없음
    }

    // ---- 로그인 확인 ----
    @Test
    public void loginFingerprintIsTheSessionCookieOnly() {
        String a = ShareState.loginHash("other=1; fd_session=abc; x=2");
        assertEquals(64, a.length());
        assertEquals(a, ShareState.loginHash("fd_session=abc"));
        assertNotEquals(a, ShareState.loginHash("fd_session=abd"));
        assertFalse(a.contains("abc"));
        assertNull(ShareState.loginHash("other=1"));
        assertNull(ShareState.loginHash(null));
        assertNull(ShareState.loginHash("fd_session="));
    }

    @Test
    public void distanceInMeters() {
        double d = LocationShareService.distance(new double[]{37.0, 127.0}, new double[]{37.001, 127.0});
        assertTrue(String.valueOf(d), Math.abs(d - 111.2) < 1);
    }
}
