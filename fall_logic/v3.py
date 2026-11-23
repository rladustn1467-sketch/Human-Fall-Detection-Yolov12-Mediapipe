"""Fall rule v3 (candidate): rule v2 (fall_logic/v2.py) unchanged, plus part (C) "went down, then out of view".

Why (docs/fall_rule_v3.md): v2 cuts most false alarms of the rule that sends alerts today (legacy), but misses falls
that legacy catches because the pose model loses the person during or right after the fall (lying on the floor seen
from above, or cut off at the bottom edge). (C) catches those, but only with evidence about the same person going
down; a person who only disappears never counts.

Input per frame (as the Android app has it): time in seconds, frame width and height in pixels, person boxes in
frame pixels and each box's 33 landmarks as fractions of the box ([x, y, z, visibility]). Per-person values are
v2's (V2Features / tools/urfall_features.py: frame pixels, joints with visibility >= 0.5):
  a1 body line angle against the horizontal, h3 head height above the ankles in torso lengths, b1 box width/height,
  C1 the main person's downward hip speed over 0.25 s (time based, against the main person of that earlier frame).
The main person is the one whose visible joints span the largest area. (A) and (B) are FallRuleV2 with v2's values,
fed exactly what V2Features gives, so v3 alarms whenever v2 alarms.

(C) needs tracking: each box is matched to a track (largest overlap IoU >= track_iou first, then the nearest centre
within track_center x the track's longer box side; a track not seen for track_gap seconds ends). For one track, all of:
  - "upright": the last frame where it stood (a1 >= upright_angle and h3 >= upright_head);
  - "went down": after that its hip came down at least down_descent torso lengths (torso of the upright frame) and
    its own largest downward hip speed (same track, 0.25 s, time based) reached down_speed;
  - "lying or at the bottom edge": after the upright frame it had at least down_frames low frames (a1 < low_angle
    or h3 < low_head, v2's values) or its box reached the bottom down_edge part of the frame;
  - all of that within down_window seconds after the upright frame;
  - then that track is not seen and nobody at all is found for gone_seconds (anybody seen cancels it).
  Alarm time = last frame of that track + gone_seconds.
After an alarm, like FallAlertsV2: nothing more while the person stays down; once the main person's frames are not
wide for up_seconds, everything starts over.

Values of (C): chosen on the tune videos only (tools/fall_eval.py), see docs/fall_rule_v3.md.
Pure Python, no other packages, so it can be ported to the Android app like FallRuleV2.
"""
from dataclasses import dataclass, field
import math

from fall_logic.v2 import FallRuleV2, Params, UP_SECONDS

VIS_MIN = 0.5
NOSE, L_SH, R_SH, L_HIP, R_HIP, L_ANK, R_ANK = 0, 11, 12, 23, 24, 27, 28
MIN_JOINTS_FOR_EXTENT = 5
DESCENT_SECONDS = 0.25
DESCENT_TOLERANCE = 0.1
TIME_TIE = 1e-9


@dataclass(frozen=True)
class ParamsV3:
    rule: Params = field(default_factory=Params)   # v2 의 값 그대로 ((A), (B), 낮은 자세 기준)
    track_iou: float = 0.2          # 이 이상 겹치면 같은 사람
    track_center: float = 0.6       # 겹치지 않으면: 중심 거리 / 그 추적 상자의 긴 변 이하면 같은 사람
    track_gap: float = 1.0          # 초. 이만큼 안 보이면 추적 끝
    upright_angle: float = 60.0     # (C) 서 있음: 몸 선 각도 이상
    upright_head: float = 1.5       # (C) 서 있음: 머리가 발목보다 몸통 길이로 이만큼 이상 위
    down_descent: float = 0.5       # (C) 서 있던 때보다 엉덩이가 몸통 길이로 이만큼 내려옴
    down_speed: float = 1.5         # (C) 그 사이 같은 사람의 하강 속도 최댓값 (몸통 길이/초)
    down_frames: int = 2            # (C) 그 뒤 낮은 자세 프레임 수
    down_edge: float = 0.15         # (C) 또는 상자 아래 끝이 화면 아래 이 비율 안
    down_window: float = 2.0        # (C) 서 있던 때부터 이 시간 안에 위 조건이 모두
    gone_seconds: float = 1.0       # (C) 그 뒤 아무도 안 보이는 시간 (0 = (C) 끔 = v2 와 같음)


def _visible(p, i):
    return p[i][2] >= VIS_MIN


def _midpoint(p, a, b):
    seen = [p[i] for i in (a, b) if _visible(p, i)]
    if not seen:
        return None
    return (sum(q[0] for q in seen) / len(seen), sum(q[1] for q in seen) / len(seen))


def _line_angle(p, q):
    if p is None or q is None:
        return None
    dx, dy = abs(q[0] - p[0]), abs(q[1] - p[1])
    if dx == 0 and dy == 0:
        return None
    return math.degrees(math.atan2(dy, dx))


def person(box, landmarks):
    """One person's values in frame pixels (same as V2Features.person / urfall_features.person_geometry)."""
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    p = [(x1 + lm[0] * w, y1 + lm[1] * h, lm[3]) for lm in landmarks]
    sh, hip, ank = _midpoint(p, L_SH, R_SH), _midpoint(p, L_HIP, R_HIP), _midpoint(p, L_ANK, R_ANK)
    nose = (p[NOSE][0], p[NOSE][1]) if _visible(p, NOSE) else None
    torso = None
    if sh is not None and hip is not None:
        torso = math.hypot(hip[0] - sh[0], hip[1] - sh[1])
        if torso < 1.0:
            torso = None
    vis = [(q[0], q[1]) for q in p if q[2] >= VIS_MIN]
    area = 0.0
    if len(vis) >= MIN_JOINTS_FOR_EXTENT:
        xs, ys = [q[0] for q in vis], [q[1] for q in vis]
        area = (max(xs) - min(xs)) * (max(ys) - min(ys))
    return {"box": tuple(box), "a1": _line_angle(sh, ank),
            "h3": (ank[1] - nose[1]) / torso if ank and nose and torso else None,
            "b1": w / h if h > 0 else None, "torso": torso, "hip": hip, "area": area,
            "center": ((x1 + x2) / 2, (y1 + y2) / 2)}


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


class _Track:
    def __init__(self, tid, t, g):
        self.id = tid
        self.last_t = t
        self.g = g
        self.hist = []            # [(t, hip, torso)] 최근 0.35초 (같은 사람 속도용)
        self.up = None            # (C) 마지막으로 서 있던 (시각, 엉덩이 y, 몸통)
        self.max_speed = None     # (C) 그 뒤 같은 사람 하강 속도 최댓값
        self.max_hip = None       # (C) 그 뒤 가장 낮은 엉덩이 y
        self.low_frames = 0       # (C) 그 뒤 낮은 자세 프레임 수
        self.edge = False         # (C) 그 뒤 화면 아래쪽에 닿음
        self.ready_t = None       # (C) 조건을 모두 채운 시각


class FallDetectorV3:
    """Feed every frame in time order with update(); returns the alarm time on the frame it alarms, else None.
    alarms holds every alarm time, parts the part of each alarm ("A/B" = v2, "C"); last holds the main person's
    (a1, h3, b1, c1) of the last frame (for the log)."""

    def __init__(self, params=ParamsV3(), up_seconds=UP_SECONDS):
        self.p = params
        self.up_seconds = up_seconds
        self.rule = FallRuleV2(params.rule)
        self.alarms = []
        self.parts = []
        self.last = (None, None, None, None)
        self._tracks = []
        self._next_id = 0
        self._first_t = None
        self._down = False
        self._up_start = self._up_last = None
        self._gone = None             # (C): (추적, 그 추적이 마지막으로 보인 시각)
        self._mains = []              # 주 인물 기록 [(시각, 주 인물 또는 None)] (v2 의 C1)

    # ---- 추적 ----
    def _match(self, t, people):
        p = self.p
        self._tracks = [tr for tr in self._tracks if t - tr.last_t <= p.track_gap]
        pairs = sorted(((iou(g["box"], tr.g["box"]), i, tr.id, tr) for i, g in enumerate(people) for tr in self._tracks),
                       key=lambda x: (-x[0], x[1], x[2]))
        used_p, used_t, out = set(), set(), {}
        for v, i, _, tr in pairs:
            if v < p.track_iou or i in used_p or tr.id in used_t:
                continue
            used_p.add(i)
            used_t.add(tr.id)
            out[i] = tr
        for i, g in enumerate(people):
            if i in used_p:
                continue
            best, best_d = None, None
            for tr in self._tracks:
                if tr.id in used_t:
                    continue
                b = tr.g["box"]
                d = math.hypot(g["center"][0] - tr.g["center"][0], g["center"][1] - tr.g["center"][1])
                if d <= p.track_center * max(b[2] - b[0], b[3] - b[1]) and (best_d is None or d < best_d):
                    best, best_d = tr, d
            if best is None:
                best = _Track(self._next_id, t, g)
                self._next_id += 1
                self._tracks.append(best)
            used_t.add(best.id)
            out[i] = best
        return out

    def _speed(self, hist, t, g):
        """Hip speed over 0.25 s against the entry of hist closest in time (as V2Features), torso lengths/s."""
        if t - self._first_t < DESCENT_SECONDS - TIME_TIE:
            return None
        target, best, best_d = t - DESCENT_SECONDS, None, DESCENT_TOLERANCE
        for h in reversed(hist):
            if h[0] < target - DESCENT_TOLERANCE - TIME_TIE:
                break
            d = abs(h[0] - target)
            if d <= best_d + TIME_TIE:
                best, best_d = h, min(d, best_d)
        if best is None or g["hip"] is None or best[1] is None or not best[2] or t - best[0] <= 0:
            return None
        return (g["hip"][1] - best[1][1]) / best[2] / (t - best[0])

    def _is_low(self, g):
        r = self.p.rule
        return (g["a1"] is not None and g["a1"] < r.low_angle) or (g["h3"] is not None and g["h3"] < r.low_head)

    def _track_frame(self, tr, t, height, g, speed):
        """(C) bookkeeping for one seen frame of a track."""
        p = self.p
        if g["a1"] is not None and g["a1"] >= p.upright_angle and g["h3"] is not None and g["h3"] >= p.upright_head \
                and g["hip"] is not None and g["torso"]:
            tr.up = (t, g["hip"][1], g["torso"])
            tr.max_speed, tr.max_hip, tr.low_frames, tr.edge, tr.ready_t = None, None, 0, False, None
            return
        if tr.up is None or t - tr.up[0] > p.down_window:
            return
        if speed is not None:
            tr.max_speed = speed if tr.max_speed is None else max(tr.max_speed, speed)
        if g["hip"] is not None:
            tr.max_hip = g["hip"][1] if tr.max_hip is None else max(tr.max_hip, g["hip"][1])
        if self._is_low(g):
            tr.low_frames += 1
        if g["box"][3] >= height * (1 - p.down_edge):
            tr.edge = True
        if tr.ready_t is None and tr.max_speed is not None and tr.max_speed >= p.down_speed \
                and tr.max_hip is not None and (tr.max_hip - tr.up[1]) / tr.up[2] >= p.down_descent \
                and (tr.low_frames >= p.down_frames or tr.edge):
            tr.ready_t = t

    # ---- 한 프레임 ----
    def update(self, t, width, height, boxes, landmarks):
        if self._first_t is None:
            self._first_t = t
        people = [person(b, lm) for b, lm in zip(boxes, landmarks) if lm]
        matched = self._match(t, people)
        keep = t - DESCENT_SECONDS - DESCENT_TOLERANCE - TIME_TIE
        main = None
        for i, g in enumerate(people):
            tr = matched[i]
            speed = self._speed(tr.hist, t, g)              # 같은 사람 (C 용)
            tr.g, tr.last_t = g, t
            self._track_frame(tr, t, height, g, speed)
            tr.hist = [h for h in tr.hist + [(t, g["hip"], g["torso"])] if h[0] >= keep]
            if main is None or g["area"] > main["area"]:   # 같으면 앞사람 (V2Features 와 같음)
                main = g
        # (A)(B) 의 C1 은 v2 와 똑같이: 0.25초 전 프레임의 주 인물과 비교
        c1 = None
        if main is not None:
            c1 = self._speed([(mt, m["hip"] if m else None, m["torso"] if m else None) for mt, m in self._mains], t, main)
        self._mains = [m for m in self._mains + [(t, main)] if m[0] >= keep]
        return self._decide(t, main, c1, bool(people))

    def _decide(self, t, main, c1, anybody):
        p = self.p
        a1, h3, b1 = (main["a1"], main["h3"], main["b1"]) if main else (None, None, None)
        self.last = (a1, h3, b1, c1)
        has_value = a1 is not None or h3 is not None or b1 is not None
        wide = self.rule.is_wide(a1, h3, b1)
        if not self._down:
            fired, part = self.rule.update(t, a1, h3, b1, c1), "A/B"
            if fired is None:
                fired, part = self._check_gone(t, anybody), "C"
            if fired is not None:
                self.alarms.append(fired)
                self.parts.append(part)
                self._down = True
                self._up_start = None
            return fired
        # 알린 뒤: 일어났는지만 봄 (FallAlertsV2 와 같음)
        if has_value and not wide:
            if self._up_start is None or t - self._up_last > p.rule.gap_seconds:
                self._up_start = t
            self._up_last = t
            if self._up_last - self._up_start >= self.up_seconds:
                self._reset()
        elif has_value:
            self._up_start = None
        return None

    def _reset(self):
        self.rule = FallRuleV2(self.p.rule)
        self._down = False
        self._up_start = None
        self._gone = None
        for tr in self._tracks:
            tr.up, tr.ready_t = None, None

    def _check_gone(self, t, anybody):
        """(C): a track that went down is not seen any more and nobody is found for gone_seconds."""
        p = self.p
        if p.gone_seconds <= 0:
            return None
        if anybody:
            self._gone = None
            return None
        if self._gone is None:
            cands = [tr for tr in self._tracks if tr.ready_t is not None and tr.last_t < t]
            if not cands:
                return None
            tr = max(cands, key=lambda x: x.last_t)
            self._gone = (tr, tr.last_t)
        tr, last_t = self._gone
        if t - last_t >= p.gone_seconds - TIME_TIE:
            return t
        return None
