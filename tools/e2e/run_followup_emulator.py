"""The 24/48 h check answered on a spare detector phone (5-2단계, FollowupActivity + followups.py) on the emulator.

The check time is brought forward in the copy's database. Checks: the status signal makes the detector phone show a
notification and a button on its screen; the check screen has no names; answered step by step it is stored as
'detector_phone'; a danger sign shows "지금 바로 진료가 필요해요" (no 119 call from the app) and tells the family.

Needs: emulator on, debug APK built for http://localhost:8012/app/next/, server venv. Clears the app's data.
  python tools/e2e/run_followup_emulator.py
"""
import re
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET

from common import CopyServer
from run_emulator import APK, PKG, PORT, Person, adb, check, reset_app, results, screen, start, wait


def nodes():
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
    xml = adb("shell", "cat", "/sdcard/ui.xml")
    return list(ET.fromstring(xml[xml.index("<"):]).iter("node")) if "<" in xml else []


def tap_text(part, exact=False, tries=6):
    """Tap the first node whose text matches, scrolling down when it is below the screen."""
    for _ in range(tries):
        for n in nodes():
            t = n.get("text") or ""
            if (t == part) if exact else (part in t):
                x1, y1, x2, y2 = map(int, re.findall(r"\d+", n.get("bounds")))
                adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
                time.sleep(1.2)
                return True
        adb("shell", "input", "swipe", "540", "1700", "540", "700", "300")
        time.sleep(0.8)
    return False


def bring_forward(server, iid, phase):
    c = sqlite3.connect(server.db_path, timeout=10)
    c.execute("UPDATE incident_followups SET due_at = ? WHERE incident_id = ? AND phase = ?", (int(time.time() * 1000) - 1000, iid, phase))
    c.commit()
    c.close()


def tracking(person, iid):
    return next(i for i in person.state()["incidents"] if i["id"] == iid)["tracking"]


def main():
    if "emulator-" not in adb("devices"):
        raise SystemExit("에뮬레이터가 켜져 있지 않아요.")
    with CopyServer(PORT, {"FD_DEV_TOOLS": "1"}) as server:
        adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        print("설치:", adb("install", "-r", str(APK)).strip()[-10:], flush=True)
        a = Person(server.base, "확인에이")
        invite = a.call("POST", "/api/v2/groups")[1]["state"]["groups"][0]["invite"]["code"]
        home = a.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})[1]["state"]["homes"][0]["id"]
        b = Person(server.base, "확인가족비")
        b.call("POST", "/api/v2/groups/join", {"code": invite})
        b.call("POST", "/api/v2/me/onboarded", {"onboarded": True})
        code = a.call("POST", f"/api/v2/homes/{home}/devices/pairing", {"type": "phone", "location": "거실"})[1]["pairing"]["code"]
        # 낙상 → 본인 답(엉덩이·다리 많이) → 끝남 (개발용 시험 낙상)
        a.call("POST", "/api/v2/dev/falls", {"homeId": home})
        iid = a.state()["incidents"][0]["id"]
        a.call("POST", f"/api/v2/incidents/{iid}/self-ok")
        for n in range(12):
            inc = next(i for i in a.state()["incidents"] if i["id"] == iid)
            if inc["status"] == "closed":
                break
            item = inc["injury"]["next"]
            a.call("POST", f"/api/v2/incidents/{iid}/answers",
                   {"item": item, "answer": "hip_leg:much" if item == "pain" else "yes" if item == "getup" else "no", "uid": f"fue-{n:04d}-x"})
        try:
            reset_app()
            start("--es", "server", f"http://localhost:{PORT}", "--es", "mode", "dedicated", "--es", "code", code)   # 상태 신호 5초
            check("감지 폰 연결", wait(lambda: bool(a.state()["devices"]), 30))

            # 24시간 확인: 감지 폰에서 답함
            bring_forward(server, iid, 24)
            check("감지 폰에 확인 알림", wait(lambda: "fall_followup" in adb("shell", "dumpsys", "notification", "--noredact"), 40, 2))
            check("감지 화면에 '낙상 뒤 확인에 답하기' 버튼", wait(lambda: "낙상 뒤 확인에 답하기 (24시간 확인)" in screen(), 20), screen()[-200:])
            tap_text("낙상 뒤 확인에 답하기")
            # 7단계: 24시간 확인 첫 질문으로 '1시간 넘게 못 일어남'이 더해짐 (의도된 변경)
            check("확인 화면: 1시간 넘게 못 일어남 질문", wait(lambda: "1시간 넘게 걸렸나요" in screen(), 15), screen()[:160])
            tap_text("아니요", exact=True)
            check("확인 화면: 위험 신호 질문", wait(lambda: "해당하는 것을 모두 누르세요" in screen(), 15), screen()[:160])
            check("이름이 보이지 않음", "확인에이" not in screen() and "확인가족비" not in screen())
            check("'없어요' 누름", tap_text("없어요", exact=True))
            check("아픈 곳 질문", wait(lambda: "지금 아픈 곳이 있나요?" in screen(), 10))
            tap_text("아픈 곳 없어요", exact=True)
            check("낙상 당시와 비교", wait(lambda: "낙상 당시 엉덩이·다리가 많이 아프다고 하셨어요" in screen(), 10), screen()[:160])
            tap_text("좋아짐", exact=True)
            tap_text("네, 평소와 같아요", exact=True)
            tap_text("아직", exact=True)
            check("기록했어요", wait(lambda: "기록했어요" in screen(), 15), screen()[:160])
            c24 = next(c for c in tracking(a, iid)["checks"] if c["phase"] == 24)
            check("서버에 '감지 폰'으로 저장", (c24["status"], c24["answeredOn"], c24["result"]) == ("answered", "detector_phone", "ok"), c24)
            tap_text("닫기", exact=True)

            # 48시간 확인: 위험 신호 → 지금 진료, 가족 알림
            bring_forward(server, iid, 48)
            check("다음 확인 버튼", wait(lambda: "낙상 뒤 확인에 답하기 (48시간 확인)" in screen(), 40, 2), screen()[-200:])
            tap_text("낙상 뒤 확인에 답하기")
            wait(lambda: "해당하는 것을 모두 누르세요" in screen(), 15)
            check("위험 신호 고름 (경련)", tap_text("경련(발작)"))
            check("'다음' 누름", tap_text("다음", exact=True))
            tap_text("아픈 곳 없어요", exact=True)
            tap_text("네, 평소와 같아요", exact=True)
            tap_text("아직", exact=True)
            check("위험 신호 → '지금 바로 진료가 필요해요'", wait(lambda: "지금 바로 진료가 필요해요" in screen(), 15), screen()[:200])
            check("가족에게 알림", wait(lambda: any(n["kind"] == "followup_now" for n in b.state()["notifs"]), 15))
            check("본인에게도 알림", any(n["kind"] == "followup_now" for n in a.state()["notifs"]))
        finally:
            adb("shell", "am", "force-stop", PKG)
            check("앱 크래시 없음", f"Process: {PKG}," not in adb("logcat", "-d", "-v", "raw", "-s", "AndroidRuntime:E"))
    failed = sum(line.startswith("FAIL") for line in results)
    print(f"{sum(line.startswith('PASS') for line in results)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
