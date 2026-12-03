"""하루 첫 모습 확인 on a spare detection phone (9단계, DailyCheckActivity + FirstSighting + daily_check.py), emulator.

The home's deadline is moved to 00:00 in the copy's database, so the server asks at once. Checks:
  1. empty room, screen off: the server asks → "잘 지내세요?" opens over the lock screen (no names), the phone reads it,
     the voice answer "네" (debug broadcast instead of the microphone) is saved as 'detector_phone' and the family is
     not alerted.
  2. empty room then a person walks in: the server asks again → the screen opens; when the phone sees the person it
     sends today's first sighting at once, the server stops asking and the screen closes by itself.
Nothing contacts 119.

Needs: emulator on, debug APK built for http://localhost:8012/app/next/, server venv, UR Fall frames. Clears the app's data and sets/clears a test PIN (1234) on the emulator.
  python tools/e2e/run_daily_emulator.py
"""
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from common import CopyServer
from run_detector_questions import EMPTY, FALL, PIN, awake, keyguard_showing, resumed, unlock
from run_emulator import APK, PKG, PORT, Person, adb, check, copy_frames, reset_app, results, screen, start, wait

KST = timezone(timedelta(hours=9))


def frames(empty, person):
    """Photos shown in a loop every 0.3 s (no mock_fps): n empty-room photos, then n photos with a person."""
    out = Path(tempfile.mkdtemp(prefix="fd_daily_")) / "video"
    out.mkdir()
    for i in range(empty):
        shutil.copy(EMPTY, out / f"f{i + 1:04d}.png")
    people = sorted(FALL.glob("*.png"))[:person]
    for j, f in enumerate(people):
        shutil.copy(f, out / f"f{empty + j + 1:04d}.png")
    return out


def sql(server, q, args=()):
    c = sqlite3.connect(server.db_path, timeout=10)
    c.execute(q, args)
    c.commit()
    c.close()


def deadline_passed(server, home):
    """Test only (copy database): today's deadline is 00:00 and the check was on before it."""
    sql(server, "DELETE FROM daily_sightings WHERE home_id = ?", (home,))
    sql(server, "UPDATE home_daily_check SET deadline = 0, enabled_at = 0, consent_at = 0 WHERE home_id = ?", (home,))


def today_row(a):
    return a.state()["homes"][0]["daily"]["today"] or {}


def sleep_screen():
    adb("shell", "input", "keyevent", "KEYCODE_SLEEP")
    time.sleep(2)


def main():
    if "emulator-" not in adb("devices"):
        raise SystemExit("에뮬레이터가 켜져 있지 않아요.")
    if not FALL.is_dir() or not EMPTY.is_file():
        print("SKIP UR Fall 사진이 없어 시험할 수 없어요")
        return 0
    with CopyServer(PORT) as server:
        adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        print("설치:", adb("install", "-r", str(APK)).strip()[-10:], flush=True)
        a = Person(server.base, "안부에이")
        invite = a.call("POST", "/api/v2/groups")[1]["state"]["groups"][0]["invite"]["code"]
        home = a.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})[1]["state"]["homes"][0]["id"]
        b = Person(server.base, "안부가족비")
        b.call("POST", "/api/v2/groups/join", {"code": invite})
        b.call("POST", "/api/v2/me/onboarded", {"onboarded": True})
        a.call("PUT", f"/api/v2/homes/{home}/daily-check", {"enabled": True, "deadline": "10:00"})   # 본인이 켬 = 동의
        check("본인이 켜서 시작", a.state()["homes"][0]["daily"]["consentBy"] is not None)
        code = a.call("POST", f"/api/v2/homes/{home}/devices/pairing", {"type": "phone", "location": "거실"})[1]["pairing"]["code"]
        try:
            reset_app()
            adb("shell", "dumpsys", "deviceidle", "whitelist", f"+{PKG}")
            adb("shell", "locksettings", "set-pin", PIN)   # 잠금 위에서만 보이는지 보려고 시험용 PIN (끝에 지움, 부상 질문 시험과 같음)

            # ---- 1. 빈 방, 화면 꺼짐 → 잠금 위 '잘 지내세요?' → 음성 '네' ----
            empty_dir = copy_frames(frames(4, 0))
            start("--es", "server", f"http://localhost:{PORT}", "--es", "mode", "dedicated", "--es", "code", code,
                  "--es", "mock_frames_dir", empty_dir)
            check("감지 폰 연결", wait(lambda: bool(a.state()["devices"]), 30))
            check("감지 폰이 정상으로 보임", wait(lambda: a.state()["devices"][0]["status"] == "ok", 30), a.state()["devices"])
            sleep_screen()
            check("화면이 꺼짐", not awake())
            deadline_passed(server, home)
            check("서버가 묻기 시작", wait(lambda: today_row(a).get("state") == "asking", 15), today_row(a))
            check("잠금 위에 '잘 지내세요?' 화면", wait(lambda: resumed("DailyCheckActivity"), 30, 1))
            check("화면이 켜짐", awake())
            check("휴대폰은 잠긴 채로", keyguard_showing())
            check("질문과 큰 버튼", wait(lambda: "잘 지내세요?" in screen() and "네, 괜찮아요" in screen(), 15), screen()[:160])
            check("이름·가족 정보가 없음", all(x not in screen() for x in ("안부에이", "가족비")), screen()[:200])
            time.sleep(4)   # 질문을 다 읽은 뒤 듣기 시작
            adb("shell", "am", "broadcast", "-a", "com.humanfall.app.TEST_HEARD", "-p", PKG, "--es", "text", "네 괜찮아요")
            check("음성 '네' → 서버에 감지 폰 답으로", wait(lambda: today_row(a).get("answeredOn") == "detector_phone", 20), today_row(a))
            check("고마워요 안내", wait(lambda: "고마워요" in screen(), 10), screen()[:160])
            check("가족에게는 알림이 가지 않음", not any(n["kind"] == "daily_missed" for n in b.state()["notifs"]))
            check("화면이 저절로 닫힘", wait(lambda: not resumed("DailyCheckActivity"), 20, 1))

            # ---- 2. 묻는 중에 사람이 들어옴 → 첫 모습을 바로 보내고 화면이 닫힘 ----
            unlock()
            adb("shell", "am", "force-stop", PKG)
            deadline_passed(server, home)
            walk_in = copy_frames(frames(60, 8))   # 빈 방 약 18초 뒤 사람 (0.3초마다 한 장, 반복)
            start("--es", "mock_frames_dir", walk_in)
            check("다시 묻기 시작", wait(lambda: today_row(a).get("state") == "asking", 30), today_row(a))
            check("'잘 지내세요?' 화면이 열림", wait(lambda: resumed("DailyCheckActivity"), 30, 1))
            check("사람이 보이면 오늘 첫 모습이 서버에", wait(lambda: today_row(a).get("firstSeenAt") is not None, 60, 1), today_row(a))
            t = today_row(a)
            seen = datetime.fromtimestamp(t["firstSeenAt"] / 1000, KST) if t.get("firstSeenAt") else None
            check("첫 모습 시각이 방금", seen is not None and abs((datetime.now(KST) - seen).total_seconds()) < 90, seen)
            check("서버가 묻기를 멈춤 (가족 알림 없음)", t.get("state") == "ok" and t.get("alertedAt") is None, t)
            check("화면이 저절로 닫힘", wait(lambda: not resumed("DailyCheckActivity"), 30, 1))
            check("실제 119 연락 없음 (사고 없음)", a.state()["incidents"] == [])
        finally:
            unlock()
            adb("shell", "locksettings", "clear", "--old", PIN)
            adb("shell", "am", "force-stop", PKG)
            check("앱 크래시 없음", f"Process: {PKG}," not in adb("logcat", "-d", "-v", "raw", "-s", "AndroidRuntime:E"))
    failed = sum(line.startswith("FAIL") for line in results)
    print(f"{sum(line.startswith('PASS') for line in results)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
