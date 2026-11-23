"""'이 휴대폰으로 감지하기' with the short test before connecting (SetupTestActivity), on the emulator against a copy of
the server. Clears the app's data. Debug APK built for http://localhost:8012/app/next/, emulator on.

  python tools/e2e/run_phone_setup.py [--person <folder of pictures with one whole person>]

--person: pictures fed to the test instead of the camera (debug builds only, files/setup_test_frames). Default: a few
UR Fall frames of a person standing in a room (dataset outside the repo); without them the success case is skipped
and shown as SKIP. The emulator's own camera shows no person, which is used for the 'not seen' cases.
Passing here does not cover a real phone (real camera, Samsung battery settings).
"""
import argparse
import sqlite3
import sys
import time
from pathlib import Path

from common import CopyServer
from run_emulator import (APK, PKG, PORT, PW, Person, adb, app_crashed, check, pass_setup_test, reset_app, results, screen, service_running,
                          tap, wait, web)

DEFAULT_PERSON = Path(__file__).resolve().parents[3] / "datasets/urfall/rgb/adl-01-cam0-rgb"
PERSON_FRAMES = range(36, 46)   # adl-01: 문으로 들어와 서 있는 사람, 머리부터 발까지 보임


def test_log():
    return adb("logcat", "-d", "-v", "raw", "-s", "SetupTest:*", "AndroidRuntime:E")


def own_devices(server, person):
    c = sqlite3.connect(server.db_path, timeout=10)
    n = c.execute("SELECT COUNT(*) FROM devices WHERE self_user_id = ?", (person.id,)).fetchone()[0]
    c.close()
    return n


def open_app_and_login(person):
    adb("shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(9)
    href = web("location.href") or ""
    check("앱이 이 컴퓨터의 시험 서버를 엶", href.startswith(f"http://localhost:{PORT}/"), href)
    if not href.startswith(f"http://localhost:{PORT}/"):
        raise SystemExit("앱이 시험 서버가 아닌 곳을 열었어요. 중단합니다.")
    web(f"(()=>{{const s=(id,v)=>{{const e=document.getElementById(id);e.value=v;e.dispatchEvent(new Event('input',{{bubbles:true}}))}};"
        f"s('lg-phone','{person.phone}');s('lg-pw','{PW}');document.querySelector('[data-action=\"login.submit\"]').click();return 1}})()")
    time.sleep(5)


def pick_self_on_step4(place):
    """Sign-up step 4 (기기 연결) → '이 휴대폰으로 감지하기' → place → 다음."""
    r = web("(async()=>{const w=t=>new Promise(r=>setTimeout(r,t));location.hash='#/ob/device';await w(1500);"
            "const b=document.querySelector('[data-action=\"dc.pick\"][data-kind=\"self\"]');if(!b)return 'no self';b.click();await w(1200);"
            f"document.getElementById('dc-loc').value='{place}';"
            "const n=document.querySelector('[data-action=\"dc.submit\"]');const t=n.innerText;n.click();return t})()")
    return r


def hash_now():
    return web("location.hash")


def page_text():
    return web("document.body.innerText") or ""


def success_flow(server, person, frames):
    reset_app()
    adb("shell", "dumpsys", "deviceidle", "whitelist", f"-{PKG}")
    # 사람이 보이는 시험용 사진 (debug 빌드에서만 카메라 대신 씀)
    adb("shell", "rm", "-rf", "/data/local/tmp/fdsetup")
    adb("shell", "mkdir", "-p", "/data/local/tmp/fdsetup")
    for f in frames:
        adb("push", str(f), "/data/local/tmp/fdsetup/")
    adb("shell", "chmod", "-R", "a+rX", "/data/local/tmp/fdsetup")
    target = f"/data/data/{PKG}/files/setup_frames"
    adb("shell", f"run-as {PKG} sh -c 'mkdir -p {target} && cp /data/local/tmp/fdsetup/* {target}/ && echo {target} > files/setup_test_frames'")
    adb("logcat", "-c")
    open_app_and_login(person)
    label = pick_self_on_step4("거실")
    check("가입 4단계: 위치를 고른 뒤 버튼은 '다음'", label == "다음", label)
    check("테스트 화면이 열림 (배터리 단계)", wait(lambda: "배터리 제한 풀기" in screen(), 30), screen()[-150:])
    text = screen()
    check("가입 중임을 보여 줌", "회원가입 마지막 단계" in text and "1/2" in text, text[:120])
    check("배터리 제한이면 안내와 해제 버튼", "아직 배터리 제한이 걸려 있어요" in text and "배터리 제한 해제하기" in text)
    check("테스트 중에는 아직 연결하지 않음", own_devices(server, person) == 0)
    tap("배터리 제한 해제하기")
    shown = wait(lambda: "RequestIgnoreBatteryOptimizations" in adb("shell", "dumpsys", "activity", "activities"), 10)
    check("해제 버튼을 누르면 시스템 확인 창", shown)
    adb("shell", "dumpsys", "deviceidle", "whitelist", f"+{PKG}")   # 사람이 시스템 창에서 '허용'을 누른 것과 같은 결과
    # 시스템 창이 늦게 뜨면 첫 '뒤로'가 그 전에 눌려 창이 남음 (2026-11-20 전체 시험에서 한 번): 창이 사라질 때까지 (최대 3번)
    for _ in range(3):
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        top = lambda: next((l for l in adb("shell", "dumpsys", "activity", "activities").splitlines() if "topResumedActivity" in l), "")
        if wait(lambda: "RequestIgnoreBatteryOptimizations" not in top() and PKG in top(), 3, 1):   # 맨 앞 화면만 봄 (닫힌 창이 목록에 잠깐 남음)
            break
    check("돌아오면 '풀려 있어요'와 다음", wait(lambda: "✓ 배터리 제한이 풀려 있어요" in screen(), 10), screen()[-120:])
    tap("다음")
    check("사람 확인 단계 (2/2)", wait(lambda: "사람이 잘 보이는지 확인" in screen(), 15))
    check("사람이 잘 보이면 테스트 통과", wait(lambda: "테스트 끝: ready (사람이 잘 보임)" in test_log(), 60, 1), test_log()[-200:])
    check("통과하면 연결됨 (서버에 이 사람의 휴대폰)", wait(lambda: own_devices(server, person) == 1, 20), own_devices(server, person))
    check("회원가입이 끝나고 홈으로", wait(lambda: hash_now() == "#/", 15), hash_now())
    check("홈에 '이 휴대폰 · 거실'", wait(lambda: "이 휴대폰 · 거실" in page_text(), 15), page_text()[:200])
    check("감지 서비스가 켜짐", wait(service_running, 15))
    check("테스트 사진은 서버로 가지 않음 (사고·사진 없음)", not person.state()["incidents"])


def later_and_home_flow(server, person):
    reset_app()
    adb("shell", "dumpsys", "deviceidle", "whitelist", f"-{PKG}")
    adb("logcat", "-c")
    open_app_and_login(person)
    pick_self_on_step4("안방")
    check("테스트 화면이 열림", wait(lambda: "배터리 제한 풀기" in screen(), 30))
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    check("첫 단계에서 뒤로 가면 가입 4단계에 그대로", wait(lambda: hash_now() == "#/ob/device", 10), hash_now())
    check("뒤로 가면 연결하지 않음", own_devices(server, person) == 0)

    pick_self_on_step4("안방")
    check("다시 열 수 있음", wait(lambda: "배터리 제한 풀기" in screen(), 30))
    tap("나중에 할게요 · 다음으로")
    check("배터리는 나중에 해도 다음 단계로", wait(lambda: "사람이 잘 보이는지 확인" in screen(), 15))
    seen = wait(lambda: any(k in screen() for k in ("사람이 보이지 않아요", "몸 전체가 보이지 않아요", "너무 어두워요")), 40, 1)
    check("사람이 안 보이면 이유를 보여 줌 (에뮬레이터 카메라)", seen, screen()[-150:])
    check("안 보이면 건너뛰기·나중에 버튼", "확인 건너뛰고 연결하기" in screen() and "나중에 연결할게요" in screen())
    tap("나중에 연결할게요")
    check("'나중에'도 회원가입이 끝나고 홈으로", wait(lambda: hash_now() == "#/", 15), hash_now())
    check("'나중에'면 연결하지 않음", own_devices(server, person) == 0)
    check("홈에 '이 휴대폰으로 감지하기' 연결 카드", wait(lambda: "이 휴대폰으로 감지하기" in page_text(), 10), page_text()[:200])

    # 홈에서 마저 연결: 같은 테스트 화면을 거침
    web("(async()=>{const w=t=>new Promise(r=>setTimeout(r,t));document.querySelector('[data-action=\"home.self\"]').click();await w(1200);"
        "document.getElementById('dc-loc').value='안방';document.querySelector('[data-action=\"dc.submit\"]').click();return 1})()")
    text = wait(lambda: "배터리 제한 풀기" in screen(), 30) and screen()
    check("홈에서 열면 같은 테스트 화면 (가입 표시 없이)", bool(text) and "회원가입" not in text, (text or "")[:120])
    pass_setup_test(skip_check=True)
    check("'확인 건너뛰고 연결하기'로 연결됨", wait(lambda: own_devices(server, person) == 1, 20), own_devices(server, person))
    check("홈에 그대로 있음", hash_now() == "#/", hash_now())
    check("감지 서비스가 켜짐", wait(service_running, 15))
    check("홈에 '이 휴대폰 · 안방'", wait(lambda: "이 휴대폰 · 안방" in page_text(), 15), page_text()[:200])

    # 감지 화면의 '돌아가기'
    web("(()=>{document.querySelector('[data-action=\"home.self\"]').click();return 1})()")
    check("상태 보기: 감지 화면에 '돌아가기'", wait(lambda: "돌아가기" in screen(), 20), screen()[:120])
    tap("돌아가기", exact=False)
    check("'돌아가기'를 누르면 앱 화면으로", wait(lambda: "DetectorActivity" not in adb("shell", "dumpsys", "activity", "top").split("ACTIVITY", 2)[-1][:300], 10))
    check("돌아가도 감지는 계속", service_running())


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--person", type=Path, default=DEFAULT_PERSON, help="사람이 전신으로 보이는 사진 폴더")
    args = p.parse_args()
    if "emulator-" not in adb("devices"):
        raise SystemExit("에뮬레이터가 켜져 있지 않아요.")
    if args.person == DEFAULT_PERSON:
        frames = [args.person / f"adl-01-cam0-rgb-{i:03d}.png" for i in PERSON_FRAMES]
    else:
        frames = sorted(f for f in args.person.glob("*") if f.suffix.lower() in (".png", ".jpg", ".jpeg"))
    frames = [f for f in frames if f.is_file()]
    with CopyServer(PORT) as server:
        adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        print("설치:", adb("install", "-r", str(APK)).strip()[-10:], flush=True)
        a = Person(server.base, "가입자에이")
        a.call("POST", "/api/v2/groups")
        a.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})   # 3단계까지 마친 상태
        b = Person(server.base, "가입자비")
        b.call("POST", "/api/v2/groups")
        b.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})
        try:
            if frames:
                success_flow(server, a, frames)
            else:
                print("SKIP 사람이 잘 보이는 경우: 사진 폴더 없음", flush=True)
                results.append("SKIP 사람이 잘 보이는 경우 (사진 폴더 없음)")
            later_and_home_flow(server, b)
        finally:
            adb("shell", "am", "force-stop", PKG)
            adb("shell", "dumpsys", "deviceidle", "whitelist", f"-{PKG}")
            check("앱 크래시 없음", not app_crashed())
    failed = sum(line.startswith("FAIL") for line in results)
    print(f"{sum(line.startswith('PASS') for line in results)} PASS / {failed} FAIL / {sum(line.startswith('SKIP') for line in results)} SKIP")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
