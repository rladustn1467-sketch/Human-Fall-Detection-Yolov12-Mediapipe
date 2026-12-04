"""Posture lines on the family screens (4단계, emergency.js + posture.py) with headless Chrome on a copy of the server.

A pretend detector phone (HTTP only: pairing code, fall event, status signals with posture summaries) and a family
member's browser. Checks: "누운 자세 확인" while lying is reported; a 'not_lying' report is never shown as such (the
screen says "현재 상태 미확인 · 마지막 누운 자세 확인"); 'not_seen' says the camera did not find the person and that
they may still be lying; two people are flagged; "기립 상태 미확인" is always there; the incident record shows the
confirmed lying times with the note that unconfirmed time may also have been spent lying. Nothing contacts 119.

Run from the project folder with the server venv:  python tools/e2e/run_posture.py
"""
import json
import random
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

from common import CopyServer
from run_location import Page, chrome, wait_chrome

sys.stdout.reconfigure(encoding="utf-8")
SERVER_PORT, PORT_A, PORT_B = 8064, 9297, 9298
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}{' — ' + str(detail)[:220] if detail != '' else ''}", flush=True)


def phone():
    return f"010-{random.randint(2000, 9999)}-{random.randint(1000, 9999)}"


def overlay(p):
    return p.ev("(document.getElementById('overlay-root')||{}).innerText||''") or ""


def wait_text(p, fn, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if fn(overlay(p)):
            return True
        time.sleep(0.5)
    return False


class Phone:
    """A pretend detector phone talking to the copy server like the app does."""

    def __init__(self, base, code):
        self.base = base
        self.token = self.post("/api/v2/device/pair", {"code": code, "appVersion": "test"}, auth=False)["deviceToken"]

    def post(self, path, body, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def beat(self, posture=None, persons=1):
        body = {"cameraOk": True, "appVersion": "test"}
        if posture:
            body["posture"] = {"posture": posture, "persons": persons, "frames": 30}
        return self.post("/api/v2/device/heartbeat", body)


def scenario(a, b, base):
    a.signup("자세에이", phone())
    code = a.api("GET", "/api/v2/state")["data"]["state"]["groups"][0]["invite"]["code"]
    a.api("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})
    home = a.api("GET", "/api/v2/state")["data"]["state"]["homes"][0]["id"]
    b.signup("자세비", phone(), code)
    pair = a.api("POST", f"/api/v2/homes/{home}/devices/pairing", {"type": "phone", "location": "거실"})["data"]["pairing"]["code"]
    dev = Phone(base, pair)
    check("사고 없을 때 60초 간격", dev.beat()["heartbeatSeconds"] == 60)
    iid = dev.post("/api/v2/device/events", {"event_id": uuid.uuid4().hex, "fall_type": "slip_and_fall", "ageMs": 61_000})["incident_id"]
    r = dev.beat("lying")
    check("사고 중 10초 간격·자세 요청", (r["heartbeatSeconds"], r["postureReport"]) == (10, True), r)
    b.do("location.reload()", 2500)
    check("가족 화면: 누워 있는 모습이 보였어요", wait_text(b, lambda t: "누워 있는 모습이 보였어요" in t), overlay(b)[:300])   # 2026-12-04 의도한 변경 (UX 점검): 자세 문구 3-3
    check("가족 화면: 일어났는지는 알 수 없음", "일어났는지는 앱이 알 수 없어요" in overlay(b))   # 2026-12-04 의도한 변경 (UX 점검): '기립' 대신
    dev.beat("not_lying")
    check("'낙상 자세 아님'은 보이지 않고 '지금 모습은 알 수 없어요 · 마지막으로 누워 있는 모습'",   # 2026-12-04 의도한 변경 (UX 점검): 자세 문구 3-3
          wait_text(b, lambda t: "지금 모습은 알 수 없어요 · 마지막으로 누워 있는 모습" in t, 10) and "낙상 자세 아님" not in overlay(b), overlay(b)[:300])
    dev.beat("not_seen", 0)
    check("사람을 찾지 못하면 '누워 있어도 그럴 수 있어요'", wait_text(b, lambda t: "카메라가 사람을 찾지 못했어요" in t and "누워 있어도" in t, 10))
    dev.beat("lying", 2)
    check("여러 사람이면 누구의 자세인지 구분 못 함", wait_text(b, lambda t: "여러 사람이 보여" in t, 10))
    check("어떤 경우에도 '일어났어요'라고 쓰지 않음", "일어났어요" not in overlay(b) and "일어났습니다" not in overlay(b))   # 2026-12-04 의도한 변경 (UX 점검): '일어났는지는 앱이 알 수 없어요' 안내가 생겨 단정하는 말만 찾음
    b.api("POST", f"/api/v2/incidents/{iid}/take-over")
    b.api("POST", f"/api/v2/incidents/{iid}/close")
    b.do("location.reload()", 2500)
    b.do(f"location.hash='#/history/{iid}';await w(1500)")
    page = b.ev("document.body.innerText") or ""
    # 2026-12-03 사용자 요청: '자세 기록' → '쓰러져 있던 시간'
    check("사고 기록: 누운 자세가 확인된 때", "쓰러져 있던 시간" in page and "누운 자세가 확인된 때" in page, page[:400])
    check("사고 기록: 확인 못 한 시간에도 누워 있었을 수 있음", "확인하지 못한 시간에도 누워 있었을 수 있어요" in page)


def main():
    with CopyServer(SERVER_PORT, {"FD_DEV_TOOLS": "1"}) as server, \
            tempfile.TemporaryDirectory(prefix="fall_pos_a_") as pa, tempfile.TemporaryDirectory(prefix="fall_pos_b_") as pb:
        procs = [chrome(PORT_A, pa, server.base), chrome(PORT_B, pb, server.base)]
        try:
            wait_chrome(PORT_A)
            wait_chrome(PORT_B)
            time.sleep(2)
            scenario(Page(PORT_A), Page(PORT_B), server.base)
        finally:
            for p in procs:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
            time.sleep(1)
    failed = results.count(False)
    print(f"{results.count(True)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
