package com.humanfall.app.detect;

import android.content.Context;
import android.graphics.Bitmap;
import android.util.Log;
import java.io.Closeable;
import java.util.ArrayList;
import java.util.List;

/**
 * The setup check (is a person seen, whole, in enough light) of one analysed frame, with the masked preview.
 * Used by the running detector (FallPipeline, while its screen is open) and by the test before connecting
 * (SetupTestActivity, through Tester: the same steps as the detector up to the pose, without any fall rule).
 * Nothing leaves the phone: the preview is only shown on the screen.
 */
final class SetupProbe {
    static final String TAG = "SetupProbe";

    static final class Outcome {
        SetupCheck.Result result;
        byte[] preview;   // 사람을 가린 미리보기 JPEG (만들 수 없으면 null)
    }

    private SetupProbe() {
    }

    /** brightness: mean brightness before the low-light correction (whether the room is dark). */
    static Outcome inspect(Bitmap frame, PoseDetector.Frame pose, PoseBridge.People people, double brightness) {
        Outcome o = new Outcome();
        int main = -1, largest = -1;
        for (int i = 0; i < people.boxes.size(); i++) {
            int[] b = people.boxes.get(i);
            int area = (b[2] - b[0]) * (b[3] - b[1]);
            if (area > largest) {
                largest = area;
                main = i;
            }
        }
        boolean whole = main >= 0 && SetupCheck.wholeBody(pose.poses.get(people.sources.get(main)));
        o.result = SetupCheck.of(people.boxes.size(), brightness, whole);
        List<float[]> masks = new ArrayList<>();
        for (int src : people.sources) masks.add(src < pose.masks.size() ? pose.masks.get(src) : null);
        if (main < 0 || masks.contains(null)) return o;
        o.preview = FallPipeline.photoOrNull(() -> Silhouette.render(frame, people.boxes, masks, pose.maskWidth, pose.maskHeight),
                e -> Log.e(TAG, "미리보기 처리 오류", e));
        return o;
    }

    /** Camera frame → setup check only, prepared the way the detector prepares it (size, low-light correction). */
    static final class Tester implements Closeable {
        private final PoseDetector detector;
        private final FrameMath.LowLight lowLight = new FrameMath.LowLight();

        Tester(Context context) {
            detector = new PoseDetector(context);
        }

        Outcome check(Bitmap camera, long nowMs) {
            Bitmap frame = Silhouette.shrink(camera);
            try {
                int w = frame.getWidth(), h = frame.getHeight();
                int[] px = new int[w * h];
                frame.getPixels(px, 0, w, 0, 0, w, h);
                double brightness = SetupCheck.meanBrightness(px);
                if (lowLight.process(px)) {
                    Bitmap lit = Bitmap.createBitmap(px, w, h, Bitmap.Config.ARGB_8888);
                    frame.recycle();
                    frame = lit;
                }
                PoseDetector.Frame pose = detector.detect(frame, nowMs);
                return inspect(frame, pose, PoseBridge.fromFrame(pose.poses, w, h), brightness);
            } finally {
                frame.recycle();
            }
        }

        @Override
        public void close() {
            detector.close();
        }
    }
}
