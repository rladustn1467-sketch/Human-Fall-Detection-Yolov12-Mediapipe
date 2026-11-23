package com.humanfall.app.location;

import android.content.Context;
import android.content.SharedPreferences;
import android.webkit.CookieManager;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/**
 * What this phone remembers about location sharing (app-private storage, never the login cookie):
 *  wanted        the person turned sharing on here and nothing has ended it since (ResumeRule resumes only then)
 *  base          the server origin the app loads (where to send)
 *  pendingDelete turning sharing off still has to reach the server (no network at that moment); PendingDelete retries
 *  login         SHA-256 of the login cookie value sharing was turned on with (not the cookie): a later login on
 *                this phone (another session) is never used to send positions or to turn sharing off
 * Plus what the running service reports (memory only): running, lastSentAt, problem.
 */
public final class ShareState {
    private static final String PREFS = "fd_location_share";

    static volatile boolean running;
    static volatile long lastSentAt;
    /** null, "searching" (no position yet), "gps_off", "network", "approximate" */
    static volatile String problem;
    /** "MOVING" (3분마다) or "STILL" (10분마다), while running */
    static volatile String mode;

    private ShareState() {
    }

    private static SharedPreferences prefs(Context c) {
        return c.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    public static boolean wanted(Context c) {
        return prefs(c).getBoolean("wanted", false);
    }

    static void setWanted(Context c, boolean v) {
        prefs(c).edit().putBoolean("wanted", v).commit();
    }

    static String base(Context c) {
        return prefs(c).getString("base", null);
    }

    static void setBase(Context c, String base) {
        prefs(c).edit().putString("base", base).commit();
    }

    static boolean pendingDelete(Context c) {
        return prefs(c).getBoolean("pendingDelete", false);
    }

    static void setPendingDelete(Context c, boolean v) {
        prefs(c).edit().putBoolean("pendingDelete", v).commit();
    }

    static String login(Context c) {
        return prefs(c).getString("login", null);
    }

    static void setLogin(Context c, String hash) {
        prefs(c).edit().putString("login", hash).commit();
    }

    /** SHA-256 (hex) of the fd_session value in a Cookie header, or null when there is no login cookie. */
    public static String loginHash(String cookieHeader) {
        if (cookieHeader == null) return null;
        for (String part : cookieHeader.split(";")) {
            String p = part.trim();
            if (p.startsWith("fd_session=") && p.length() > "fd_session=".length()) {
                try {
                    byte[] d = MessageDigest.getInstance("SHA-256").digest(p.substring(11).getBytes(StandardCharsets.UTF_8));
                    StringBuilder sb = new StringBuilder();
                    for (byte b : d) sb.append(String.format("%02x", b));
                    return sb.toString();
                } catch (NoSuchAlgorithmException e) {
                    return null;
                }
            }
        }
        return null;
    }

    /** The cookie header to use for this share: only while it still carries the login sharing was turned on with. */
    static String cookieForShare(Context c) {
        String base = base(c), cookie = cookie(base), want = login(c);
        String now = loginHash(cookie);
        return want != null && want.equals(now) ? cookie : null;
    }

    /** The web app's cookies for the server (includes the login). Read fresh each time, never kept or logged. */
    static String cookie(String base) {
        if (base == null) return null;
        try {
            return CookieManager.getInstance().getCookie(base);
        } catch (RuntimeException e) {   // WebView 를 쓸 수 없는 경우
            return null;
        }
    }
}
