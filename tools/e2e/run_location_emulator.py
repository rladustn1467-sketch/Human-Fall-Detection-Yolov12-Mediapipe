"""Family location sharing in the real app on the emulator, with the phone's location service (screen off, other
apps, Doze, network loss, permission revoked, resume, logout, removal, detector phone). Android's own permission
dialogs and the emulator's virtual GPS (adb emu geo fix, made-up coordinates). A copy of the server on port 8012
(adb reverse), never the production server. Clears the app's data.

Run from the project folder with the server venv, emulator on, debug APK built for http://localhost:8012/app/next/:
  python tools/e2e/run_location_emulator.py

What only a real phone can show (real GPS, battery, real Doze timing, Samsung power saving) is NOT checked here.
"""
import json
import random
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from common import REPO, CopyServer
from run_emulator import ADB, PKG, PW, Person, check, results, wait, web

sys.stdout.reconfigure(encoding="utf-8")
APK = REPO / "mobile/android/app/build/outputs/apk/debug/app-debug.apk"
MAIN = f"{PKG}/.MainActivity"
DETECTOR = f"{PKG}/.detect.DetectorActivity"
PORT = 8012
# 시험용 가짜 좌표 (위도, 경도)
P = [(37.0, 127.0), (37.01, 127.01), (37.02, 127.02), (37.03, 127.03), (37.04, 127.04), (37.05, 127.05),
     (37.06, 127.06), (37.07, 127.07), (37.08, 127.08)]
VIEWER_POS = (35.5, 129.25)


def adb(*args):
    return subprocess.run([ADB, *args], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


CURRENT = [None]   # 지금의 가상 위치 (FEEDER 가 계속 다시 알림)


def geo(pos):
    """Virtual position: GPS (emulator geo fix) and the fused provider the app listens to (a test provider, 10 m), so
    the power-saving request of 'staying' gets it too (the emulator's real fused provider has no Wi-Fi/cell positions).
    A test provider reports only when set, so a background thread sets it again every 5 s, like a real phone that keeps
    producing positions (Android passes them to the app at the app's interval)."""
    CURRENT[0] = pos
    adb("emu", "geo", "fix", str(pos[1]), str(pos[0]))   # 경도 먼저
    feed_once()


def feed_once():
    pos = CURRENT[0]
    if pos is not None:
        adb("shell", "cmd", "location", "providers", "set-test-provider-location", "fused",
            "--location", f"{pos[0]},{pos[1]}", "--accuracy", "10")


def start_feeder():
    import threading
    stop = threading.Event()

    def loop():
        while not stop.wait(5):
            feed_once()
    threading.Thread(target=loop, daemon=True).start()
    return stop


def network_test_provider(on):
    """The emulator's fused provider has no Wi-Fi/cell positions: a test 'fused' provider stands in for it (removed
    afterwards; the emulator's own providers come back)."""
    if on:
        adb("shell", "appops", "set", "com.android.shell", "android:mock_location", "allow")
        adb("shell", "cmd", "location", "providers", "remove-test-provider", "network")   # 지난번 시험에서 남은 것
        adb("shell", "cmd", "location", "providers", "add-test-provider", "fused")
        adb("shell", "cmd", "location", "providers", "set-test-provider-enabled", "fused", "true")
    else:
        adb("shell", "cmd", "location", "providers", "remove-test-provider", "fused")


def nodes():
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
    xml = adb("shell", "cat", "/sdcard/ui.xml")
    return list(ET.fromstring(xml[xml.index("<"):]).iter("node")) if "<" in xml else []


def tap(n):
    b = list(map(int, re.findall(r"\d+", n.get("bounds"))))
    adb("shell", "input", "tap", str((b[0] + b[2]) // 2), str((b[1] + b[3]) // 2))


def tap_permission(kind):
    """kind: 'allow' (앱 사용 중에만) or 'deny'. Taps until the system dialog is gone."""
    ids = {"allow": ("permission_allow_foreground_only_button",),
           "deny": ("permission_deny_button", "permission_deny_and_dont_ask_again_button")}[kind]
    tapped = False
    for _ in range(15):
        button = next((n for n in nodes() if any((n.get("resource-id") or "").endswith(i) for i in ids)), None)
        if button is None:
            if tapped:
                return True
        else:
            tap(button)
            tapped = True
        time.sleep(1)
    return False


def page(js, wait_ms=900):
    lib = ("window.w=t=>new Promise(r=>setTimeout(r,t));"
           "window.c=a=>{const e=document.querySelector(`[data-action=\"${a}\"]`);if(!e)throw new Error('no '+a);e.click()};")
    return web(f"(async()=>{{{lib}{js};await w({wait_ms});return location.hash}})()")


def api(method, path, body=None):
    b = "" if body is None else f",headers:{{'Content-Type':'application/json'}},body:JSON.stringify({json.dumps(body)})"
    return web(f"fetch('{path}',{{method:'{method}',credentials:'same-origin'{b}}}).then(async r=>({{status:r.status,data:await r.json().catch(()=>null)}}))")


SCALE = 0.1   # 시험에서만: 움직이는 중 3분 → 18초, 머무는 중 10분 → 1분 (debug 빌드의 시험용 파일)
MOVING_REQ, STILL_REQ = "@+18s0ms HIGH_ACCURACY", "@+1m0s0ms BALANCED"


def set_test_scale(scale):
    """debug build only: shorten the location intervals (None = remove the file = real 3 / 10 minutes)."""
    # 명령 전체를 한 문자열로 (나누면 &&·> 를 바깥 셸이 처리해서 앱 폴더에 파일이 생기지 않음)
    if scale is None:
        adb("shell", f"run-as {PKG} rm -f files/location_test_scale")
    else:
        adb("shell", f"run-as {PKG} sh -c 'mkdir -p files && echo {scale} > files/location_test_scale'")
    return adb("shell", f"run-as {PKG} cat files/location_test_scale").strip()


def location_request():
    """What Android itself has registered for this app (dumpsys location), e.g. 'Request[@+3m0s0ms HIGH_ACCURACY ...'."""
    out = adb("shell", "dumpsys", "location")
    return " ".join(l.strip() for l in out.splitlines() if "com.humanfall.app/" in l and "Request[" in l and "->" not in l)


def service_running():
    return "LocationShareService" in adb("shell", "dumpsys", "activity", "services", PKG)


def notification_text():
    out = adb("shell", "dumpsys", "notification", "--noredact")
    return " ".join(re.findall(r"android\.(?:title|text|bigText)=String \(([^)]*)\)", out))


def open_app():
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    adb("shell", "wm", "dismiss-keyguard")
    adb("shell", "am", "start", "-n", MAIN)
    wait(lambda: (web("location.href") or "").startswith(f"http://localhost:{PORT}"), 40)
    time.sleep(3)


def screen_off():
    adb("shell", "input", "keyevent", "KEYCODE_SLEEP")


def find_stop_button():
    """Open the notification shade and find the location notification's '공유 끄기' button (expanding the notification
    when it is folded). Tries a few times: the shade can still be animating, or the screen just woke up."""
    titles = []
    for _ in range(4):
        adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")   # 앞 단계에서 화면이 꺼져 있을 수 있음
        adb("shell", "wm", "dismiss-keyguard")
        adb("shell", "cmd", "statusbar", "collapse")
        time.sleep(1)
        adb("shell", "cmd", "statusbar", "expand-notifications")
        time.sleep(3)
        ns = nodes()
        button = next((n for n in ns if (n.get("text") or "") == "공유 끄기"), None)
        if button is not None:
            return button, ""
        title = next((n for n in ns if (n.get("text") or "") == "가족에게 위치 공유 중"), None)
        titles = [n.get("text") for n in ns if (n.get("resource-id") or "").endswith(("title", "notification_title"))]
        if title is not None:
            ty = list(map(int, re.findall(r"[0-9]+", title.get("bounds"))))[1]
            ex = [n for n in ns if (n.get("resource-id") or "").endswith("expand_button")]
            ex = min(ex, key=lambda n: abs(list(map(int, re.findall(r"[0-9]+", n.get("bounds"))))[1] - ty), default=None)
            if ex is not None:
                tap(ex)
                time.sleep(2)
                button = next((n for n in nodes() if (n.get("text") or "") == "공유 끄기"), None)
                if button is not None:
                    return button, ""
    return None, f"보인 알림 제목: {titles}"


def start_sharing():
    page("location.hash='#/settings/location'", 1500)
    wait(lambda: web("!!document.getElementById('loc-agree')") is True, 20, 1)   # 화면이 다 그려질 때까지
    page("document.getElementById('loc-agree').click();c('loc.start')", 500)
    tap_permission("allow")   # 이미 허용돼 있으면 창이 없음
    time.sleep(3)


def main():
    with CopyServer(PORT, {"FD_LOCATION_SHARING": "1"}) as server:
        adb("reverse", "tcp:8012", "tcp:8012")
        print("APK 설치:", adb("install", "-r", str(APK)).strip()[-20:], flush=True)
        adb("shell", "am", "force-stop", PKG)
        adb("shell", "pm", "clear", PKG)
        adb("shell", "pm", "grant", PKG, "android.permission.POST_NOTIFICATIONS")
        check("시험용 간격 배율 파일 (debug 빌드 전용)", set_test_scale(SCALE) == str(SCALE))
        adb("shell", "cmd", "location", "set-location-enabled", "true")
        adb("shell", "cmd", "connectivity", "airplane-mode", "disable")
        network_test_provider(True)
        feeder = start_feeder()
        geo(P[0])

        # 보는 가족 (같은 그룹, 공유 중, 집과 감지 기기 연결 코드를 만들 수 있음)
        viewer = Person(server.base, "보는가족")
        viewer.call("POST", "/api/v2/groups")
        viewer.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})
        code = viewer.state()["groups"][0]["invite"]["code"]
        viewer.call("POST", "/api/v2/me/location-share", {"agree": True})
        viewer.call("POST", "/api/v2/me/location", {"lat": VIEWER_POS[0], "lng": VIEWER_POS[1], "accuracy": 10, "ageMs": 0})

        def seen():
            st, data = viewer.call("GET", "/api/v2/family/locations")
            return {p["name"]: p for p in data.get("people", [])} if st == 200 else {}

        def lat():
            return seen().get("에뮬가족", {}).get("lat")

        def server_sharing(name="에뮬가족"):
            return name in seen()

        # ---- 가입, 켜기 ----
        open_app()
        phone = f"010-{random.randint(1000, 9999)}-{random.randint(1000, 9999)}"
        api("POST", "/api/v2/auth/signup", {"name": "에뮬가족", "phone": phone, "password": PW, "agreed": True})
        api("POST", "/api/v2/groups/join", {"code": code})
        api("POST", "/api/v2/me/onboarded", {"onboarded": True})
        web("(location.reload(),1)")
        time.sleep(4)
        page("location.hash='#/settings/location'", 1500)
        check("동의 안내에 '화면이 꺼져 있어도' 문구", "화면이 꺼져 있거나 다른 앱을 써도" in (web("document.body.innerText") or ""))
        page("document.getElementById('loc-agree').click();c('loc.start')", 500)
        check("안드로이드 위치 권한 창 → 앱 사용 중에만 허용", tap_permission("allow"))
        check("휴대폰 위치 서비스가 켜짐", wait(service_running, 20))
        check("상단 알림 '가족에게 위치 공유 중'", wait(lambda: "가족에게 위치 공유 중" in notification_text(), 15), notification_text()[:120])
        check("켜자마자 첫 위치가 가족에게 보임 (간격을 기다리지 않음)", wait(lambda: lat() == P[0][0], 30), seen())
        check("안드로이드에 '움직이는 중' 요청 (고정확도, 3분의 시험 배율)", wait(lambda: MOVING_REQ in location_request(), 20), location_request()[:160])
        check("알림에 '움직이는 중: 3분마다'", "움직이는 중: 3분마다" in notification_text(), notification_text()[:120])
        # 가만히 있으면 두 번 측정 뒤 '머무는 중' → 10분(시험 1분) 간격, 절전 정확도
        check("가만히 있으면 '머무는 중'으로 바뀜 (절전 정확도, 10분의 시험 배율)", wait(lambda: STILL_REQ in location_request(), 120, 5), location_request()[:160])
        check("알림에 '머무는 중: 10분마다'와 출발 지연 안내", wait(lambda: "10분마다 위치를 보내요" in notification_text(), 15)
              and "최대 10분쯤 늦게" in notification_text(), notification_text()[:160])
        # GPS 흔들림: 20m 씩 오가도 '머무는 중' 그대로
        for k in range(3):
            geo((P[0][0] + (0.00018 if k % 2 == 0 else 0), P[0][1]))
            time.sleep(25)
        check("20m 흔들림은 '머무는 중' 그대로 (움직임으로 보지 않음)", STILL_REQ in location_request(), location_request()[:160])
        geo(P[0])
        check("웹 화면은 위치를 보내지 않음 (중복 없음)", web("FD.Location.watching()") is False)

        # ---- 화면 꺼짐 ----
        screen_off()
        time.sleep(3)
        geo(P[1])
        check("화면이 꺼져 있어도 새 위치를 보냄", wait(lambda: lat() == P[1][0], 120, 5), seen())
        check("50m 넘게 움직이면 바로 '움직이는 중'으로 바뀜", wait(lambda: MOVING_REQ in location_request(), 20), location_request()[:160])

        # ---- 홈 화면, 다른 앱 ----
        adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
        adb("shell", "wm", "dismiss-keyguard")
        adb("shell", "input", "keyevent", "KEYCODE_HOME")
        geo(P[2])
        check("홈 화면에서도 보냄", wait(lambda: lat() == P[2][0], 120, 5), seen())
        adb("shell", "am", "start", "-a", "android.settings.SETTINGS")
        time.sleep(2)
        geo(P[3])
        check("다른 앱(설정)을 써도 보냄", wait(lambda: lat() == P[3][0], 120, 5), seen())

        # ---- 돌아오면 지도에 최신 위치 ----
        open_app()
        page("location.hash='#/family/map'", 4000)
        txt = web("(document.getElementById('loc-list')||{}).innerText") or ""
        check("앱으로 돌아오면 지도에 두 사람, 최신 시각", web("document.querySelectorAll('.loc-marker').length") == 2 and "방금 전" in txt, txt)

        # ---- Doze (화면 꺼짐 + 강제 대기) ----
        screen_off()
        adb("shell", "dumpsys", "battery", "unplug")
        time.sleep(2)
        adb("shell", "dumpsys", "deviceidle", "force-idle")
        idle = adb("shell", "dumpsys", "deviceidle", "get", "deep").strip()
        geo(P[4])
        ok = wait(lambda: lat() == P[4][0], 180, 10)
        check(f"Doze(강제 대기, 상태 {idle})에서도 보냄 [에뮬레이터 기준]", ok, seen().get("에뮬가족"))
        adb("shell", "dumpsys", "deviceidle", "unforce")
        adb("shell", "dumpsys", "battery", "reset")

        # ---- 네트워크 끊김 → 연결되면 최신 위치 ----
        adb("reverse", "--remove", "tcp:8012")   # 휴대폰에서 시험 서버로 가는 길을 끊음
        adb("shell", "cmd", "connectivity", "airplane-mode", "enable")
        geo(P[5])
        time.sleep(40)
        check("끊긴 동안 알림에 '인터넷 연결을 기다리는 중'", "인터넷 연결을 기다리는 중" in notification_text(), notification_text()[:160])
        geo(P[6])
        time.sleep(35)
        adb("shell", "cmd", "connectivity", "airplane-mode", "disable")
        adb("reverse", "tcp:8012", "tcp:8012")
        check("연결되면 끊긴 동안의 옛 위치가 아니라 최신 위치를 보냄", wait(lambda: lat() == P[6][0], 120, 5), seen())

        # ---- 네트워크 없을 때 알림에서 '공유 끄기' → 연결되면 서버에서도 지움, 다시 켜지 않음 ----
        adb("reverse", "--remove", "tcp:8012")
        button, seen_titles = find_stop_button()
        check("알림에 '공유 끄기' 버튼", button is not None, "" if button is not None else seen_titles)
        if button is not None:
            tap(button)
        adb("shell", "cmd", "statusbar", "collapse")
        check("누르면 휴대폰 서비스가 바로 멈춤", wait(lambda: not service_running(), 15))
        check("네트워크가 없어 서버에는 아직 남음 (가족에게는 멈춘 위치)", server_sharing())
        adb("reverse", "tcp:8012", "tcp:8012")
        ok = wait(lambda: not server_sharing(), 300, 10)
        check("연결되면 서버 위치도 지움 (휴대폰이 다시 시도, 앱을 열지 않음)", ok, seen())
        open_app()
        time.sleep(5)
        check("앱을 다시 열어도 끈 공유를 다시 켜지 않음", not service_running() and not server_sharing())

        # ---- 앱이 정리된 뒤 다시 열면 이어 감 ----
        start_sharing()
        check("다시 켬", wait(service_running, 20) and wait(server_sharing, 60))
        adb("shell", "am", "force-stop", PKG)
        check("앱이 정리되면 서비스도 멈춤 (자동 재시작 없음)", wait(lambda: not service_running(), 10))
        geo(P[7])
        open_app()
        check("앱을 다시 열면 켜 두었던 공유를 이어 감", wait(service_running, 20), "")
        check("이어 간 뒤 최신 위치를 보냄", wait(lambda: lat() == P[7][0], 90, 5), seen())

        # ---- 다른 가족이 그룹에서 내보냄 → 휴대폰도 멈춤, 다시 켜지 않음 ----
        me_id = api("GET", "/api/v2/state")["data"]["me_id"]
        viewer.call("POST", f"/api/v2/groups/members/{me_id}/remove")
        screen_off()
        geo(P[8])
        check("내보내지면 다음 전송 때 휴대폰 서비스가 스스로 멈춤", wait(lambda: not service_running(), 120, 5))
        check("멈춘 이유를 알림으로", "멈췄어요" in notification_text(), notification_text()[:160])
        open_app()
        time.sleep(4)
        check("앱을 다시 열어도 다시 켜지 않음", not service_running())

        # ---- 로그아웃 ----
        api("POST", "/api/v2/groups/join", {"code": viewer.state()["groups"][0]["invite"]["code"]})
        api("POST", "/api/v2/me/onboarded", {"onboarded": True})   # 그룹을 나가면 처음 설정이 초기화됨
        web("(location.reload(),1)")
        time.sleep(4)
        start_sharing()
        check("그룹에 다시 들어가 켬", wait(service_running, 20) and wait(server_sharing, 60))
        page("location.hash='#/settings';await w(800);c('settings.logout');await w(800);c('confirm.yes')", 3000)
        check("로그아웃하면 휴대폰 서비스도 멈춤", wait(lambda: not service_running(), 20))
        check("로그아웃하면 서버 위치도 지워짐", not server_sharing())
        open_app()
        time.sleep(4)
        check("다시 열어도 켜지 않음", not service_running())

        # ---- 권한 철회 → 다시 열 때 이어 가지 않고 서버도 끔 ----
        api("POST", "/api/v2/auth/login", {"phone": phone, "password": PW})
        web("(location.reload(),1)")
        time.sleep(4)
        start_sharing()
        check("다시 로그인해 켬", wait(service_running, 20) and wait(server_sharing, 60))
        adb("shell", "pm", "revoke", PKG, "android.permission.ACCESS_FINE_LOCATION")
        adb("shell", "pm", "revoke", PKG, "android.permission.ACCESS_COARSE_LOCATION")
        time.sleep(3)
        check("권한을 거두면 서비스가 멈춤", wait(lambda: not service_running(), 15))
        open_app()
        check("다시 열어도 이어 가지 않고 서버 공유도 끔", wait(lambda: not server_sharing(), 30) and not service_running(), seen())
        page("location.hash='#/settings/location'", 1500)
        check("설정 화면에 권한 안내", "권한이 없어 공유를 멈췄어요" in (web("document.body.innerText") or ""))

        # ---- 감지 기기로 연결하면 위치 공유 끝 ----
        adb("shell", "pm", "grant", PKG, "android.permission.ACCESS_FINE_LOCATION")
        start_sharing()
        check("권한을 다시 주고 켬", wait(service_running, 20) and wait(server_sharing, 60))
        home_id = viewer.state()["homes"][0]["id"]
        st, data = viewer.call("POST", f"/api/v2/homes/{home_id}/devices/pairing", {"type": "phone", "location": "거실"})
        adb("shell", "pm", "grant", PKG, "android.permission.CAMERA")
        adb("shell", "am", "start", "-n", DETECTOR, "--es", "server", f"http://localhost:{PORT}",
            "--es", "mode", "dedicated", "--es", "code", data["pairing"]["code"])
        check("감지 기기로 연결하면 위치 서비스가 멈춤", wait(lambda: not service_running(), 30))
        check("서버 위치도 지움", wait(lambda: not server_sharing(), 30), seen())
        adb("shell", "am", "start", "-n", MAIN)
        time.sleep(5)
        page("location.hash='#/settings/location'", 1500)
        page("document.getElementById('loc-agree').click();c('loc.start')", 3000)
        check("감지 기기인 휴대폰에서는 켤 수 없음", not service_running() and not server_sharing())

        log = (server.dir / "server.log").read_text(encoding="utf-8", errors="replace")
        check("서버 기록에 좌표·쿠키가 남지 않음", all(x not in log for x in ("37.03", "127.05", "fd_session=")))

        # ---- 시험 배율 없이: 실제 3분 간격이 안드로이드에 등록되는지 ----
        adb("shell", "am", "force-stop", PKG)
        adb("shell", "pm", "clear", PKG)
        adb("shell", "pm", "grant", PKG, "android.permission.POST_NOTIFICATIONS")
        adb("shell", "pm", "grant", PKG, "android.permission.ACCESS_FINE_LOCATION")
        set_test_scale(None)
        open_app()
        if (web("location.href") or "").startswith(f"http://localhost:{PORT}/"):
            api("POST", "/api/v2/auth/login", {"phone": phone, "password": PW})
            web("(location.reload(),1)")
            time.sleep(4)
            start_sharing()
            check("실제 간격: 안드로이드에 '3분, 고정확도' 요청이 등록됨", wait(lambda: "@+3m0s0ms HIGH_ACCURACY" in location_request(), 30),
                  location_request()[:160])
            check("실제 간격에서도 켜자마자 첫 위치를 보냄", wait(lambda: lat() is not None, 40), seen())
        else:
            check("실제 간격 확인용 앱 열기", False, web("location.href"))
        adb("shell", "am", "force-stop", PKG)
        adb("reverse", "--remove", "tcp:8012")
        feeder.set()
        network_test_provider(False)
    failed = sum(1 for r in results if r.startswith("FAIL"))
    print(f"{len(results) - failed} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
