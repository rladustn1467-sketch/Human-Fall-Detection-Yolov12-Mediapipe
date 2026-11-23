"""Voice on the detector phone's question screens (6단계, VoiceHelper) on the emulator.

The emulator has no person to speak, so a debug-only broadcast stands in for what the on-device recognizer heard
(VoiceHelper.TEST_ACTION). Checks: the question is read aloud (Korean text-to-speech, when the emulator has a Korean
voice); "아니요" answers the question and is stored as 'detector_phone'; a word that is not an answer is asked once more
and then left to the buttons; "도와줘" raises help and tells the family; on the 24 h check "네" answers the daily-life
question; the help button there tells the family. Also logs whether this emulator can recognise Korean on the device.
Nothing contacts 119.

Needs: emulator on, debug APK built for http://localhost:8012/app/next/, server venv, UR Fall frames (outside the repo).
  python tools/e2e/run_voice_emulator.py
"""
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from common import CopyServer
from run_emulator import ACTIVITY, APK, PKG, PORT, Person, adb, check, copy_frames, reset_app, results, screen, tap, wait
from run_followup_emulator import tap_text

FALL = Path(__file__).resolve().parents[3] / "datasets/urfall/rgb/fall-02-cam0-rgb"
LYING = [FALL / f"fall-02-cam0-rgb-{n:03d}.png" for n in range(95, 111)]


def voice_log():
    return adb("logcat", "-d", "-v", "raw", "-s", "Voice:I")


def heard(text):
    adb("shell", "am", "broadcast", "-a", "com.humanfall.app.TEST_HEARD", "-p", PKG, "--es", "text", text)
    time.sleep(2)


def open_incident(person):
    incs = [i for i in person.state()["incidents"] if i["status"] not in ("closed", "reported")]
    return incs[0] if incs else None


def main():
    if "emulator-" not in adb("devices"):
        raise SystemExit("에뮬레이터가 켜져 있지 않아요.")
    if not all(f.is_file() for f in LYING):
        print("SKIP 낙상 영상(UR Fall)이 없어 시험할 수 없어요")
        return 0
    frames_dir = Path(tempfile.mkdtemp(prefix="fd_voice_")) / "video"
    frames_dir.mkdir()
    for f in LYING:
        shutil.copy(f, frames_dir / f.name)
    with CopyServer(PORT, {"FD_DEV_TOOLS": "1"}) as server:
        adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        print("설치:", adb("install", "-r", str(APK)).strip()[-10:], flush=True)
        a = Person(server.base, "음성에이")
        invite = a.call("POST", "/api/v2/groups")[1]["state"]["groups"][0]["invite"]["code"]
        home = a.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})[1]["state"]["homes"][0]["id"]
        b = Person(server.base, "음성가족비")
        b.call("POST", "/api/v2/groups/join", {"code": invite})
        b.call("POST", "/api/v2/me/onboarded", {"onboarded": True})
        code = a.call("POST", f"/api/v2/homes/{home}/devices/pairing", {"type": "phone", "location": "거실"})[1]["pairing"]["code"]
        try:
            reset_app()
            # 에뮬레이터 마이크에는 사람 목소리가 없어 진짜 인식기는 '못 알아들음'만 냄: 마이크를 허용하지 않고
            # 시험용 신호(기기 안 인식기가 들은 글 대신)로 판단 흐름만 확인. 실제 목소리 인식은 실제 폰에서
            adb("shell", "pm", "revoke", PKG, "android.permission.RECORD_AUDIO")
            frames = copy_frames(frames_dir)
            adb("logcat", "-c")
            adb("shell", "am", "start", "-n", ACTIVITY, "--es", "server", f"http://localhost:{PORT}", "--es", "mode", "dedicated",
                "--es", "code", code, "--es", "mock_frames_dir", frames, "--ei", "heartbeat_seconds", "5")
            check("낙상 → 서버 사고", wait(lambda: open_incident(a) is not None, 120, 2))
            check("질문 화면", wait(lambda: "숨쉬기 힘들거나" in screen(), 30), screen()[:120])
            log = voice_log()
            print("  " + "\n  ".join(l for l in log.splitlines() if "기기 안 인식" in l or "읽어 주기 한국어" in l), flush=True)
            spoke = wait(lambda: "읽기 끝: q" in voice_log(), 20, 1)
            korean_tts = "읽어 주기 한국어 사용 가능" in voice_log()
            check("질문을 소리로 읽어 줌 (에뮬레이터에 한국어 음성이 있을 때)", spoke or not korean_tts, "한국어 음성 없음: 소리 없이 버튼만" if not korean_tts else "")
            check("'도와 주세요' 버튼", "도와 주세요 (가족에게 알리기)" in screen())

            heard("아니요")
            inc = open_incident(a)
            check("음성 '아니요' → 답 저장 (감지 폰)", wait(lambda: ((open_incident(a) or {}).get("injury") or {}).get("answers", {}).get("breath", {}).get("on") == "detector_phone", 15),
                  ((open_incident(a) or {}).get("injury") or {}).get("answers"))
            check("다음 질문 (머리)", wait(lambda: "머리를 부딪히셨어요" in screen(), 15))
            heard("배고파")
            check("못 알아들으면 한 번 더 물음", wait(lambda: "알아듣지 못함" in voice_log(), 10))
            heard("배고파")
            check("두 번째에도 못 알아들으면 버튼으로", wait(lambda: "두 번 알아듣지 못해 버튼으로" in voice_log(), 10))
            heard("아니요")
            time.sleep(2)
            check("버튼으로 넘긴 뒤에는 그 질문을 듣지 않음", "머리를 부딪히셨어요" in screen() and "head" not in (open_incident(a)["injury"]["answers"]))
            tap("아니요")
            check("버튼으로 답함 → 다음 질문", wait(lambda: "목·허리·엉덩이" in screen(), 15))
            heard("도와줘")
            check("음성 '도와줘' → 도움 요청 (가족 알림)", wait(lambda: (open_incident(a) or {}).get("status") == "help", 15), (open_incident(a) or {}).get("status"))
            check("가족에게 알림", wait(lambda: any(n["kind"] == "device_help" for n in b.state()["notifs"]), 10))
            check("화면: 가족에게 알렸어요", wait(lambda: "가족에게 알렸어요" in screen(), 10), screen()[:120])

            Path(tempfile.gettempdir(), "fd_voice_log.txt").write_text(
                adb("logcat", "-d", "-v", "brief", "-s", "Voice:*", "FallQuestion:*", "DeviceLink:*", "DetectionService:W"), encoding="utf-8")
            # 사고를 닫고 24시간 확인을 앞당김 → 감지 폰 확인 화면에서 음성 '네'
            inc = open_incident(b)
            b.call("POST", f"/api/v2/incidents/{inc['id']}/take-over")
            b.call("POST", f"/api/v2/incidents/{inc['id']}/close")
            adb("shell", "am", "force-stop", PKG)
            c = sqlite3.connect(server.db_path, timeout=10)
            c.execute("UPDATE incident_followups SET due_at = ? WHERE incident_id = ? AND phase = 24", (int(time.time() * 1000) - 1000, inc["id"]))
            c.commit()
            c.close()
            adb("logcat", "-c")
            adb("shell", "am", "start", "-n", ACTIVITY, "--ei", "heartbeat_seconds", "5")   # 카메라 = 에뮬레이터 기본 (사람 없음)
            check("감지 화면에 확인 버튼", wait(lambda: "낙상 뒤 확인에 답하기" in screen(), 40, 2), screen()[-160:])
            check("감지 화면에 마이크 허용 버튼", "음성으로 답하기 허용 (마이크)" in screen())
            tap_text("낙상 뒤 확인에 답하기")
            # 7단계: 24시간 확인 첫 질문으로 '1시간 넘게 못 일어남'이 더해짐 (의도된 변경): 음성 '모르겠어요'로 답함
            check("1시간 넘게 못 일어남 질문", wait(lambda: "1시간 넘게 걸렸나요" in screen(), 15), screen()[:120])
            heard("모르겠어요")
            wait(lambda: "해당하는 것을 모두 누르세요" in screen(), 15)
            tap_text("없어요", exact=True)
            tap_text("아픈 곳 없어요", exact=True)
            check("평소 생활 질문", wait(lambda: "평소와 같나요" in screen(), 10))
            heard("네")
            check("음성 '네' → 다음 (진료)", wait(lambda: "진료를 받으셨나요" in screen(), 10), screen()[:120])
            check("확인 화면에도 '도와 주세요' 버튼", tap_text("도와 주세요 (가족에게 알리기)"))
            check("가족에게 알림 (확인 중 도움)", wait(lambda: any(n["kind"] == "followup_symptom" for n in b.state()["notifs"]), 15))
        finally:
            adb("shell", "am", "force-stop", PKG)
            check("앱 크래시 없음", f"Process: {PKG}," not in adb("logcat", "-d", "-v", "raw", "-s", "AndroidRuntime:E"))
            shutil.rmtree(frames_dir.parent, ignore_errors=True)
    failed = sum(line.startswith("FAIL") for line in results)
    print(f"{sum(line.startswith('PASS') for line in results)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
