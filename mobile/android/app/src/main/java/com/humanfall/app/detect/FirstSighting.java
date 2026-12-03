package com.humanfall.app.detect;

import java.util.Calendar;
import java.util.Locale;
import java.util.TimeZone;

/**
 * 하루 첫 모습 확인 (9단계, 서버 daily_check.py): the first time each Korea day this phone saw a person.
 *
 * A person counts only after NEED_FRAMES analysed frames in a row with someone in view (within WINDOW_MS), so a
 * single wrong frame (a coat on a chair) does not count. The time sent is when that run began. Only this one time
 * per day leaves the phone (with the status signal); no picture, no count of people.
 */
final class FirstSighting {
    static final int NEED_FRAMES = 3;
    static final long WINDOW_MS = 10_000;
    private static final TimeZone KST = TimeZone.getTimeZone("Asia/Seoul");   // 서버와 같은 '오늘'

    private String day;      // 첫 모습을 본 날 (yyyy-MM-dd), 없으면 null
    private long at = -1;
    private int streak;
    private long streakStart;

    FirstSighting(String day, long at) {
        this.day = day;
        this.at = at;
    }

    /** One analysed frame. True when today's first sighting was just recorded (send it now). */
    synchronized boolean add(int persons, long now) {
        String today = dayOf(now);
        if (today.equals(day)) return false;          // 오늘은 이미 봄
        if (persons <= 0) {
            streak = 0;
            return false;
        }
        if (streak == 0 || now - streakStart > WINDOW_MS) {
            streak = 0;
            streakStart = now;
        }
        streak++;
        if (streak < NEED_FRAMES) return false;
        day = dayOf(streakStart);
        at = streakStart;
        streak = 0;
        return true;
    }

    /** Today's first sighting time, or -1. */
    synchronized long todayAt(long now) {
        return dayOf(now).equals(day) ? at : -1;
    }

    synchronized String day() {
        return day;
    }

    static String dayOf(long t) {
        Calendar c = Calendar.getInstance(KST, Locale.ROOT);
        c.setTimeInMillis(t);
        return String.format(Locale.ROOT, "%04d-%02d-%02d", c.get(Calendar.YEAR), c.get(Calendar.MONTH) + 1, c.get(Calendar.DAY_OF_MONTH));
    }
}
