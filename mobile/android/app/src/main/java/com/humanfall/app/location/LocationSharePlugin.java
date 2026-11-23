package com.humanfall.app.location;

import android.Manifest;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;

/**
 * Lets the web app (server/app/next, js/location.js) run family location sharing in the background on this phone.
 * The web screen keeps the consent, the server calls that turn sharing on and the map; this plugin owns the
 * permissions and the service (LocationShareService) that sends positions also with the screen off.
 *
 *  status()       {available, wanted, running, pendingDelete, problem, lastSentAt, detector, location, notifications,
 *                  locationEnabled}. Also retries a server delete still owed.
 *  prepare()      asks for the location and (Android 13+) notification permissions; resolves the status
 *  start()        after the server turned sharing on: remember it for this login and start the service
 *  stop({server}) the person turned it off (server: true, default: also delete the position on the server) or the
 *                 server already ended it (server: false: logout, withdrawal, leaving, removal)
 *  reconcile({serverSharing, thisDevice})  when the app is opened or comes back: ResumeRule decides to resume,
 *                 leave it, or end it (never turns on what was turned off)
 *  openSettings() the app's Android settings page (to allow a permission that was denied for good)
 */
@CapacitorPlugin(name = "LocationShare", permissions = {
        @Permission(strings = {Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION}, alias = "location"),
        @Permission(strings = {Manifest.permission.POST_NOTIFICATIONS}, alias = "notifications")})
public class LocationSharePlugin extends Plugin {

    private String serverOrigin() {
        String url = getBridge().getServerUrl();
        if (url == null || url.isEmpty()) return null;
        Uri u = Uri.parse(url);
        if (u.getScheme() == null || u.getAuthority() == null) return null;
        return u.getScheme() + "://" + u.getAuthority();
    }

    private JSObject status() {
        Context c = getContext();
        JSObject o = new JSObject();
        boolean fine = LocationShareService.granted(c, Manifest.permission.ACCESS_FINE_LOCATION);
        boolean coarse = LocationShareService.granted(c, Manifest.permission.ACCESS_COARSE_LOCATION);
        o.put("available", true);
        o.put("wanted", ShareState.wanted(c));
        o.put("running", ShareState.running);
        o.put("pendingDelete", ShareState.pendingDelete(c));
        o.put("problem", ShareState.problem);
        o.put("mode", ShareState.running ? ShareState.mode : null);
        o.put("lastSentAt", ShareState.lastSentAt > 0 ? ShareState.lastSentAt : null);
        o.put("detector", LocationShareService.isDetector(c));
        o.put("location", fine ? "precise" : coarse ? "approximate" : "denied");
        o.put("notifications", Build.VERSION.SDK_INT < 33 || LocationShareService.granted(c, Manifest.permission.POST_NOTIFICATIONS));
        o.put("locationEnabled", new PlatformLocationSource(c).locationEnabled());
        return o;
    }

    @PluginMethod
    public void status(PluginCall call) {
        PendingDelete.tryNow(getContext(), null);   // 네트워크가 없어 못 보낸 '끄기'가 있으면 다시
        call.resolve(status());
    }

    @PluginMethod
    public void prepare(PluginCall call) {
        if (!LocationShareService.granted(getContext(), Manifest.permission.ACCESS_FINE_LOCATION)
                && !LocationShareService.granted(getContext(), Manifest.permission.ACCESS_COARSE_LOCATION)) {
            requestPermissionForAlias("location", call, "afterLocation");
        } else {
            afterLocation(call);
        }
    }

    @PermissionCallback
    private void afterLocation(PluginCall call) {
        boolean location = LocationShareService.granted(getContext(), Manifest.permission.ACCESS_FINE_LOCATION)
                || LocationShareService.granted(getContext(), Manifest.permission.ACCESS_COARSE_LOCATION);
        if (location && Build.VERSION.SDK_INT >= 33 && !LocationShareService.granted(getContext(), Manifest.permission.POST_NOTIFICATIONS)) {
            requestPermissionForAlias("notifications", call, "afterNotifications");
            return;
        }
        call.resolve(status());
    }

    @PermissionCallback
    private void afterNotifications(PluginCall call) {
        call.resolve(status());
    }

    @PluginMethod
    public void start(PluginCall call) {
        Context c = getContext();
        String origin = serverOrigin();
        String login = ShareState.loginHash(ShareState.cookie(origin));
        if (origin == null || login == null) {
            call.reject("로그인 정보를 찾지 못했어요. 다시 로그인해 주세요.");
            return;
        }
        ShareState.setBase(c, origin);
        ShareState.setLogin(c, login);
        ShareState.setPendingDelete(c, false);   // 새로 켬: 예전 로그인의 '끄기' 재시도는 이 로그인과 무관
        ShareState.setWanted(c, true);
        ShareState.lastSentAt = 0;
        String err = LocationShareService.start(c);
        if (err != null) {
            ShareState.setWanted(c, false);
            call.reject(err);
            return;
        }
        call.resolve(status());
    }

    @PluginMethod
    public void stop(PluginCall call) {
        boolean server = Boolean.TRUE.equals(call.getBoolean("server", true));
        LocationShareService.end(getContext(), server, null);
        call.resolve(status());
    }

    @PluginMethod
    public void reconcile(PluginCall call) {
        Context c = getContext();
        boolean serverSharing = Boolean.TRUE.equals(call.getBoolean("serverSharing", false));
        boolean thisDevice = Boolean.TRUE.equals(call.getBoolean("thisDevice", false));
        // 로그인이 바뀌었으면(다른 계정·다시 로그인) 이 휴대폰의 예전 공유는 이어 가지 않음
        boolean sameLogin = ShareState.login(c) != null && ShareState.cookieForShare(c) != null;
        boolean wanted = ShareState.wanted(c) && sameLogin;
        ResumeRule.Action a = ResumeRule.decide(serverSharing, thisDevice, wanted, ShareState.running,
                LocationShareService.permissionsOk(c), LocationShareService.isDetector(c));
        String note = null;
        switch (a) {
            case RESUME:
                note = LocationShareService.start(c);
                if (note != null) LocationShareService.end(c, true, null);
                break;
            case END_LOCAL:
                LocationShareService.end(c, false, null);
                break;
            case END_AND_DELETE:
                LocationShareService.end(c, sameLogin, null);
                break;
            default:
                break;
        }
        PendingDelete.tryNow(c, null);
        JSObject o = status();
        o.put("action", a.name());
        if (note != null) o.put("message", note);
        call.resolve(o);
    }

    @PluginMethod
    public void openSettings(PluginCall call) {
        Intent i = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getContext().getPackageName()));
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        getContext().startActivity(i);
        call.resolve();
    }
}
