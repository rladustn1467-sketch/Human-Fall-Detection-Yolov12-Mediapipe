"""How stable is the app's per-frame fall posture while a person lies on the floor? (4단계 조사)

Input: the Android-pipeline pose logs of tools/urfall_record_android.py (eval_output/urfall_android/*.jsonl) and the
UR Fall labels (1 = lying on the ground, 0 = falling, -1 = not lying). Nothing is run on images again.
Per frame: posture = any person's legacy features satisfy the app's fall-posture rule; persons = boxes found.
Prints, per label: the share of frames with the fall posture and with nobody found; how often the per-frame posture
flips while labelled lying; and how a 2-second window majority (the idea behind the app's PostureWindow) agrees.
Results are in research_notes/낙상 후 대응 기능 설계/step4_posture.md.

Usage (from the project root): python tools/urfall_posture_stability.py [--dataset <UR Fall folder>]
"""
import argparse
import json
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from fall_logic.features import compute_legacy_features  # noqa: E402
from fall_logic.rules import is_legacy_fall_posture  # noqa: E402
from tools.urfall_score import load_labels  # noqa: E402

LOGS = os.path.join(ROOT, "eval_output", "urfall_android")
WIN = 60   # 2 s at 30 fps


def frames(seq):
    with open(os.path.join(LOGS, seq + ".jsonl"), encoding="utf-8") as fp:
        rows = [json.loads(line) for line in fp]
    header, prev, out = rows[0], [], []
    for r in rows[1:]:
        if r.get("type") != "frame":
            continue
        post = False
        for lms in r["landmarks"]:
            if lms is None:
                continue
            f = compute_legacy_features([tuple(x) for x in lms], prev, r["now"])
            if f and is_legacy_fall_posture(f, header["angle_threshold"]):
                post = True
        out.append((r["index"] + 1, r["now"], post, len(r["boxes"])))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=os.path.join(os.path.dirname(ROOT), "datasets", "urfall"))   # 저장소 밖 (humanfall/datasets)
    labels = load_labels(ap.parse_args().dataset)
    per_label = defaultdict(lambda: [0, 0, 0])
    flips, secs = 0, 0.0
    win = {th: defaultdict(lambda: [0, 0]) for th in (0.3, 0.5, 0.7)}
    for seq in sorted(s[:-6] for s in os.listdir(LOGS) if s.endswith(".jsonl")):
        lab = labels.get(seq, {})
        fr = frames(seq)
        last = None
        for no, _t, post, n in fr:
            label = lab.get(no)
            if label is None:
                continue
            c = per_label[label]
            c[0] += 1
            c[1] += post
            c[2] += n == 0
            if label == 1:
                flips += last is not None and post != last
                secs += 1 / 30
                last = post
            else:
                last = None
        for i in range(0, len(fr) - WIN + 1, WIN):
            chunk = [x for x in fr[i:i + WIN] if lab.get(x[0]) is not None]
            if len(chunk) < WIN * 0.8:
                continue
            ls = [lab[x[0]] for x in chunk]
            maj = max(set(ls), key=ls.count)
            seen = [x for x in chunk if x[3] > 0]
            share = sum(x[2] for x in seen) / len(seen) if seen else 0
            for th in win:
                win[th][maj][0] += 1
                win[th][maj][1] += bool(seen) and share >= th
    print("label  frames  fall-posture share  nobody share")
    for label in sorted(per_label):
        n, p, z = per_label[label]
        print(f"  {label:>2}  {n:6d}  {p / n:.3f}  {z / n:.3f}")
    print(f"flips while lying: {flips} in {secs:.0f} s = {flips / secs * 60:.1f}/min")
    for th in win:
        print(f"2-s majority >= {th}: " + ", ".join(f"label {k}: {w[1]}/{w[0]} lying" for k, w in sorted(win[th].items())))


if __name__ == "__main__":
    main()
