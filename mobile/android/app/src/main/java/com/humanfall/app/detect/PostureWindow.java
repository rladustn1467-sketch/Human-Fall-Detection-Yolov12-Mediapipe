package com.humanfall.app.detect;

import org.json.JSONException;
import org.json.JSONObject;

/**
 * Posture during an open incident (4단계): what the frames between two status signals (about 10 s) showed.
 *
 * One frame's posture flips a lot while a person lies on the floor (UR Fall, Android pipeline: 176 flips a minute),
 * so the report is a majority over the window:
 *   unknown   camera not working, or no frame analysed
 *   not_seen  nobody found in more than half of the frames
 *   lying     the fall posture in at least half of the frames where someone was found
 *   not_lying otherwise (NOT shown to the family: a person lying on the floor often gives this, 사용자 결정 2026-11-16)
 * persons: 2 when two or more people were found in at least half of those frames, else 0/1 (one frame's count
 * flickers too). Only counts leave the phone, never pictures or joints.
 */
final class PostureWindow {
    private int frames, seen, lying, multi;

    synchronized void add(int persons, boolean fallPosture) {
        frames++;
        if (persons <= 0) return;
        seen++;
        if (fallPosture) lying++;
        if (persons >= 2) multi++;
    }

    /** The summary since the last call, then starts a new window. */
    synchronized JSONObject take(boolean cameraOk) {
        String posture;
        if (!cameraOk || frames == 0) posture = "unknown";
        else if (seen * 2 < frames) posture = "not_seen";
        else if (lying * 2 >= seen) posture = "lying";
        else posture = "not_lying";
        int persons = seen == 0 ? 0 : multi * 2 >= seen ? 2 : 1;
        JSONObject out = new JSONObject();
        try {
            out.put("posture", posture);
            out.put("persons", persons);
            out.put("frames", frames);
        } catch (JSONException e) {
            // org.json 은 문자열·숫자 값에서 실패하지 않음
        }
        frames = seen = lying = multi = 0;
        return out;
    }
}
