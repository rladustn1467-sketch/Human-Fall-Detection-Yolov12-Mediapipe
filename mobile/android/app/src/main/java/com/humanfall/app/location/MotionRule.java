package com.humanfall.app.location;

/**
 * Moving or staying (user decision 2026-11-12): moving = measured and sent every 3 minutes with full accuracy, staying =
 * every 10 minutes with power-saving accuracy. Plain Java so it is unit tested (MotionRuleTest).
 *
 * GPS wobbles by tens of metres indoors, so a position only counts as "moved" when it is at least MOVE_M (50 m) away
 * from the anchor (where the person was last seen settled or last moved to) AND farther than the two positions'
 * uncertainties added up (so a rough cell-tower position still counts when it is clearly kilometres away). After
 * STILL_AFTER positions in a row without moving the person counts as staying. A new share starts as moving so the first
 * positions come soon.
 */
public final class MotionRule {
    public enum Mode { MOVING, STILL }

    public static final long MOVING_INTERVAL_MS = 3 * 60_000L;
    public static final long STILL_INTERVAL_MS = 10 * 60_000L;
    static final double MOVE_M = 50;
    static final int STILL_AFTER = 2;
    static final double ROUGH_ANCHOR_M = 25;   // 기준점 오차가 이보다 크면 더 정확한 위치로 바꿀 수 있음

    private Mode mode = Mode.MOVING;
    private double[] anchor;   // {lat, lng, accuracy(-1 = 모름)}
    private int quiet;

    public Mode mode() {
        return mode;
    }

    public long intervalMs() {
        return mode == Mode.MOVING ? MOVING_INTERVAL_MS : STILL_INTERVAL_MS;
    }

    /** One new position. Returns true when the mode changed (the service then measures at the new interval). */
    public boolean onFix(double lat, double lng, double accuracyM) {
        double[] fix = {lat, lng, accuracyM};
        if (anchor == null) {
            anchor = fix;
            return false;
        }
        double d = distance(anchor, fix);
        double uncertainty = Math.max(0, anchor[2]) + Math.max(0, accuracyM);
        if (d >= MOVE_M && d > uncertainty) {
            anchor = fix;
            quiet = 0;
            if (mode == Mode.STILL) {
                mode = Mode.MOVING;
                return true;
            }
            return false;
        }
        // 오차 안의 흔들림: 그대로 머무는 중. 기준점이 많이 부정확했을 때만 더 정확한 위치로 바꿈
        // (늘 바꾸면 천천히 걷는 동안 기준점이 따라와서 움직임을 놓침)
        if (accuracyM >= 0 && accuracyM < anchor[2] && anchor[2] > ROUGH_ANCHOR_M) anchor = fix;
        quiet++;
        if (mode == Mode.MOVING && quiet >= STILL_AFTER) {
            mode = Mode.STILL;
            return true;
        }
        return false;
    }

    /** Metres between two {lat, lng, ...} positions. */
    public static double distance(double[] a, double[] b) {
        double r = 6371000, dLat = Math.toRadians(b[0] - a[0]), dLng = Math.toRadians(b[1] - a[1]);
        double h = Math.pow(Math.sin(dLat / 2), 2)
                + Math.cos(Math.toRadians(a[0])) * Math.cos(Math.toRadians(b[0])) * Math.pow(Math.sin(dLng / 2), 2);
        return 2 * r * Math.asin(Math.sqrt(h));
    }
}
