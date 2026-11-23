"""Injury questions on the detector phone (2-2단계, FallQuestionActivity + server injury.py) on the emulator.

A spare detector phone (paired with a code, no login) plays a recorded fall through the real pipeline while its screen
is OFF and LOCKED with a PIN. Checks: the question screen turns the screen on over the lock screen (the phone stays
locked), an answer reaches the server as 'detector phone', '괜찮아요' on the own phone stops the detector questions;
with the full-screen permission denied no screen is opened over the lock (notification only), the detector screen says
so, and the own phone gets the questions after 30 s; a warning answer raises the incident to 'help'.

Needs: emulator on, debug APK built for http://localhost:8012/app/next/, server venv, UR Fall frames (dataset outside
the repo). Clears the app's data and sets/clears a test PIN (1234) on the emulator.
  python tools/e2e/run_detector_questions.py
"""
import shutil
import sys
import tempfile
import time
from pathlib import Path

from common import CopyServer
from run_emulator import (APK, PKG, PORT, Person, adb, button_center, check, copy_frames, reset_app, results, screen, service_running, start,
                          tap, wait)

DATA = Path(__file__).resolve().parents[3] / "datasets/urfall/rgb"
FALL = DATA / "fall-02-cam0-rgb"
EMPTY = DATA / "adl-01-cam0-rgb" / "adl-01-cam0-rgb-001.png"   # 사람 없는 방 (낙상 전 시간 벌기)
PIN = "1234"


def video_with_lead_in(seconds=12, fps=30):
    """빈 방 사진 n초 + 낙상 영상. 파일 이름의 번호가 영상 속 시각 (DetectionService 시험용 영상 입력)."""
    out = Path(tempfile.mkdtemp(prefix="fd_fall_")) / "video"
    out.mkdir()
    lead = seconds * fps
    for i in range(lead):
        shutil.copy(EMPTY, out / f"f{i + 1:05d}.png")
    for j, f in enumerate(sorted(FALL.glob("*.png"))):
        shutil.copy(f, out / f"f{lead + j + 1:05d}.png")
    return out


def resumed(name):
    out = adb("shell", "dumpsys", "activity", "activities")
    line = next((l for l in out.splitlines() if "topResumedActivity" in l or "mResumedActivity" in l), "")
    return name in line


def awake():
    return "mWakefulness=Awake" in adb("shell", "dumpsys", "power")


def keyguard_showing():
    out = adb("shell", "dumpsys", "activity", "activities")
    return "mKeyguardShowing=true" in out.replace(" ", "")


def unlock():
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    time.sleep(1)
    adb("shell", "wm", "dismiss-keyguard")
    time.sleep(1)
    adb("shell", "input", "text", PIN)
    adb("shell", "input", "keyevent", "KEYCODE_ENTER")
    time.sleep(2)


def sleep_screen():
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    time.sleep(1)
    adb("shell", "input", "keyevent", "KEYCODE_SLEEP")
    time.sleep(2)


DUMP = Path(tempfile.gettempdir()) / "fd_lock_notification.xml"   # 알림을 못 펼쳤을 때 화면 구조 (원인 확인용)


def expand_notification():
    """잠금 화면의 접힌 알림을 펼침: 알림의 펼침 단추(expand_button)를 누르고, 없으면 알림을 아래로 끎."""
    import re
    import xml.etree.ElementTree as ET
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
    xml = adb("shell", "cat", "/sdcard/ui.xml")
    nodes = list(ET.fromstring(xml[xml.index("<"):]).iter("node")) if "<" in xml else []
    btn = next((n for n in nodes if (n.get("resource-id") or "").endswith("expand_button")), None)
    if btn is not None:
        x1, y1, x2, y2 = map(int, re.findall(r"\d+", btn.get("bounds")))
        adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
    else:
        x, y = button_center("숨쉬기 힘들거나", exact=False)
        adb("shell", "input", "swipe", x, y, x, str(int(y) + 400), "300")
    time.sleep(1.5)


def open_incident(person):
    incs = [i for i in person.state()["incidents"] if i["status"] not in ("closed", "reported")]
    return incs[0] if incs else None


def finish_own(person, iid):
    """본인 폰 쪽에서 '괜찮아요' 뒤 남은 질문을 위험 없이 마쳐 사고를 닫음."""
    person.call("POST", f"/api/v2/incidents/{iid}/self-ok")
    for n in range(12):
        inc = next(i for i in person.state()["incidents"] if i["id"] == iid)
        if inc["status"] in ("closed", "reported"):
            return
        item = inc["injury"]["next"]
        value = "none" if item == "pain" else "yes" if item == "getup" else "no"
        person.call("POST", f"/api/v2/incidents/{iid}/answers", {"item": item, "answer": value, "uid": f"own{iid[-6:]}{n:04d}x"})


def main():
    if "emulator-" not in adb("devices"):
        raise SystemExit("에뮬레이터가 켜져 있지 않아요.")
    if not FALL.is_dir() or not EMPTY.is_file():
        print("SKIP 낙상 영상(UR Fall)이 없어 시험할 수 없어요")
        return 0
    video = video_with_lead_in()
    with CopyServer(PORT) as server:
        adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        print("설치:", adb("install", "-r", str(APK)).strip()[-10:], flush=True)
        a = Person(server.base, "감지에이")
        invite = a.call("POST", "/api/v2/groups")[1]["state"]["groups"][0]["invite"]["code"]
        home = a.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})[1]["state"]["homes"][0]["id"]
        b = Person(server.base, "감지가족비")
        b.call("POST", "/api/v2/groups/join", {"code": invite})
        b.call("POST", "/api/v2/me/onboarded", {"onboarded": True})
        code = a.call("POST", f"/api/v2/homes/{home}/devices/pairing", {"type": "phone", "location": "거실"})[1]["pairing"]["code"]
        try:
            reset_app()
            adb("shell", "dumpsys", "deviceidle", "whitelist", f"+{PKG}")
            fsi = adb("shell", "cmd", "appops", "get", PKG, "USE_FULL_SCREEN_INTENT").strip()
            print("전체 화면 알림 권한(설치 직후):", fsi or "(기본값)", flush=True)
            adb("shell", "locksettings", "set-pin", PIN)
            frames = copy_frames(video)

            # ---- 1. 화면 꺼짐 + PIN 잠금에서 낙상 → 잠금 위 질문 ----
            start("--es", "server", f"http://localhost:{PORT}", "--es", "mode", "dedicated", "--es", "code", code,
                  "--es", "mock_frames_dir", frames, "--ef", "mock_fps", "30")
            check("감지 폰 연결", wait(lambda: bool(a.state()["devices"]), 30))
            sleep_screen()
            check("화면이 꺼짐", not awake())
            check("낙상 → 서버 사고", wait(lambda: open_incident(a) is not None, 240, 2))
            check("잠금 위에 질문 화면이 뜸", wait(lambda: resumed("FallQuestionActivity"), 30, 1))
            check("화면이 켜짐", awake())
            check("휴대폰은 잠긴 채로 (잠금을 풀지 않음)", keyguard_showing())
            check("질문이 보임", wait(lambda: "숨쉬기 힘들거나" in screen(), 20), screen()[:120])
            check("이름·약·가족 정보가 없음", all(x not in screen() for x in ("감지에이", "약", "가족비")), screen()[:200])
            tap("아니요")
            inc = open_incident(a)
            check("답이 서버에 '감지 폰'으로", wait(lambda: (open_incident(a) or {}).get("injury", {}).get("answers", {}).get("breath", {}).get("on")
                                                   == "detector_phone", 20))
            check("다음 질문: 머리", wait(lambda: "머리를 부딪히셨어요" in screen(), 15))
            a.call("POST", f"/api/v2/incidents/{inc['id']}/self-ok")
            check("본인 폰 '괜찮아요' → 감지 폰 질문 종료", wait(lambda: "본인 휴대폰에서 응답했어요" in screen(), 20), screen()[:120])
            finish_own(a, inc["id"])
            check("본인 폰에서 마치면 사고 종료", wait(lambda: open_incident(a) is None, 15))

            # ---- 2. 전체 화면 알림 권한이 꺼진 폰: 잠금 위 화면 없이 알림만, 30초 뒤 본인 폰에도 질문 ----
            adb("shell", "cmd", "appops", "set", PKG, "USE_FULL_SCREEN_INTENT", "deny")
            unlock()
            adb("shell", "am", "force-stop", PKG)
            adb("logcat", "-c")
            start("--es", "mock_frames_dir", frames, "--ef", "mock_fps", "30")
            check("다시 감지 시작", wait(service_running, 30))
            sleep_screen()
            check("두 번째 낙상 → 서버 사고", wait(lambda: open_incident(a) is not None, 240, 2))
            time.sleep(8)
            check("권한이 없으면 잠금 위에 질문 화면을 띄우지 않음", not resumed("FallQuestionActivity"))
            check("대신 알림은 남김", "fall_question" in adb("shell", "dumpsys", "notification", "--noredact"))
            inc = open_incident(a)
            j = inc["injury"]
            check("감지 폰에 답이 없으면 30초 뒤 본인 폰에도 질문", j["startedBy"] == "device" and j["ownPhoneAt"] == j["startedAt"] + 30_000, j)
            # 잠금 화면의 알림 버튼으로 답 (결정 17): 잠금을 풀지 않고
            adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
            time.sleep(1)
            adb("shell", "cmd", "statusbar", "expand-notifications")
            time.sleep(1)
            if "아니요" not in screen() and "숨쉬기 힘들거나" in screen():   # 잠금 화면 알림은 접혀 있음: 펼침 단추 (사람도 같음)
                expand_notification()
            ok = wait(lambda: "숨쉬기 힘들거나" in screen() and "아니요" in screen(), 15)
            if not ok:
                Path(DUMP).write_text(adb("shell", "cat", "/sdcard/ui.xml"), encoding="utf-8")
            check("알림에 질문과 네·아니요 버튼", ok, screen()[:200])
            tap("아니요")
            check("알림 버튼 답이 서버에 '감지 폰'으로",
                  wait(lambda: (open_incident(a) or {}).get("injury", {}).get("answers", {}).get("breath", {}).get("on") == "detector_phone", 20))
            check("알림이 다음 질문(머리)으로 바뀜", wait(lambda: "머리를 부딪히셨어요" in screen(), 15), screen()[:200])
            check("알림으로 답해도 잠금은 그대로", keyguard_showing())
            adb("shell", "cmd", "statusbar", "collapse")
            unlock()
            start()
            check("감지 화면에 '잠금 화면 질문을 띄울 수 없음' 안내", wait(lambda: "잠금 화면 위에 부상 질문을 띄울 수 없어요" in screen(), 20), screen()[-160:])
            check("허용하기 버튼", "잠금 화면에 질문 띄우기 허용하기" in screen())
            finish_own(a, inc["id"])

            # ---- 3. 앱이 보이는 상태 (화면 켜 두기)에서 낙상 → 바로 질문, 위험 답 → 도움 요청 ----
            adb("shell", "cmd", "appops", "set", PKG, "USE_FULL_SCREEN_INTENT", "allow")
            adb("shell", "am", "force-stop", PKG)
            start("--es", "mock_frames_dir", frames, "--ef", "mock_fps", "30")
            check("화면 켜 두기 버튼", wait(lambda: "화면 켜 두기" in screen(), 20))
            tap("화면 켜 두기 (어둡게, 이 화면을 연 채로)")
            check("세 번째 낙상 → 서버 사고", wait(lambda: open_incident(a) is not None, 240, 2))
            check("앱이 보이면 질문 화면을 바로 띄움", wait(lambda: resumed("FallQuestionActivity"), 30, 1))
            check("질문이 보임", wait(lambda: "숨쉬기 힘들거나" in screen(), 20))
            tap("네")
            check("위험 답 → 사고가 '도움 요청'으로", wait(lambda: (open_incident(a) or {}).get("status") == "help", 20))
            check("위험 답 → '움직이지 말고 기다리세요'", wait(lambda: "움직이지 말고 기다리세요" in screen(), 15))
            check("가족에게 알림", wait(lambda: any(n["kind"] == "injury_red" for n in b.state()["notifs"]), 15))
        finally:
            adb("shell", "locksettings", "clear", "--old", PIN)
            adb("shell", "cmd", "appops", "reset", PKG)
            adb("shell", "am", "force-stop", PKG)
            app_crash = f"Process: {PKG}," in adb("logcat", "-d", "-v", "raw", "-s", "AndroidRuntime:E")
            check("앱 크래시 없음", not app_crash)
            shutil.rmtree(video.parent, ignore_errors=True)
    failed = sum(line.startswith("FAIL") for line in results)
    print(f"{sum(line.startswith('PASS') for line in results)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
