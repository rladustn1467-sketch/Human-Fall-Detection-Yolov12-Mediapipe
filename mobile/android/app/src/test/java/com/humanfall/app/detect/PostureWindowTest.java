package com.humanfall.app.detect;

import static org.junit.Assert.assertEquals;

import org.json.JSONObject;
import org.junit.Test;

/** PostureWindow: the ~10 s majority that a detector phone reports during an open incident (4단계). */
public class PostureWindowTest {
    private static JSONObject take(PostureWindow w) {
        return w.take(true);
    }

    @Test
    public void lyingWhenHalfOfTheSeenFramesShowTheFallPosture() throws Exception {
        PostureWindow w = new PostureWindow();
        for (int i = 0; i < 10; i++) w.add(1, i % 2 == 0);   // 흔들려도 절반이면 누운 자세
        JSONObject r = take(w);
        assertEquals("lying", r.getString("posture"));
        assertEquals(1, r.getInt("persons"));
        assertEquals(10, r.getInt("frames"));
    }

    @Test
    public void notLyingWhenFewFramesShowIt() throws Exception {
        PostureWindow w = new PostureWindow();
        for (int i = 0; i < 10; i++) w.add(1, i < 3);
        assertEquals("not_lying", take(w).getString("posture"));
    }

    @Test
    public void framesWithoutAPersonDoNotCountAgainstLying() throws Exception {
        PostureWindow w = new PostureWindow();
        for (int i = 0; i < 4; i++) w.add(0, false);
        for (int i = 0; i < 6; i++) w.add(1, true);
        assertEquals("lying", take(w).getString("posture"));
    }

    @Test
    public void notSeenWhenNobodyInMostFrames() throws Exception {
        PostureWindow w = new PostureWindow();
        for (int i = 0; i < 6; i++) w.add(0, false);
        for (int i = 0; i < 4; i++) w.add(1, true);
        JSONObject r = take(w);
        assertEquals("not_seen", r.getString("posture"));
    }

    @Test
    public void unknownWithoutFramesOrCamera() throws Exception {
        PostureWindow w = new PostureWindow();
        assertEquals("unknown", take(w).getString("posture"));
        w.add(1, true);
        assertEquals("unknown", w.take(false).getString("posture"));
    }

    @Test
    public void twoPeopleOnlyWhenMostlyTwo() throws Exception {
        PostureWindow w = new PostureWindow();
        for (int i = 0; i < 10; i++) w.add(i < 3 ? 2 : 1, true);
        assertEquals(1, take(w).getInt("persons"));   // 잠깐 2명으로 잡힌 것은 무시
        for (int i = 0; i < 10; i++) w.add(i < 6 ? 2 : 1, true);
        assertEquals(2, take(w).getInt("persons"));
    }

    @Test
    public void eachTakeStartsANewWindow() throws Exception {
        PostureWindow w = new PostureWindow();
        w.add(1, true);
        take(w);
        assertEquals(0, take(w).getInt("frames"));
    }
}
