"""fall_logic/v3.py (candidate, not used by the app): made-up frames at 30 fps in a 640x480 frame."""
import unittest

from fall_logic.v3 import FallDetectorV3, ParamsV3, person
from tests.pose_builders import LYING_HEAD_LEFT, STANDING_FRONT

FPS = 30
W, H = 640, 480
STAND_BOX = (300, 100, 380, 400)    # 선 사람: 엉덩이 y 250, 몸통 75 px
LIE_BOX = (260, 280, 460, 380)      # 같은 자리 아래에 누운 사람: 엉덩이 y 330 (몸통 1.07개 내려옴), 화면 아래 끝은 아님
EDGE_BOX = (260, 370, 460, 470)     # 화면 아래 끝(480의 85% = 408 아래)에 걸쳐 누운 사람
PHANTOM_BOX = (20, 200, 80, 470)    # 다른 곳에 가만히 있는 '사람' (가구를 잘못 잡은 경우)
STAND = ([STAND_BOX], [STANDING_FRONT])
LIE = ([LIE_BOX], [LYING_HEAD_LEFT])
EDGE = ([EDGE_BOX], [LYING_HEAD_LEFT])
NOBODY = ([], [])


def run(frames, params=ParamsV3()):
    det = FallDetectorV3(params)
    for i, (boxes, lms) in enumerate(frames):
        det.update(i / FPS, W, H, boxes, lms)
    return det


def with_phantom(frame):
    boxes, lms = frame
    return (list(boxes) + [PHANTOM_BOX], list(lms) + [STANDING_FRONT])


class ValuesTest(unittest.TestCase):
    def test_standing_and_lying_values(self):
        s, lie = person(STAND_BOX, STANDING_FRONT), person(LIE_BOX, LYING_HEAD_LEFT)
        self.assertAlmostEqual(s["a1"], 90.0)
        self.assertAlmostEqual(s["h3"], 3.0)
        self.assertLess(lie["a1"], 40.0)
        self.assertAlmostEqual((lie["hip"][1] - s["hip"][1]) / s["torso"], 80 / 75)


class SameAsV2Test(unittest.TestCase):
    # v3 의 (A)(B) 가 v2 와 같다는 것은 실제 영상 161개에서 tools/fall_eval.py 가 확인 (v2_csv_check)
    def test_staying_down_alarms_through_v2_parts_at_the_same_time(self):
        frames = [STAND] * 30 + [LIE] * 40
        with_c, without_c = run(frames), run(frames, ParamsV3(gone_seconds=0))
        self.assertEqual(with_c.parts, ["A/B"])
        self.assertEqual(with_c.alarms, without_c.alarms)


class WentDownThenGoneTest(unittest.TestCase):
    def test_went_down_lay_two_frames_then_out_of_view(self):
        det = run([STAND] * 30 + [LIE] * 2 + [NOBODY] * 40)
        self.assertEqual(det.parts, ["C"])
        self.assertAlmostEqual(det.alarms[0], 31 / FPS + 1.0)      # 마지막으로 보인 프레임 + 1초 (61번째 프레임)

    def test_v2_alone_misses_it(self):
        self.assertEqual(run([STAND] * 30 + [LIE] * 2 + [NOBODY] * 40, ParamsV3(gone_seconds=0)).alarms, [])

    def test_only_disappearing_does_not_count(self):
        self.assertEqual(run([STAND] * 30 + [NOBODY] * 60).alarms, [])

    def test_one_low_frame_is_not_enough(self):
        self.assertEqual(run([STAND] * 30 + [LIE] + [NOBODY] * 40).alarms, [])

    def test_one_frame_at_the_bottom_edge_is_enough(self):
        det = run([STAND] * 30 + [EDGE] + [NOBODY] * 40)
        self.assertEqual(det.parts, ["C"])

    def test_coming_back_within_the_wait_cancels(self):
        self.assertEqual(run([STAND] * 30 + [LIE] * 2 + [NOBODY] * 20 + [STAND] * 60).alarms, [])

    def test_anybody_else_in_view_cancels(self):
        # 알려진 한계: 다른 곳의 가짜 '사람'이 계속 보이면 (C) 는 기다림을 끝내지 못함 (시험용 fall-13)
        frames = [with_phantom(f) for f in [STAND] * 30 + [LIE] * 2 + [NOBODY] * 40]
        self.assertEqual(run(frames).alarms, [])


if __name__ == "__main__":
    unittest.main()
