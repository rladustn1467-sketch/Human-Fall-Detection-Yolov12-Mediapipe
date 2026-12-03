package com.humanfall.app.detect;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** 하루 첫 모습 확인: a person counts after 3 frames in a row; once per Korea day; the run's start time is kept. */
public class FirstSightingTest {
    private static long kst(int day, int h, int m) {
        // 2027-01-15 00:00 KST = 1_799_938_800_000 ms
        return 1_799_938_800_000L + (day - 15) * 86_400_000L + h * 3_600_000L + m * 60_000L;
    }

    @Test
    public void dayIsKorea() {
        assertEquals("2027-01-15", FirstSighting.dayOf(kst(15, 0, 0)));
        assertEquals("2027-01-14", FirstSighting.dayOf(kst(15, 0, 0) - 1));
    }

    @Test
    public void needsThreeFramesInARow() {
        FirstSighting f = new FirstSighting(null, -1);
        long t = kst(15, 7, 12);
        assertFalse(f.add(1, t));
        assertFalse(f.add(0, t + 200));                 // 한 프레임 비면 처음부터
        assertFalse(f.add(1, t + 400));
        assertFalse(f.add(2, t + 600));
        assertTrue(f.add(1, t + 800));
        assertEquals(t + 400, f.todayAt(t + 1000));      // 이어서 보이기 시작한 때
        assertFalse(f.add(1, t + 1200));                // 하루에 한 번
        assertFalse(f.add(1, t + 1400));
        assertFalse(f.add(1, t + 1600));
    }

    @Test
    public void framesFarApartDoNotCount() {
        FirstSighting f = new FirstSighting(null, -1);
        long t = kst(15, 8, 0);
        assertFalse(f.add(1, t));
        assertFalse(f.add(1, t + 5_000));
        assertFalse(f.add(1, t + 16_000));              // 10초를 넘으면 새로 셈
        assertFalse(f.add(1, t + 17_000));
        assertTrue(f.add(1, t + 18_000));
        assertEquals(t + 16_000, f.todayAt(t + 18_000));
    }

    @Test
    public void newDayStartsAgainAndSavedDayIsKept() {
        long t = kst(15, 9, 0);
        FirstSighting f = new FirstSighting("2027-01-15", t);   // 앱을 다시 켜도 오늘 본 것은 그대로
        assertFalse(f.add(1, t + 1000));
        assertFalse(f.add(1, t + 1200));
        assertFalse(f.add(1, t + 1400));
        assertEquals(t, f.todayAt(t + 2000));
        assertEquals(-1, f.todayAt(kst(16, 0, 1)));      // 다음 날
        long n = kst(16, 6, 30);
        f.add(1, n);
        f.add(1, n + 100);
        assertTrue(f.add(1, n + 200));
        assertEquals("2027-01-16", f.day());
    }
}
