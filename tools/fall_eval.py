"""Compare the fall rules video by video: legacy (alerts today), v2 (log only) and v3 (fall_logic/v3.py).

Data: the Android-pipeline pose logs of UR Fall and CAUCAFall (eval_output/urfall_android, eval_output/caucafall/
android) and their split.csv (tune / test). Nothing is run on images again.
Scoring is the one of tools/rule_search.py (outcome): a fall video is hit when an alarm comes at or after the fall
start minus 0.5 s, an earlier alarm is a "낙상 전 알림" (counted with the false alarms), any alarm in an everyday
video is a false alarm (one per video).

Frame drop variants (same frames for every rule): "full", "half" (every other frame), "uneven" (keep 1, 2, 1, 3
of every 7 frames ...), "drop40" (40 % dropped at random, fixed seed).

Usage (detection venv, project root):
  venv\\Scripts\\python.exe tools\\fall_eval.py                 tune videos (for building the rule)
  venv\\Scripts\\python.exe tools\\fall_eval.py --split test --second-look
        test videos. They were scored once on 2026-10-29 (tools/rule_test.py); this is a second look and the
        report says so. Runs only once (stops if the result exists).
Output: eval_output/fall_eval_<split>.md and .csv
"""
import argparse
import csv
import json
import os
import random
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fall_logic.legacy import LegacyFallLogic  # noqa: E402
from fall_logic.v2 import FallRuleV2, Params  # noqa: E402
from fall_logic.v3 import FallDetectorV3, ParamsV3  # noqa: E402
from tools import rule_search as rs  # noqa: E402

EO = os.path.join(ROOT, "eval_output")
LOGS = {"urfall": os.path.join(EO, "urfall_android"), "caucafall": os.path.join(EO, "caucafall", "android")}
SPLITS = {"urfall": os.path.join(EO, "urfall_features", "split.csv"), "caucafall": os.path.join(EO, "caucafall", "split.csv")}
FRAME = {"urfall": (640, 480), "caucafall": (640, 424)}   # 안드로이드 방식 분석 크기 (긴 변 640, 4의 배수)
UNSEEN_SHARE = 0.30
VARIANTS = ("full", "half", "uneven", "drop40")
RULES = ("legacy", "v2", "v3")
# v3 에서 더한 부분을 모두 끈 것 = v2 (v2_csv_check 로 기존 v2 결과와 같은지 확인)
V2_ONLY = ParamsV3(gone_seconds=0)


def read_log(source, seq):
    with open(os.path.join(LOGS[source], seq + ".jsonl"), encoding="utf-8") as fp:
        lines = [json.loads(x) for x in fp]
    return [(r["now"], r["boxes"], r["landmarks"]) for r in lines[1:]]


def groups(source):
    with open(SPLITS[source], encoding="utf-8") as fp:
        return {r["sequence"]: r for r in csv.DictReader(fp)}


def keep(frames, variant, seed=20261109):
    if variant == "full":
        return frames
    if variant == "half":
        return frames[::2]
    if variant == "uneven":
        pattern, out, k = (1, 0, 1, 1, 0, 0, 1), [], 0
        for f in frames:
            if pattern[k % len(pattern)]:
                out.append(f)
            k += 1
        return out
    rnd = random.Random(f"{seed}")
    return [f for f in frames if rnd.random() >= 0.4]


def legacy_alarm(frames):
    logic = LegacyFallLogic()
    for now, boxes, lms in frames:
        _, data, _ = logic.update(now, [tuple(b) for b in boxes], lms)
        if data["fall_detected"]:
            return now
    return None


def v3_alarm(frames, size, params):
    det = FallDetectorV3(params)
    for now, boxes, lms in frames:
        det.update(now, size[0], size[1], boxes, lms)
        if det.alarms:
            return det.alarms[0]
    return None


def label_info(seq_split):
    """{sequence: (kind, fall_start, unseen)} from rule_search's loader (features CSV labels)."""
    out = {}
    for s in seq_split:
        s = rs.prepare(s)
        uns = False
        if s["kind"] == "fall":
            idx = [i for i, t in enumerate(s["t"]) if t >= s["fall_start"] - rs.EARLY_TOLERANCE_S]
            uns = sum(s["has"][i] for i in idx) / max(len(idx), 1) < UNSEEN_SHARE
        out[(s["source"], s["sequence"])] = (s["kind"], s["fall_start"], uns, s["frames"][-1][0])
    return out


def adl_group(source, seq, grp):
    if source == "urfall":
        return "UR 눕기(침대·소파·바닥)" if grp == "adl_lying" else "UR 일반 동작"
    return "CAUCA " + seq.rsplit("-", 1)[-1]


def run(split, params=ParamsV3()):
    info = label_info(rs.load("android", split))
    rows = []
    for (source, seq), (kind, start, uns, dur) in sorted(info.items()):
        g = groups(source)[seq]
        frames = read_log(source, seq)
        row = {"source": source, "sequence": seq, "kind": kind, "group": adl_group(source, seq, g["group"]) if kind == "adl" else g["group"],
               "unseen": uns, "seconds": round(dur, 2), "fall_start": start}
        seqd = {"kind": kind, "fall_start": start}
        for v in VARIANTS:
            fr = keep(frames, v)
            alarms = {"legacy": legacy_alarm(fr), "v3": v3_alarm(fr, FRAME[source], params),
                      "v2": v3_alarm(fr, FRAME[source], V2_ONLY)}
            for r in RULES:
                o, d = rs.outcome(seqd, alarms[r])
                row[f"{r}_{v}"] = o
                row[f"{r}_{v}_t"] = None if alarms[r] is None else round(alarms[r], 2)
        rows.append(row)
    return rows


def v2_csv_check(split, rows):
    """v2 computed from the logs here must equal FallRuleV2 on the features CSV (the 2026-10-29 numbers)."""
    diff = []
    for s in rs.load("android", split):
        rule = FallRuleV2(Params())
        for t, a1, h3, b1, c1 in s["frames"]:
            rule.update(t, a1, h3, b1, c1)
        o = rs.outcome(s, rule.alarm)[0]
        mine = next(r for r in rows if r["source"] == s["source"] and r["sequence"] == s["sequence"])["v2_full"]
        if o != mine:
            diff.append((s["sequence"], o, mine))
    return diff


def totals(rows, rule, variant="full"):
    k = f"{rule}_{variant}"
    falls = [r for r in rows if r["kind"] == "fall"]
    vis = [r for r in falls if not r["unseen"]]
    adls = [r for r in rows if r["kind"] == "adl"]
    hours = sum(r["seconds"] for r in adls) / 3600
    fa_adl = sum(1 for r in adls if r[k] == "fa")
    early = sum(1 for r in falls if r[k] == "fa_early")
    delays = [r[k + "_t"] - r["fall_start"] for r in falls if r[k] == "hit"]
    return {"hit": sum(1 for r in falls if r[k] == "hit"), "falls": len(falls),
            "hit_vis": sum(1 for r in vis if r[k] == "hit"), "vis": len(vis),
            "fa": fa_adl, "adls": len(adls), "early": early, "per_hour": fa_adl / hours if hours else 0,
            "delay": statistics.median(delays) if delays else None, "minutes": hours * 60}


def gate(rows):
    """Pass only if v3 keeps recall (all falls and visible falls) at least as high as legacy AND v2, on the full
    frames, and has fewer false alarms (everyday + before-fall) than both."""
    t = {r: totals(rows, r) for r in RULES}
    lost = [r["sequence"] for r in rows if r["kind"] == "fall" and r["v3_full"] != "hit"
            and (r["legacy_full"] == "hit" or r["v2_full"] == "hit")]
    checks = [
        ("재현율(전체) ≥ 지금 방식", t["v3"]["hit"] >= t["legacy"]["hit"]),
        ("재현율(전체) ≥ v2", t["v3"]["hit"] >= t["v2"]["hit"]),
        ("재현율(보이는 낙상) ≥ 지금 방식", t["v3"]["hit_vis"] >= t["legacy"]["hit_vis"]),
        ("재현율(보이는 낙상) ≥ v2", t["v3"]["hit_vis"] >= t["v2"]["hit_vis"]),
        ("오탐(일상+낙상 전) < 지금 방식", t["v3"]["fa"] + t["v3"]["early"] < t["legacy"]["fa"] + t["legacy"]["early"]),
        ("오탐(일상+낙상 전) ≤ v2", t["v3"]["fa"] + t["v3"]["early"] <= t["v2"]["fa"] + t["v2"]["early"]),
    ]
    return checks, lost


def report(split, rows, second_look):
    names = {"legacy": "지금 방식 (알림)", "v2": "v2 (기록만)", "v3": "v3 (새 후보)"}
    lines = [f"# 낙상 규칙 비교: {split} 영상", ""]
    if second_look:
        lines += ["> **두 번째 채점.** 이 시험용 영상은 2026-10-29 에 한 번 채점했고 (tools/rule_test.py), 그 결과를 본 뒤 v3 를 만들었다. "
                  "v3 의 값은 찾는 용 영상만 보고 정했지만, 시험용 오탐의 원인 분석(2026-11-09)은 v3 설계에 영향을 줬으므로 "
                  "이 수치는 **새 영상에서의 성능이 아니다.** 실제 환경 성능은 새 데이터로 다시 확인해야 한다.", ""]
    t0 = totals(rows, "legacy")
    lines += [f"- 낙상 영상 {t0['falls']}개 (사람이 보이는 낙상 {t0['vis']}개), 일상 영상 {t0['adls']}개 = {t0['minutes']:.1f}분",
              "- 오탐 = 일상 영상 중 알림이 난 영상 수. '낙상 전' = 낙상 영상에서 넘어지기 0.5초 전보다 일찍 난 알림",
              "- 이 데이터는 연기한 낙상, 젊은 사람, 카메라 두 곳(사람 키 높이 정면, 천장 모서리) 뿐이다. 실제 집·노인·밤·휴대폰 영상의 성능을 뜻하지 않는다.", ""]
    for v in VARIANTS:
        lines += [f"## 프레임: {v}", "", "| 규칙 | 재현율 전체 | 재현율 보이는 낙상 | 일상 오탐 | 낙상 전 알림 | 일상 1시간당 오탐 | 지연 중앙값 |",
                  "|---|---|---|---|---|---|---|"]
        for r in RULES:
            t = totals(rows, r, v)
            d = "-" if t["delay"] is None else f"{t['delay']:.1f}초"
            lines.append(f"| {names[r]} | {t['hit']}/{t['falls']} | {t['hit_vis']}/{t['vis']} | {t['fa']}/{t['adls']} | {t['early']} | "
                         f"{t['per_hour']:.0f} | {d} |")
        lines.append("")
    checks, lost = gate(rows)
    lines += ["## 통과 기준 (프레임 전체)", ""] + [f"- {'통과' if ok else '**실패**'}: {name}" for name, ok in checks]
    lines += ["", "지금 방식이나 v2 가 잡았는데 v3 가 놓친 낙상: " + (", ".join(lost) if lost else "없음"), ""]
    lines += ["## 일상 동작 종류별 오탐 (프레임 전체)", "", "| 종류 | 영상 | 지금 방식 | v2 | v3 |", "|---|---|---|---|---|"]
    for grp in sorted({r["group"] for r in rows if r["kind"] == "adl"}):
        sub = [r for r in rows if r["kind"] == "adl" and r["group"] == grp]
        lines.append(f"| {grp} | {len(sub)} | " + " | ".join(str(sum(1 for r in sub if r[f'{x}_full'] == 'fa')) for x in RULES) + " |")
    lines += ["", "## 영상별 (프레임 전체, 괄호 = 알림 시각 초)", "", "| 영상 | 종류 | 넘어지기 시작 | 지금 방식 | v2 | v3 |", "|---|---|---|---|---|---|"]
    for r in rows:
        cell = lambda x: f"{r[x + '_full']}" + (f" ({r[x + '_full_t']})" if r[x + "_full_t"] is not None else "")  # noqa: E731
        st = "-" if r["fall_start"] is None else f"{r['fall_start']:.2f}"
        lines.append(f"| {r['sequence']} | {r['kind']}{' (사람 거의 안 보임)' if r['unseen'] else ''} | {st} | {cell('legacy')} | {cell('v2')} | {cell('v3')} |")
    return "\n".join(lines) + "\n"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="tune", choices=("tune", "test"))
    ap.add_argument("--second-look", action="store_true")
    a = ap.parse_args()
    out = os.path.join(EO, f"fall_eval_{a.split}")
    if a.split == "test":
        if not a.second_look:
            raise SystemExit("시험용 영상은 --second-look 을 붙여야 채점합니다 (2026-10-29 에 한 번 채점함).")
        if os.path.exists(out + ".md"):
            raise SystemExit(f"시험용 두 번째 채점은 한 번만 합니다. 이미 있음: {out}.md")
    rows = run(a.split)
    diff = v2_csv_check(a.split, rows)
    if diff:
        raise SystemExit(f"v2 를 로그에서 다시 계산한 결과가 기존 v2 와 다름 ({len(diff)}개): {diff[:5]}")
    text = report(a.split, rows, a.split == "test")
    with open(out + ".md", "w", encoding="utf-8") as fp:
        fp.write(text)
    with open(out + ".csv", "w", encoding="utf-8", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(text)


if __name__ == "__main__":
    main()
