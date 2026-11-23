package com.humanfall.app.location;

import android.annotation.SuppressLint;
import android.content.Context;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.location.LocationRequest;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import androidx.annotation.NonNull;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Executor;

/**
 * Positions from Android's own LocationManager (no Google Play services library).
 * - Android 12+ with the platform's fused provider: one request at the given interval, full accuracy while moving and
 *   balanced (power-saving: mostly Wi-Fi and cell, GPS rarely) while staying.
 * - Older phones: moving = GPS and network positions, staying = network positions only (GPS when the phone has no
 *   network location).
 * The interval is the minimum time between positions, so the system wakes the phone for them about that often, also
 * with the screen off (the location service runs in the foreground).
 */
public final class PlatformLocationSource implements LocationSource {
    static final long RECENT_MS = 120_000;
    private final LocationManager lm;
    private final List<LocationListener> listeners = new ArrayList<>();

    public PlatformLocationSource(Context context) {
        lm = context.getSystemService(LocationManager.class);
    }

    private LocationListener wrap(Listener listener) {
        return new LocationListener() {
            @Override
            public void onLocationChanged(@NonNull Location loc) {
                listener.onFix(loc.getLatitude(), loc.getLongitude(), loc.hasAccuracy() ? loc.getAccuracy() : null, ageMs(loc));
            }

            @Override
            public void onProviderEnabled(@NonNull String provider) {
                listener.onLocationEnabled(locationEnabled());
            }

            @Override
            public void onProviderDisabled(@NonNull String provider) {
                listener.onLocationEnabled(locationEnabled());
            }
        };
    }

    private static long ageMs(Location loc) {
        return Math.max(0, (SystemClock.elapsedRealtimeNanos() - loc.getElapsedRealtimeNanos()) / 1_000_000);
    }

    /** The providers this source uses for a mode (for the request and for a recent position). */
    List<String> providers(boolean powerSaving) {
        List<String> out = new ArrayList<>();
        if (Build.VERSION.SDK_INT >= 31 && lm.hasProvider(LocationManager.FUSED_PROVIDER)) {
            out.add(LocationManager.FUSED_PROVIDER);
            return out;
        }
        List<String> all = lm.getAllProviders();
        boolean network = all.contains(LocationManager.NETWORK_PROVIDER) && lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER);
        if (!powerSaving && all.contains(LocationManager.GPS_PROVIDER)) out.add(LocationManager.GPS_PROVIDER);
        if (network) out.add(LocationManager.NETWORK_PROVIDER);
        if (out.isEmpty() && all.contains(LocationManager.GPS_PROVIDER)) out.add(LocationManager.GPS_PROVIDER);
        return out;
    }

    @SuppressLint("MissingPermission")   // 서비스가 시작 전에 권한을 확인함
    @Override
    public void start(Listener listener, long intervalMs, boolean powerSaving, boolean giveRecent) {
        stop();
        List<String> providers = providers(powerSaving);
        for (String p : providers) {
            LocationListener l = wrap(listener);
            if (Build.VERSION.SDK_INT >= 31 && LocationManager.FUSED_PROVIDER.equals(p)) {
                LocationRequest req = new LocationRequest.Builder(intervalMs)
                        .setQuality(powerSaving ? LocationRequest.QUALITY_BALANCED_POWER_ACCURACY : LocationRequest.QUALITY_HIGH_ACCURACY)
                        .setMinUpdateIntervalMillis(intervalMs)
                        .build();
                Handler h = new Handler(Looper.myLooper());
                Executor onThisThread = h::post;
                lm.requestLocationUpdates(p, req, onThisThread, l);
            } else {
                // 거리 0: 가만히 있어도 간격마다 받음 (가족 지도의 '마지막 업데이트'가 오래되지 않도록)
                lm.requestLocationUpdates(p, intervalMs, 0f, l, Looper.myLooper());
            }
            listeners.add(l);
        }
        if (!giveRecent) return;
        // 켜거나 이어 갈 때: 휴대폰이 최근(2분 안)에 잰 위치가 있으면 다음 위치를 기다리지 않고 바로 줌
        Location best = null;
        List<String> look = new ArrayList<>(providers);
        for (String p : new String[]{LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER}) {
            if (!look.contains(p) && lm.getAllProviders().contains(p)) look.add(p);
        }
        for (String p : look) {
            Location loc;
            try {
                loc = lm.getLastKnownLocation(p);
            } catch (SecurityException e) {
                continue;   // '대략적 위치'만 허용: GPS 마지막 위치는 건너뜀 (공유를 멈추지 않음)
            }
            if (loc != null && (best == null || loc.getElapsedRealtimeNanos() > best.getElapsedRealtimeNanos())) best = loc;
        }
        if (best != null && ageMs(best) <= RECENT_MS) {
            listener.onFix(best.getLatitude(), best.getLongitude(), best.hasAccuracy() ? best.getAccuracy() : null, ageMs(best));
            return;
        }
        // 최근 위치가 없으면 지금 한 번 재서 바로 줌 (정기 측정은 간격(3분)이 지나야 첫 위치가 올 수 있음)
        String now = providers.isEmpty() ? null : providers.get(0);
        if (now == null) return;
        if (Build.VERSION.SDK_INT >= 30) {
            Handler h = new Handler(Looper.myLooper());
            cancelOnce = new android.os.CancellationSignal();
            lm.getCurrentLocation(now, cancelOnce, h::post, loc -> {
                if (loc != null) listener.onFix(loc.getLatitude(), loc.getLongitude(), loc.hasAccuracy() ? loc.getAccuracy() : null, ageMs(loc));
            });
        } else {
            LocationListener once = wrap(listener);
            listeners.add(once);
            lm.requestSingleUpdate(now, once, Looper.myLooper());
        }
    }

    private android.os.CancellationSignal cancelOnce;

    @Override
    public void stop() {
        for (LocationListener l : listeners) lm.removeUpdates(l);
        listeners.clear();
        if (cancelOnce != null) cancelOnce.cancel();
        cancelOnce = null;
    }

    @Override
    public boolean locationEnabled() {
        if (Build.VERSION.SDK_INT >= 28) return lm.isLocationEnabled();
        return lm.isProviderEnabled(LocationManager.GPS_PROVIDER) || lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER);
    }
}
