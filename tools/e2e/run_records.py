"""After-fall records (3단계, records.js + care.py) with three headless Chromes on a copy of the server.

Checks: the '119에 말할 내용' sheet follows the 소방청 order and writes '확인 안 됨' for what the app does not know; another
person's medicines stay hidden; pressing the app's 119 button only records the press (the dialer is NOT opened in this
test: navigation to tel: is cancelled before the link runs); after the incident ends, reopening the app asks
"119에 통화하셨나요?" once, only to the person who pressed; the call record is visible to the whole group; a care record
entered by family is hidden from the third member until the treated person turns on sharing; the clinician's words are
shown exactly as typed. Test falls from the developer tool only (FD_DEV_TOOLS=1 copy server). Nothing contacts 119.

Run from the project folder with the server venv:  python tools/e2e/run_records.py
"""
import random
import subprocess
import sys
import tempfile
import time

from common import CopyServer
from run_location import Page, chrome, wait_chrome

sys.stdout.reconfigure(encoding="utf-8")
SERVER_PORT, PORTS = 8063, (9294, 9295, 9296)
results = []
NO_DIAL = "window.addEventListener('click',e=>{const a=e.target.closest&&e.target.closest('a[href^=\"tel:\"]');if(a)e.preventDefault()},true);"


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}{' — ' + str(detail)[:220] if detail != '' else ''}", flush=True)


def phone():
    return f"010-{random.randint(2000, 9999)}-{random.randint(1000, 9999)}"


def sheet(p):
    return p.ev("(document.getElementById('sheet-root')||{}).innerText||''") or ""


def overlay(p):
    return p.ev("(document.getElementById('overlay-root')||{}).innerText||''") or ""


def wait_for(fn, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.5)
    return bool(fn())


def incident(p, iid):
    return next(i for i in p.api("GET", "/api/v2/state")["data"]["state"]["incidents"] if i["id"] == iid)


def scenario(a, b, c):
    a.signup("기록에이", phone())
    code = a.api("GET", "/api/v2/state")["data"]["state"]["groups"][0]["invite"]["code"]
    a.api("POST", "/api/v2/me/setup", {"info": {"birth": "1950-03-02", "conditions": ["고혈압"]}, "home": {"mode": "new", "address": ""}})
    home = a.api("GET", "/api/v2/state")["data"]["state"]["homes"][0]["id"]
    b.signup("기록비", phone(), code)
    c.signup("기록씨", phone(), code)
    for p in (a, b, c):
        p.do("location.reload()", 2500)

    # 1. 가족 화면의 '119에 말할 내용'
    a.api("POST", "/api/v2/dev/falls", {"homeId": home, "agoSeconds": 61})   # 60초 무응답 → 가족 알림
    iid = a.api("GET", "/api/v2/state")["data"]["state"]["incidents"][0]["id"]
    check("가족 화면이 뜸", wait_for(lambda: "119에 말할 내용" in overlay(b)), overlay(b)[:120])
    b.do("document.querySelector('#overlay-root [data-action=\"rec.script\"]').click();await w(900)")
    txt = sheet(b)
    order = ["넘어진 분이 있어요", "주소", "지금 상태", "나이 · 지병 · 약", "신고하는 사람", "전화를 끊지 말고 안내를 따르세요"]
    pos = [txt.find(k) for k in order]
    check("소방청 순서대로", all(x >= 0 for x in pos) and pos == sorted(pos), pos)
    check("주소가 없으면 '확인 안 됨'과 대신 말할 것", "확인 안 됨" in txt and "전봇대" in txt)
    # 4단계에서 자세 줄 문구가 바뀜 (자세 정보가 없으면 '(감지 이후 자세 정보 없음)'이 붙음): 두 문구를 각각 확인
    check("지금 모습·일어났는지 알 수 없음", "지금 모습은 알 수 없어요" in txt and "일어났는지는 앱이 알 수 없어요" in txt and "낙상 자세 아님" not in txt)   # 2026-12-04 의도한 변경 (UX 점검): 자세 문구 3-3
    check("답하지 않은 부상 항목은 '확인 안 됨'", "숨쉬기·가슴: 확인 안 됨" in txt, txt[:400])
    check("나이·지병 (그룹 공유 정보)", "만 " in txt and "고혈압" in txt)
    check("다른 사람 약은 본인만", "약 정보: 본인만 볼 수 있음" in txt)
    check("신고하는 사람 = 지금 보는 가족", "기록비" in txt)

    # 2. 119 전화 버튼: 누름만 기록 (이 시험은 전화 앱을 열지 않게 링크 이동을 막음)
    b.do(NO_DIAL + "document.querySelector('#sheet-root [data-call119]').click();await w(1200)")
    inc = incident(b, iid)
    check("119 버튼 누름이 기록됨", len(inc["calls119"]) == 1 and inc["calls119"][0]["prompt"] == "pending", inc["calls119"])
    check("진행 기록에 '통화했는지는 앱이 알 수 없어요'", any("119 전화 버튼을 눌렀어요" in l["text"] for l in inc["log"]))
    b.do("document.querySelector('#sheet-root [data-action=\"sheet.close\"]').click()", 500)
    b.api("POST", f"/api/v2/incidents/{iid}/take-over")
    b.api("POST", f"/api/v2/incidents/{iid}/close")
    check("사고 중에는 묻지 않았음", "통화하셨나요" not in sheet(b))

    # 3. 사고가 끝난 뒤 앱을 다시 열면 한 번 묻기 (누른 사람만)
    for p in (a, b, c):
        p.do("location.reload()", 2500)
    for p in (a, b, c):   # 끝난 사고 화면(E-07)을 닫음
        p.do("const x=document.querySelector('#overlay-root [data-action=\"em.dismiss\"]');if(x){x.click();await w(1200)}")
    b.do("document.dispatchEvent(new Event('visibilitychange'));await w(1200)")
    check("누른 사람에게 '119에 통화하셨나요?'", wait_for(lambda: "119에 통화하셨나요?" in sheet(b), 10), sheet(b)[:120])
    check("누르지 않은 가족에게는 묻지 않음", "통화하셨나요" not in sheet(c) and "통화하셨나요" not in sheet(a))
    b.do("document.querySelector('#sheet-root [data-action=\"rec.p-called\"]').click();await w(600);"
         "document.querySelector('#sheet-root [data-group=\"ambulance\"] [data-v=\"yes\"]').click();"
         "document.querySelector('#sheet-root [data-group=\"transported\"] [data-v=\"yes\"]').click();"
         "document.getElementById('rec-hospital').value='한빛병원';"
         "document.querySelector('#sheet-root [data-action=\"rec.call-save\"]').click();await w(1500)")
    rec = incident(b, iid)["calls119"][0]
    check("통화 기록 저장", (rec["called"], rec["ambulance"], rec["transported"], rec["hospital"]) == ("yes", "yes", "yes", "한빛병원"), rec)
    b.do("location.reload()", 2500)
    b.do("document.dispatchEvent(new Event('visibilitychange'));await w(1000)")
    check("다시 열어도 다시 묻지 않음", "통화하셨나요" not in sheet(b))

    # 4. 사고 기록 상세: 통화 기록은 그룹 모두, 진료 기록은 본인·입력자만 (공유 동의 전)
    c.do("location.reload()", 2500)   # 다른 사람이 입력한 것: 새로 받은 상태로 (사고 기록 화면은 자동으로 다시 그리지 않음)
    c.do(f"location.hash='#/history/{iid}';await w(1500)")
    page_c = c.text()
    # 2026-12-03 사용자 결정: 119 관련 화면은 '모의 119'로 표시 (예전 '모의 표시 없음'을 대신함)
    check("다른 가족도 119 통화 기록을 봄", "직접 입력한 119 통화 기록" in page_c and "한빛병원" in page_c, [k for k in ("직접 입력한 119 통화 기록", "실제 119", "모의", "한빛병원") if k in page_c])
    b.do(f"location.hash='#/history/{iid}';await w(1500);document.querySelector('[data-action=\"rec.care-add\"]').click();await w(800);"
         "document.querySelector('#sheet-root [data-group=\"place\"] [data-v=\"er\"]').click();"
         "document.querySelector('#sheet-root [data-group=\"tests\"] [data-v=\"ct\"]').click();"
         "document.querySelector('#sheet-root [data-group=\"tests\"] [data-v=\"xray\"]').click();"
         "document.getElementById('rec-clin').value='뼈에는 이상 없음.\\n2주 뒤 다시 오라고 함';"
         "document.querySelector('#sheet-root [data-action=\"rec.care-save\"]').click();await w(1500)")
    page_b = b.text()
    check("가족이 진료 기록을 대신 입력", "진료 기록" in page_b and "응급실" in page_b and "엑스레이, CT" in page_b, page_b[-500:])
    check("의료진 안내를 입력한 글 그대로", "뼈에는 이상 없음.\n2주 뒤 다시 오라고 함" in page_b)
    check("'기록비님이 입력' 표시", "기록비님이 입력" in page_b)
    a.do("location.reload()", 2500)   # 다른 사람이 입력한 것: 새로 받은 상태로
    a.do(f"location.hash='#/history/{iid}';await w(1500)")
    check("진료받은 본인은 봄", "뼈에는 이상 없음" in a.text())
    c.do("location.reload()", 2500)
    c.do(f"location.hash='#/history/{iid}';await w(1500)")
    check("다른 가족은 공유 동의 전에는 못 봄", "뼈에는 이상 없음" not in c.text() and "볼 수 있는 진료 기록이 없어요" in c.text())

    # 5. 본인이 '진료 기록 가족과 공유'를 켜면 보이고, 끄면 다시 숨김
    a.do("location.hash='#/settings/profile';await w(1500);document.querySelector('[data-action=\"rec.care-share\"]').click();await w(800);"
         "const ok=[...document.querySelectorAll('#sheet-root button')].find(x=>x.textContent.includes('동의하고 공유'));if(ok){ok.click();await w(1500)}")
    check("동의하면 켜짐 표시", "켜짐" in (a.ev("(document.getElementById('care-consent')||{}).innerText||''") or ""))
    c.do("location.reload()", 2500)
    c.do(f"location.hash='#/history/{iid}';await w(1500)")
    check("공유를 켜면 다른 가족도 봄", "뼈에는 이상 없음" in c.text())
    a.do("document.querySelector('[data-action=\"rec.care-share\"]').click();await w(1500)")
    c.do("location.reload()", 2500)
    c.do(f"location.hash='#/history/{iid}';await w(1500)")
    check("공유를 끄면 지난 기록도 다시 숨김", "뼈에는 이상 없음" not in c.text())


def main():
    with CopyServer(SERVER_PORT, {"FD_DEV_TOOLS": "1"}) as server, \
            tempfile.TemporaryDirectory(prefix="fall_rec_a_") as pa, tempfile.TemporaryDirectory(prefix="fall_rec_b_") as pb, \
            tempfile.TemporaryDirectory(prefix="fall_rec_c_") as pc:
        procs = [chrome(port, d, server.base) for port, d in zip(PORTS, (pa, pb, pc))]
        try:
            for port in PORTS:
                wait_chrome(port)
            time.sleep(2)
            scenario(*(Page(port) for port in PORTS))
        finally:
            for p in procs:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
            time.sleep(1)
    failed = results.count(False)
    print(f"{results.count(True)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
