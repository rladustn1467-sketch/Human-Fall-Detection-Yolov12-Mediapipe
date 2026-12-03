"""Posture reports during an incident (4단계, PostureWindow + posture.py) on the emulator.

A spare detector phone gets UR Fall fall-02's lying frames as its camera, again and again every 0.3 s (like a person
lying in view; the app's rule sees the fall at once). Checks: the fall itself is stored as lying and nothing else is
sent before it; the phone starts reporting about every 10 s without waiting for its 60 s signal; the family sees
"누운 자세 확인" and the confirmed lying stretch grows; when the phone stops (app closed) the family sees
"현재 상태 미확인" after 20 s; after the family closes the incident the signal goes back to 60 s and reports stop.
The status-signal override of the other emulator tests is NOT used here.

Needs: emulator on, debug APK built for http://localhost:8012/app/next/, server venv, UR Fall frames (outside the repo).
Clears the app's data on the emulator.
  python tools/e2e/run_posture_emulator.py
"""
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from common import CopyServer
from run_emulator import ACTIVITY, APK, PKG, PORT, Person, adb, check, copy_frames, reset_app, results, wait

DATA = Path(__file__).resolve().parents[3] / "datasets/urfall/rgb"
FALL = DATA / "fall-02-cam0-rgb"
LYING = [FALL / f"fall-02-cam0-rgb-{n:03d}.png" for n in range(95, 111)]   # 앱 규칙으로 누운 자세인 프레임 (UR Fall 라벨 1)


def photos():
    out = Path(tempfile.mkdtemp(prefix="fd_posture_")) / "video"
    out.mkdir()
    for f in LYING:
        shutil.copy(f, out / f.name)
    return out


def rows(server):
    c = sqlite3.connect(server.db_path, timeout=10)
    try:
        return c.execute("SELECT posture, source, observed_at FROM incident_posture ORDER BY id").fetchall()
    finally:
        c.close()


def open_incident(person):
    incs = [i for i in person.state()["incidents"] if i["status"] not in ("closed", "reported")]
    return incs[0] if incs else None


def posture_of(person):
    return (open_incident(person) or {}).get("posture") or {}


def main():
    if "emulator-" not in adb("devices"):
        raise SystemExit("에뮬레이터가 켜져 있지 않아요.")
    if not all(f.is_file() for f in LYING):
        print("SKIP 낙상 영상(UR Fall)이 없어 시험할 수 없어요")
        return 0
    frames_dir = photos()
    with CopyServer(PORT) as server:
        adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        print("설치:", adb("install", "-r", str(APK)).strip()[-10:], flush=True)
        a = Person(server.base, "자세에이")
        invite = a.call("POST", "/api/v2/groups")[1]["state"]["groups"][0]["invite"]["code"]
        home = a.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})[1]["state"]["homes"][0]["id"]
        b = Person(server.base, "자세가족비")
        b.call("POST", "/api/v2/groups/join", {"code": invite})
        b.call("POST", "/api/v2/me/onboarded", {"onboarded": True})
        code = a.call("POST", f"/api/v2/homes/{home}/devices/pairing", {"type": "phone", "location": "거실"})[1]["pairing"]["code"]
        try:
            reset_app()
            adb("shell", "dumpsys", "deviceidle", "whitelist", f"+{PKG}")
            frames = copy_frames(frames_dir)
            adb("logcat", "-c")
            adb("shell", "am", "start", "-n", ACTIVITY, "--es", "server", f"http://localhost:{PORT}", "--es", "mode", "dedicated",
                "--es", "code", code, "--es", "mock_frames_dir", frames)   # 사진 반복 (0.3초마다). 상태 신호 간격은 서버가 정함
            check("감지 폰 연결", wait(lambda: bool(a.state()["devices"]), 30))
            check("낙상 → 서버 사고", wait(lambda: open_incident(a) is not None, 120, 2))
            first = rows(server)
            check("낙상 자체를 누운 자세로 기록, 그 전에는 보고 없음", first[:1] and first[0][:2] == ("lying", "fall_event"), first[:3])
            check("낙상 뒤 60초를 기다리지 않고 자세 보고 시작", wait(lambda: any(r[1] == "heartbeat" for r in rows(server)), 25, 1))
            check("가족 화면 값: 누운 자세 확인", wait(lambda: posture_of(b).get("current") == "lying", 30, 2), posture_of(b))
            wait(lambda: len([r for r in rows(server) if r[1] == "heartbeat"]) >= 4, 60, 2)
            beats = [r for r in rows(server) if r[1] == "heartbeat"]
            gaps = [round((y[2] - x[2]) / 1000) for x, y in zip(beats, beats[1:])]
            check("약 10초마다 보고", gaps and all(8 <= g <= 13 for g in gaps), gaps)
            check("보고한 자세가 모두 누운 자세", all(r[0] == "lying" for r in beats), [r[0] for r in beats])
            runs = posture_of(b).get("lyingRuns") or []
            check("누운 자세 확인 구간이 이어짐 (30초 이상)", runs and runs[0][1] - runs[0][0] >= 30_000, runs)
            adb("shell", "am", "force-stop", PKG)   # 감지 폰이 멈춤 (보고가 끊김)
            check("보고가 끊기면 20초 뒤 '현재 상태 미확인'", wait(lambda: posture_of(b).get("current") == "unknown", 40, 3), posture_of(b))
            check("마지막 누운 자세 시각은 남음", bool(posture_of(b).get("lastLyingAt")))
            # 가족은 60초 알림 뒤에만 맡을 수 있음: 그때까지 기다림 (2026-12-03 시험이 60초 직전에 눌러 409, 기대값은 그대로)
            wait(lambda: (open_incident(b) or {}).get("status") != "detected", 60, 2)
            inc = open_incident(b)
            st1 = b.call("POST", f"/api/v2/incidents/{inc['id']}/take-over")[0]
            st2 = b.call("POST", f"/api/v2/incidents/{inc['id']}/close")[0]
            check("가족이 맡고 종료", (st1, st2) == (200, 200), (st1, st2, inc["status"]))
            # 감지 다시 시작: 에뮬레이터 기본 카메라 (사람 없음. 누운 사진을 다시 넣으면 새 낙상이 되므로)
            adb("shell", "am", "start", "-n", ACTIVITY)
            time.sleep(8)
            n = len(rows(server))
            time.sleep(25)
            check("사고가 끝나면 보고를 멈춤", len(rows(server)) == n and open_incident(b) is None, len(rows(server)) - n)
        finally:
            adb("shell", "am", "force-stop", PKG)
            check("앱 크래시 없음", f"Process: {PKG}," not in adb("logcat", "-d", "-v", "raw", "-s", "AndroidRuntime:E"))
            shutil.rmtree(frames_dir.parent, ignore_errors=True)
    failed = sum(line.startswith("FAIL") for line in results)
    print(f"{sum(line.startswith('PASS') for line in results)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
