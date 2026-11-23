package com.humanfall.app.location;

import static com.humanfall.app.location.MotionRule.Mode.MOVING;
import static com.humanfall.app.location.MotionRule.Mode.STILL;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** Moving (3 min, full accuracy) or staying (10 min, power saving): 50 m, GPS wobble ignored. Made-up positions. */
public class MotionRuleTest {
    private static final double LAT = 37.5665, LNG = 126.9780;
    private static final double M = 1 / 111_195.0;   // 위도 1m (도)

    private static MotionRule settled() {
        MotionRule r = new MotionRule();
        r.onFix(LAT, LNG, 10);
        r.onFix(LAT, LNG, 10);
        assertTrue(r.onFix(LAT, LNG, 10) || r.mode() == STILL);
        assertEquals(STILL, r.mode());
        return r;
    }

    @Test
    public void intervalsAreThreeAndTenMinutes() {
        assertEquals(3 * 60_000L, MotionRule.MOVING_INTERVAL_MS);
        assertEquals(10 * 60_000L, MotionRule.STILL_INTERVAL_MS);
        MotionRule r = new MotionRule();
        assertEquals(MOVING, r.mode());                      // 처음에는 움직이는 중 (첫 위치가 빨리 오도록)
        assertEquals(3 * 60_000L, r.intervalMs());
        assertEquals(10 * 60_000L, settled().intervalMs());
    }

    @Test
    public void staysStillAfterTwoPositionsWithoutMoving() {
        MotionRule r = new MotionRule();
        assertFalse(r.onFix(LAT, LNG, 10));                  // 기준점
        assertFalse(r.onFix(LAT + 10 * M, LNG, 10));          // 10m: 흔들림
        assertTrue(r.onFix(LAT, LNG, 10));                    // 두 번째로 안 움직임 → 머무는 중
        assertEquals(STILL, r.mode());
    }

    @Test
    public void gpsWobbleInsideTheErrorNeverCountsAsMoving() {
        MotionRule r = settled();
        // 실내: 오차 40m 위치가 60m 떨어져 보여도 (두 위치의 오차 합 50m 보다 멀지만 10m 위치와는 겹침) ...
        assertFalse(r.onFix(LAT + 45 * M, LNG, 40));          // 50m 미만
        assertFalse(r.onFix(LAT + 70 * M, LNG, 80));          // 70m 이지만 오차(10+80m) 안
        assertFalse(r.onFix(LAT + 150 * M, LNG, 500));        // 기지국 위치: 150m 이지만 오차 500m 안
        assertEquals(STILL, r.mode());
    }

    @Test
    public void roughCellPositionCountsWhenClearlyFarAway() {
        MotionRule r = settled();
        assertTrue(r.onFix(LAT + 3000 * M, LNG, 1500));       // 기지국 위치라도 3km (오차 합 1510m 보다 멀리) → 움직임
        assertEquals(MOVING, r.mode());
    }

    @Test
    public void realMovementSwitchesToMovingAtOnce() {
        MotionRule r = settled();
        assertTrue(r.onFix(LAT + 60 * M, LNG, 8));            // 60m, 오차 합 18m → 움직이기 시작
        assertEquals(MOVING, r.mode());
        assertEquals(3 * 60_000L, r.intervalMs());
        // 계속 움직이면 그대로, 멈추면 두 번 뒤 머무는 중
        assertFalse(r.onFix(LAT + 300 * M, LNG, 8));
        assertFalse(r.onFix(LAT + 305 * M, LNG, 8));
        assertTrue(r.onFix(LAT + 300 * M, LNG, 8));
        assertEquals(STILL, r.mode());
    }

    @Test
    public void slowWalkMeasuredRarelyStillCountsWhenFarEnough() {
        MotionRule r = settled();
        assertFalse(r.onFix(LAT + 30 * M, LNG, 5));
        assertFalse(r.onFix(LAT + 40 * M, LNG, 5));           // 기준점에서 40m: 아직
        assertTrue(r.onFix(LAT + 55 * M, LNG, 5));            // 기준점에서 55m: 움직임
    }
}
