"""하루 첫 모습 확인 (9단계, daily.js + daily_check.py) with two headless Chromes on a copy of the server.

Checks: a family member turns it on in the home detail → the person being watched sees a consent card and agrees;
the detection phone's first sighting shows on the home card ("오늘 첫 모습 HH:MM"); with no sighting the server asks
(the person's home screen shows "잘 지내세요?" and the detection phone gets dailyAsk), then after 30 minutes the family
sees "아직 오늘 모습이 확인되지 않았어요" with "안부를 확인했어요" and a notification; the family's answer ends it; the
deadline and away mark can be changed by the family and the person; the person can withdraw (turns it off).
The 30-minute wait and today's rows are prepared in the copy database (never the real one). Nothing contacts 119.

Run from the project folder with the server venv:  python tools/e2e/run_daily.py
"""
import json
import random
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from common import CopyServer
from run_location import Page, chrome, wait_chrome

sys.stdout.reconfigure(encoding="utf-8")
SERVER_PORT, PORT_A, PORT_B = 8072, 9311, 9312
KST = timezone(timedelta(hours=9))
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}{' — ' + str(detail)[:240] if detail != '' else ''}", flush=True)


def phone():
    return f"010-{random.randint(2000, 9999)}-{random.randint(1000, 9999)}"


def text(p):
    return p.ev("document.body.innerText") or ""


def sheet(p):
    return p.ev("(document.getElementById('sheet-root')||{}).innerText||''") or ""


def today():
    return datetime.now(KST).date().isoformat()


def wait_for(fn, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.5)
    return False


class Device:
    """A detection phone talking to the copy server with its own token (like DeviceLink on Android)."""

    def __init__(self, base, code):
        self.base = base
        self.token = self.post("/api/v2/device/pair", {"code": code})["deviceToken"]

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              **({"Authorization": f"Bearer {self.token}"} if getattr(self, "token", None) else {})})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def beat(self, seen=None):
        return self.post("/api/v2/device/heartbeat", {"cameraOk": True, **({"firstSeenAt": seen} if seen else {})})


def db(server, sql, args=()):
    c = sqlite3.connect(server.db_path, timeout=10)
    c.execute(sql, args)
    c.commit()
    c.close()


def daily(p):
    return p.api("GET", "/api/v2/state")["data"]["state"]["homes"][0]["daily"]


def scenario(a, b, server):
    a.signup("안부에이", phone())
    code = a.api("GET", "/api/v2/state")["data"]["state"]["groups"][0]["invite"]["code"]
    a.api("POST", "/api/v2/me/setup", {"info": {"birth": "1945-03-01"}, "home": {"mode": "new", "address": ""}})
    b.signup("안부가족비", phone(), code)
    home = a.api("GET", "/api/v2/state")["data"]["state"]["homes"][0]["id"]
    pairing = a.api("POST", f"/api/v2/homes/{home}/devices/pairing", {"type": "phone", "location": "거실"})["data"]["pairing"]
    dev = Device(server.base, pairing["code"])
    dev.beat()

    # 가족이 집 상세에서 켬 → 본인 동의 기다림
    b.do(f"location.reload()", 2500)
    b.do(f"location.hash='#/family/home/{home}';await w(1500)")
    t = text(b)
    check("집 상세에 '하루 첫 모습 확인'", "하루 첫 모습 확인" in t and "확인 시각" in t and "외출·입원" in t, t[t.find("하루 첫"):t.find("하루 첫") + 160])
    b.do("document.querySelector('[data-action=\"daily.toggle\"]').click();await w(800)")
    check("가족이 켤 때 본인 동의가 필요하다고 안내", "동의해야 시작돼요" in (b.ev("document.body.innerText") or ""))
    b.do("[...document.querySelectorAll('#sheet-root button, .confirm button, [role=dialog] button')].find(x=>x.innerText.trim()==='켜기').click();await w(1500)")
    d = daily(b)
    check("켜짐 · 본인 동의 기다림", d["enabled"] and d["consentBy"] is None, d)
    check("집 상세: 동의를 기다려요", "동의를 기다려요" in text(b))

    # 본인: 동의 카드 → 동의
    a.do("location.reload()", 2500)
    a.do("location.hash='#/';await w(1500)")
    t = text(a)
    check("본인 홈에 동의 부탁 카드", "가족이 '하루 첫 모습 확인'을 켜려고 해요" in t and "영상은 보내지 않아요" in t, t[:300])
    a.do("document.querySelector('[data-action=\"daily.consent-info\"]').click();await w(800)")
    s = sheet(a)
    check("자세히: 첫 모습 시각만, 먼저 묻고 30분 뒤 가족, 119 연락 안 함", "처음 사람을 본 시각" in s and "30분" in s and "119에는 연락하지 않아요" in s, s[:300])
    a.do("document.querySelector('#sheet-root [data-action=\"daily.consent\"][data-v=\"1\"]').click();await w(1500)")
    d = daily(a)
    check("본인이 동의 → 시작", d["enabled"] and d["consentBy"], d)
    check("가족에게 '동의했어요' 알림", wait_for(lambda: any("동의했어요" in n["text"] for n in b.api("GET", "/api/v2/state")["data"]["state"]["notifs"]), 10))

    # 감지 폰이 오늘 처음 사람을 봄 → 집 카드에 시각
    seen = int(time.time() * 1000) - 60_000
    dev.beat(seen)
    b.do("location.hash='#/';await w(300);location.reload()", 2500)
    hhmm = datetime.fromtimestamp(seen / 1000).strftime("%H:%M")
    t = text(b)
    check("가족 홈 집 카드: 오늘 첫 모습 HH:MM", f"오늘 첫 모습 {hhmm}" in t, t[t.find("감지 현황"):t.find("감지 현황") + 160])
    # 2026-12-04 UX 점검 3-2: 홈 맨 위 요약은 '모든 기기가 감지 중이에요', 분수 대신 'N대 중 N대 감지 중'
    hero = b.ev("(document.querySelector('.home-hero__msg')||{}).innerText||''") or ""
    check("홈 요약: 모든 기기가 감지 중이에요 · 1대 중 1대 감지 중", "모든 기기가 감지 중이에요" in hero and "1대 중 1대 감지 중" in hero, hero)
    # 2026-12-04 알림 받을 준비 (UX 점검 R8·권5): 브라우저의 가족에게만 '휴대폰 알림을 받을 수 없어요', 알림 받을 가족이 있으면 그 경고는 없음
    check("가족(브라우저) 홈: 휴대폰 알림을 받을 수 없다는 안내", "이 기기에서는 휴대폰 알림을 받을 수 없어요" in t, t[t.find("감지 현황"):][:300])
    check("알림 받을 가족이 있으면 '알림을 받을 가족이 없어요' 경고 없음", "알림을 받을 가족이 없어요" not in t)
    a.do("location.hash='#/';await w(300);location.reload()", 2500)
    check("감지 대상자 본인에게는 휴대폰 알림 안내 없음", "휴대폰 알림을 받을 수 없어요" not in text(a))

    # 확인 시각을 가족이 바꿈 (선택 상자)
    b.do(f"location.hash='#/family/home/{home}';await w(1500)")
    b.do("const s=document.querySelector('[data-daily-deadline]');s.value='08:30';s.dispatchEvent(new Event('change',{bubbles:true}));await w(1500)")
    check("가족이 확인 시각을 08:30으로", daily(b)["deadline"] == "08:30", daily(b))

    # 모습이 없는 날: 오늘 기록을 지우고, 묻는 중(30분 전에 묻기 시작)으로 만든 뒤 서버가 가족에게 알리게 함
    db(server, "DELETE FROM daily_sightings WHERE home_id = ?", (home,))
    # 시험: 지금 시각과 관계없이 오늘 마감이 지났고, 마감 전부터 켜져 있던 것으로 (복사 DB만)
    db(server, "UPDATE home_daily_check SET deadline = 0, enabled_at = 0, consent_at = 0 WHERE home_id = ?", (home,))
    check("모습이 없으면 서버가 묻기 시작", wait_for(lambda: (daily(a)["today"] or {}).get("state") == "asking", 10), daily(a))
    check("감지 폰에 dailyAsk", dev.beat()["dailyAsk"] is True)
    a.do("location.reload()", 2500)
    t = text(a)
    check("본인 홈: 잘 지내세요? · 네, 괜찮아요", "잘 지내세요?" in t and "네, 괜찮아요" in t, t[:300])
    db(server, "UPDATE daily_sightings SET ask_at = ? WHERE home_id = ? AND day = ?", (int(time.time() * 1000) - 31 * 60_000, home, today()))
    check("30분 지나면 가족에게 알림", wait_for(lambda: (daily(b)["today"] or {}).get("state") == "alerted", 10), daily(b))
    b.do("location.hash='#/';await w(300);location.reload()", 2500)
    t = text(b)
    check("가족 홈: 아직 오늘 모습이 확인되지 않았어요 · 안부를 확인했어요",
          "아직 오늘 모습이 확인되지 않았어요" in t and "안부를 확인했어요" in t and "전화로 안부를 여쭤 보세요" in t, t[:400])
    # 2026-12-04: 안부 확인이 필요하면 홈 맨 위 요약 제목도 바뀜 (기기는 모두 정상이어도)
    hero = b.ev("(document.querySelector('.home-hero__t')||{}).innerText||''") or ""
    check("홈 요약 제목: 안부 확인이 필요한 집이 있어요", hero == "안부 확인이 필요한 집이 있어요", hero)
    check("알림 문구에 119·응급 없음", "119" not in t[:t.find("감지 현황")] and "응급" not in t[:t.find("감지 현황")])
    notifs = b.api("GET", "/api/v2/state")["data"]["state"]["notifs"]
    check("가족 알림센터에 기록", any(n["kind"] == "daily_missed" for n in notifs))
    check("본인에게는 가족 알림이 가지 않음", not any(n["kind"] == "daily_missed" for n in a.api("GET", "/api/v2/state")["data"]["state"]["notifs"]))
    b.do("document.querySelector('[data-action=\"daily.ok\"]').click();await w(1500)")
    t = daily(b)["today"]
    check("가족이 안부 확인 → 끝", t["state"] == "ok" and t["answeredOn"] == "family_phone", t)
    check("가족 홈 집 카드: 'OO님이 안부를 확인했어요'", "안부가족비님이 안부를 확인했어요" in text(b), text(b)[:300])
    check("감지 폰 질문 끝", dev.beat()["dailyAsk"] is False)
    # 2026-12-04 알림센터: 사고 없는 알림(하루 첫 모습)도 눌러서 그 집 상세로 (UX 점검 권12)
    b.do("location.hash='#/notifications';await w(1200)")
    row = b.ev("(()=>{const x=document.querySelector('[data-action=\"notif.item\"][data-kind=\"daily_missed\"]');return x?[x.disabled,x.dataset.go]:null})()")
    check("알림센터: 하루 첫 모습 알림을 누를 수 있음", row is not None and row[0] is False and row[1] == f"/family/home/{home}", row)
    b.do("document.querySelector('[data-action=\"notif.item\"][data-kind=\"daily_missed\"]').click();await w(1200)")
    check("알림을 누르면 그 집 상세로", b.ev("location.hash") == f"#/family/home/{home}", b.ev("location.hash"))

    # 외출·입원 (본인이 설정)
    a.do(f"location.hash='#/family/home/{home}';await w(1500)")
    a.do("document.querySelector('[data-action=\"daily.away\"]').click();await w(800)")
    a.do("document.querySelector('#sheet-root [data-action=\"daily.away-set\"][data-v]').click();await w(1500)")
    check("본인이 '오늘만 쉬기'", daily(a)["awayUntil"] == today(), daily(a))
    check("가족에게 누가 바꿨는지 알림", wait_for(lambda: any("외출·입원" in n["text"] and "안부에이" in n["text"]
                                                     for n in b.api("GET", "/api/v2/state")["data"]["state"]["notifs"]), 10))

    # 본인이 동의 철회 → 꺼짐
    a.do("document.querySelector('[data-action=\"daily.consent\"][data-v=\"0\"]').click();await w(800)")
    a.do("[...document.querySelectorAll('button')].find(x=>x.innerText.trim()==='끄기').click();await w(1500)")
    d = daily(a)
    check("본인이 동의 철회 → 꺼짐", not d["enabled"] and d["consentBy"] is None, d)
    check("실제 119 연락 없음 (사고·문자 없음)", a.api("GET", "/api/v2/state")["data"]["state"]["incidents"] == [])


def main():
    with CopyServer(SERVER_PORT, {"FD_DEV_TOOLS": "1"}) as server, \
            tempfile.TemporaryDirectory(prefix="fall_dl_a_") as pa, tempfile.TemporaryDirectory(prefix="fall_dl_b_") as pb:
        procs = [chrome(PORT_A, pa, server.base), chrome(PORT_B, pb, server.base)]
        try:
            wait_chrome(PORT_A)
            wait_chrome(PORT_B)
            time.sleep(2)
            scenario(Page(PORT_A), Page(PORT_B), server)
        finally:
            for p in procs:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    failed = results.count(False)
    print(f"{results.count(True)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
