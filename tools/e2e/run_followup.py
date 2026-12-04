"""Checks 24/48/72 hours after a fall (5-1단계, followup.js + followups.py) with two headless Chromes on a copy of the server.

The check times are brought forward in the copy's database instead of waiting a day. Checks: an ended incident shows a
home card with the next check; when due, the person answers step by step (danger signs, pain, comparison with the answers
right after the fall, daily life, care) and a new pain site gives "오늘 진료를 받아 보세요" with the family told; a
family member answers the next check for the person, a danger sign gives "지금 바로 진료가 필요해요" (the 119 link is
only checked, never pressed) and the person is told; the incident record lists who answered on which phone; '증상이
생겼어요' tells the family; '다 나았어요' ends with the closing notice. Test falls from the developer tool only.

Run from the project folder with the server venv:  python tools/e2e/run_followup.py
"""
import random
import sqlite3
import subprocess
import sys
import tempfile
import time

from common import CopyServer
from run_location import Page, chrome, wait_chrome

sys.stdout.reconfigure(encoding="utf-8")
SERVER_PORT, PORT_A, PORT_B = 8065, 9299, 9300
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}{' — ' + str(detail)[:220] if detail != '' else ''}", flush=True)


def phone():
    return f"010-{random.randint(2000, 9999)}-{random.randint(1000, 9999)}"


def text(p):
    return p.ev("document.body.innerText") or ""


def wait_for(fn, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.5)
    return bool(fn())


def click(p, action, extra="", wait=900):
    p.do(f"document.querySelector('[data-action=\"{action}\"]{extra}').click()", wait)


def confirm(p, label):
    p.do(f"const b=[...document.querySelectorAll('#sheet-root button')].find(x=>x.textContent.trim()==='{label}');if(b)b.click()", 1500)


def bring_forward(server, iid, phase):
    c = sqlite3.connect(server.db_path, timeout=10)
    now = int(time.time() * 1000)
    c.execute("UPDATE incident_followups SET due_at = ? WHERE incident_id = ? AND phase = ?", (now - 1000, iid, phase))
    c.commit()
    c.close()


def tracking(p, iid):
    return next(i for i in p.api("GET", "/api/v2/state")["data"]["state"]["incidents"] if i["id"] == iid)["tracking"]


def kinds(p):
    return [n["kind"] for n in p.api("GET", "/api/v2/state")["data"]["state"]["notifs"]]


def scenario(a, b, server):
    a.signup("추적에이", phone())
    code = a.api("GET", "/api/v2/state")["data"]["state"]["groups"][0]["invite"]["code"]
    a.api("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})
    home = a.api("GET", "/api/v2/state")["data"]["state"]["homes"][0]["id"]
    b.signup("추적비", phone(), code)

    # 낙상 → 본인이 '괜찮아요' 뒤 답 (엉덩이·다리 많이 아픔) → 끝남
    a.api("POST", "/api/v2/dev/falls", {"homeId": home})
    iid = a.api("GET", "/api/v2/state")["data"]["state"]["incidents"][0]["id"]
    a.api("POST", f"/api/v2/incidents/{iid}/self-ok")
    for n in range(12):
        inc = next(i for i in a.api("GET", "/api/v2/state")["data"]["state"]["incidents"] if i["id"] == iid)
        if inc["status"] == "closed":
            break
        item = inc["injury"]["next"]
        a.api("POST", f"/api/v2/incidents/{iid}/answers",
              {"item": item, "answer": "hip_leg:much" if item == "pain" else "yes" if item == "getup" else "no", "uid": f"fu-e2e-{n:04d}"})
    for p in (a, b):
        p.do("location.reload()", 2500)
        p.do("const x=document.querySelector('#overlay-root [data-action=\"em.dismiss\"]');if(x){x.click();await w(1200)}")
        p.do("location.hash='#/';await w(1200)")
    check("홈에 낙상 뒤 확인 카드와 다음 확인 시각", "내 낙상 뒤 확인" in text(a) and "다음 확인:" in text(a) and "24시간 확인" in text(a), text(a)[:300])  # 2026-12-04 의도한 변경: 카드 제목 '낙상 뒤 확인 · 나' → '내 낙상 뒤 확인' (UX 점검 3-3)
    check("가족 홈에도 카드", "추적에이님의 낙상 뒤 확인" in text(b))  # 2026-12-04 의도한 변경: 카드 제목 '낙상 뒤 확인 · 추적에이님' → '추적에이님의 낙상 뒤 확인' (UX 점검 3-3)

    # 24시간 확인: 본인이 단계별로 답함
    bring_forward(server, iid, 24)
    check("확인 시간이 되면 '지금 확인하기'", wait_for(lambda: "지금 확인하기" in text(a), 20))
    check("본인에게 확인 알림", "followup_due" in kinds(a) and "followup_due" not in kinds(b))
    click(a, "fu.open", wait=1200)
    # 7단계: 24시간 확인 첫 질문으로 '1시간 넘게 못 일어남'이 더해짐 (의도된 변경)
    check("24시간 확인: 1시간 넘게 못 일어남 질문", "1시간 넘게 걸렸나요" in text(a))
    click(a, "fu.longlie", '[data-v="no"]')
    check("위험 신호 질문 (공식 근거 문구)", "머리가 점점 더 아파요" in text(a) and "콜라처럼" in text(a) and "귀" not in text(a), text(a)[:200])
    click(a, "fu.red-none")
    check("지금 아픈 곳", "지금 아픈 곳이 있나요?" in text(a))
    click(a, "fu.pain", '[data-site="hip_leg"][data-lv="much"]', 400)
    click(a, "fu.pain", '[data-site="arm"][data-lv="little"]', 400)
    click(a, "fu.next")
    check("낙상 당시와 비교", "낙상 당시 엉덩이·다리가 많이 아프다고 하셨어요" in text(a), text(a)[:200])
    click(a, "fu.cmp", '[data-v="same"]')
    click(a, "fu.daily", '[data-v="yes"]')
    click(a, "fu.care", '[data-v="not_yet"]', 2000)
    check("새로 아픈 곳 → '오늘 진료를 받아 보세요'", "오늘 진료를 받아 보세요" in text(a) and "새로 아픈 곳이 생겼어요" in text(a), text(a)[:300])
    check("가족에게 알림", wait_for(lambda: "followup_today" in kinds(b), 10))

    # 48시간 확인: 가족이 대신 답함, 위험 신호
    bring_forward(server, iid, 48)
    b.do("location.hash='#/';await w(500)")
    # 2026-12-04: 48시간 카드인지까지 기다림 (24시간 확인의 옛 카드가 남아 있는 순간을 읽고 옛 확인을 연 일이 있음, 기대값은 더 엄격해짐)
    check("가족 카드: 대신 답할 수 있어요", wait_for(lambda: "48시간 뒤 확인할 때예요 (대신 답할 수 있어요)" in text(b), 20))
    click(b, "fu.open", wait=1200)
    # 화면이 다 그려질 때까지 기다림 (2026-11-23 컴퓨터가 바쁠 때 제목만 보인 순간을 읽어 3번 실패, 기대값은 그대로)
    check("대신 답하는 중 표시", wait_for(lambda: "추적에이님 대신 답하고 있어요" in text(b), 10), text(b)[:300])
    click(b, "fu.red", '[data-v="drowsy"]', 500)
    click(b, "fu.next")
    click(b, "fu.pain-none")
    for _ in range(4):   # 지난 확인과 비교 (엉덩이·다리, 팔): 비교 질문이 보이는 동안만 누름 (화면 바뀌는 시점에 따라 흔들리지 않게)
        if not wait_for(lambda: "지금은 어떤가요" in text(b) or "평소와 같나요" in text(b), 5) or "평소와 같나요" in text(b):
            break
        click(b, "fu.cmp", '[data-v="better"]')
    check("비교를 마치고 평소 생활 질문", wait_for(lambda: "평소와 같나요" in text(b), 5), text(b)[:120])
    click(b, "fu.daily", '[data-v="yes"]')
    click(b, "fu.care", '[data-v="not_yet"]', 2000)
    check("위험 신호 → '지금 바로 진료가 필요해요'", "지금 바로 진료가 필요해요" in text(b), text(b)[:300])
    # 2026-12-03 사용자 결정: 실제 119 전화는 절대 걸리지 않게 (tel: 링크 없음, '모의 119 전화' 버튼)
    mock = b.ev("(()=>{const x=document.querySelector('[data-call119]');return x?x.tagName+'|'+(x.getAttribute('href')||'')+'|'+x.innerText:''})()") or ""
    check("모의 119 전화 버튼 (tel: 링크 없음)", mock.startswith("BUTTON||") and "모의 119 전화" in mock
          and not b.ev("!!document.querySelector('a[href^=\"tel:119\"]')"), mock)
    check("본인에게 알림", wait_for(lambda: "followup_now" in kinds(a), 10))
    c48 = next(c for c in tracking(a, iid)["checks"] if c["phase"] == 48)
    check("가족 폰에서 대신 답함으로 기록", (c48["answeredOn"], c48["result"]) == ("family_phone", "now"), c48)

    # 사고 기록, 증상이 생겼어요, 다 나았어요
    a.do("location.reload()", 2500)   # 가족이 답한 것: 새로 받은 상태로 (사고 기록 화면은 자동으로 다시 그리지 않음)
    a.do(f"location.hash='#/history/{iid}';await w(1500)")
    page = text(a)
    check("사고 기록에 확인 기록 (누가·어느 폰)", "낙상 뒤 확인" in page and "추적비" in page and "가족 폰" in page and "지금 진료 필요" in page, page[:400])
    a.do("location.hash='#/';await w(1200)")
    # 2026-12-03 사용자 요청: 먼저 증상을 고르고, 위험 증상이면 '지금 바로 진료' + 119·가족에게 알리기 (누르자마자 알리지 않음)
    click(a, "fu.symptom", wait=800)
    check("증상이 생겼어요 → 먼저 증상 목록", "하나라도 있으면 바로 진료가 필요해요" in (a.ev("document.getElementById('sheet-root').innerText") or ""))
    a.do("document.querySelector('#sheet-root [data-action=\"fu.sym\"][data-v=\"vomit\"]').click();await w(300);"
         "document.querySelector('#sheet-root [data-action=\"fu.sym-next\"]').click();await w(500)")
    sheet_txt = a.ev("document.getElementById('sheet-root').innerText") or ""
    check("위험 증상 → 진료 안내와 119·가족에게 알리기", "지금 바로 진료가 필요해요" in sheet_txt and "모의 119 전화" in sheet_txt and "가족에게 알리기" in sheet_txt, sheet_txt[:200])
    time.sleep(2)
    check("고르기만 해서는 가족에게 알리지 않음", "followup_symptom" not in kinds(b))
    a.do("document.querySelector('#sheet-root [data-action=\"fu.sym-notify\"]').click();await w(1200)")
    check("가족에게 알림 (증상)", wait_for(lambda: "followup_symptom" in kinds(b), 10))
    a.do("document.querySelector('#sheet-root [data-action=\"sheet.close\"]').click()", 500)
    click(a, "fu.recovered", wait=800)
    confirm(a, "네")
    sheet = a.ev("document.getElementById('sheet-root').innerText") or ""
    check("다 나았어요 → 마지막 안내", "진단이 아니며 이상이 없음을 보장하지 않습니다" in sheet, sheet[:200])
    t = tracking(a, iid)
    check("추적 끝 (본인)", (t["state"], t["endReason"]) == ("ended", "self"), t["state"])
    a.do("document.querySelector('#sheet-root [data-action=\"sheet.close\"]').click();location.hash='#/';await w(1200)")
    check("홈 카드가 사라짐", "낙상 뒤 확인 ·" not in text(a))


def main():
    with CopyServer(SERVER_PORT, {"FD_DEV_TOOLS": "1"}) as server, \
            tempfile.TemporaryDirectory(prefix="fall_fu_a_") as pa, tempfile.TemporaryDirectory(prefix="fall_fu_b_") as pb:
        procs = [chrome(PORT_A, pa, server.base), chrome(PORT_B, pb, server.base)]
        try:
            wait_chrome(PORT_A)
            wait_chrome(PORT_B)
            time.sleep(2)
            scenario(Page(PORT_A), Page(PORT_B), server)
        finally:
            for p in procs:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
            time.sleep(1)
    failed = results.count(False)
    print(f"{results.count(True)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
