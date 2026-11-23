"""The doctor's record (7단계, record.js + manual_falls.py) with two headless Chromes on a copy of the server.

Two test falls for one person (answered and closed), a 24 h check with "1시간 넘게 못 일어남: 네" for the first, a long
confirmed lying stretch put into the copy's database for the second, a care record entered by the person, and one
missed fall + one near fall added by the family. Checks: the 12-month summary counts falls (detected + added) and near
falls separately; the guideline lines read 예 / 확인 안 됨 / 앱에서 묻지 않음 from what the viewer may see (the family
does not see the person's care record without consent, so 'treated' is 확인 안 됨 for them); each incident shows the
lying stretch and how 'long lie' was known; the closing line says it is not a diagnosis; the print button is there (not
pressed: it opens the print dialog); the family can delete what they added. Test falls from the developer tool only.

Run from the project folder with the server venv:  python tools/e2e/run_record.py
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
SERVER_PORT, PORT_A, PORT_B = 8067, 9301, 9302
results = []
H = 3_600_000


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}{' — ' + str(detail)[:240] if detail != '' else ''}", flush=True)


def phone():
    return f"010-{random.randint(2000, 9999)}-{random.randint(1000, 9999)}"


def text(p):
    return p.ev("document.body.innerText") or ""


def state(p):
    return p.api("GET", "/api/v2/state")["data"]["state"]


def fall_and_close(a, home, n):
    a.api("POST", "/api/v2/dev/falls", {"homeId": home})
    iid = state(a)["incidents"][0]["id"]
    a.api("POST", f"/api/v2/incidents/{iid}/self-ok")
    for k in range(12):
        inc = next(i for i in state(a)["incidents"] if i["id"] == iid)
        if inc["status"] == "closed":
            break
        item = inc["injury"]["next"]
        a.api("POST", f"/api/v2/incidents/{iid}/answers",
              {"item": item, "answer": "hip_leg:much" if item == "pain" else "yes" if item == "getup" else "no", "uid": f"rec-{n}-{k:04d}x"})
    return iid


def scenario(a, b, server):
    a.signup("기록대상에이", phone())
    code = state(a)["groups"][0]["invite"]["code"]
    a.api("POST", "/api/v2/me/setup", {"info": {"birth": "1948-05-01", "conditions": ["고혈압"]}, "home": {"mode": "new", "address": ""}})
    home = state(a)["homes"][0]["id"]
    me = state(a)["people"][0]["id"]
    b.signup("기록가족비", phone(), code)

    i1 = fall_and_close(a, home, 1)
    i2 = fall_and_close(a, home, 2)
    db = sqlite3.connect(server.db_path, timeout=10)
    now = int(time.time() * 1000)
    db.execute("UPDATE incident_followups SET due_at = ? WHERE incident_id = ? AND phase = 24", (now - 1000, i1))
    det2 = db.execute("SELECT detected_at FROM incidents WHERE id = ?", (i2,)).fetchone()[0]
    for k in range(0, 61 * 6 + 1):   # 두 번째 사고: 10초마다 '누운 자세' 보고가 61분 동안 (실제 자세 보고 간격, 감지 폰 대신 넣음)
        db.execute("INSERT INTO incident_posture (incident_id, device_id, posture, persons, observed_at, source) VALUES (?, 'dev', 'lying', 1, ?, 'heartbeat')",
                   (i2, det2 + k * 10_000))
    db.commit()
    db.close()
    time.sleep(2.5)   # 서버가 24시간 확인을 '지금'으로 바꿀 때까지
    c24 = next(c for c in next(i for i in state(a)["incidents"] if i["id"] == i1)["tracking"]["checks"] if c["phase"] == 24)
    check("24시간 확인에 '1시간 넘게 못 일어남' 질문", c24.get("questions", {}).get("askLongLie") is True, c24.get("questions"))
    r = a.api("POST", f"/api/v2/followups/{c24['id']}/answers",
              {"answers": {"redFlags": [], "pain": "hip_leg:little", "compare": {"hip_leg": "better"}, "daily": "yes", "care": "clinic", "longLie": "yes"},
               "uid": "record-e2e-0001"})
    check("24시간 확인 답 저장", r["status"] == 200, r)
    a.api("POST", f"/api/v2/incidents/{i1}/care", {"subjectId": me, "status": "done", "place": "clinic", "tests": ["xray"], "clinicianNote": "타박상"})

    # 가족이 카메라가 놓친 낙상·넘어질 뻔함을 추가 (화면에서)
    b.do("location.reload()", 2500)
    b.do("const x=document.querySelector('#overlay-root [data-action=\"em.dismiss\"]');if(x){x.click();await w(1000)}")
    b.do("location.hash='#/history';await w(1500)")
    check("낙상 이력 위에 진료용 기록 버튼", "진료용 기록 (의사에게 보여 주기)" in text(b), text(b)[:200])
    b.do("document.querySelector('[data-action=\"rec.open\"]').click();await w(1500)")
    for kind, place in (("fall", "계단"), ("near_miss", "욕실")):
        b.do("document.querySelector('[data-action=\"rec.mf-add\"]').click();await w(800);"
             + (f"document.querySelector('#sheet-root [data-v=\"{kind}\"]').click();" if kind != "fall" else "") +   # '넘어짐'은 처음부터 골라져 있음
             f"document.getElementById('mf-place').value='{place}';"
             "document.querySelector('#sheet-root [data-action=\"rec.mf-save\"]').click();await w(1500)")
    page_b = text(b)
    check("12개월: 넘어짐 = 감지 2 + 직접 추가 1", "넘어짐 3번" in page_b and "앱이 감지 2 · 직접 추가 1" in page_b, page_b[:400])
    check("넘어질 뻔함은 따로 셈", "넘어질 뻔함 1번" in page_b)
    check("2번 이상 넘어짐: 예", "지난 12개월 동안 2번 이상 넘어짐\t예" in page_b or "2번 이상 넘어짐\n예" in page_b, page_b[page_b.find("세계"):page_b.find("세계") + 200])
    check("1시간 이상 못 일어남: 예", "1시간 이상 혼자 일어나지 못함\t예" in page_b or "1시간 이상 혼자 일어나지 못함\n예" in page_b)
    check("가족에게는 본인 진료 기록이 안 보여 '치료' 확인 안 됨", "타박상" not in page_b and ("진료를 받았다는 기록)\t확인 안 됨" in page_b or "진료를 받았다는 기록)\n확인 안 됨" in page_b))
    check("의식을 잃었을 가능성: 앱에서 묻지 않음", "앱에서 묻지 않음" in page_b)
    check("사고마다 자세 기록과 '1시간' 근거", "감지 폰이 1시간 넘게 누운 자세를 확인" in page_b and "24시간 확인에서 답함" in page_b)
    check("의사에게 물어볼 것", "누웠을 때와 섰을 때 혈압" in page_b and "뼈 건강" in page_b)
    check("맺음: 진단이 아님", "가족이 기록한 참고 자료이며 진단이 아닙니다" in page_b)
    check("PDF로 저장·인쇄 버튼 (누르지 않음)", "PDF로 저장·인쇄" in page_b)
    check("직접 추가한 기록 (입력한 사람)", "계단" in page_b and "기록가족비님이 입력" in page_b)

    a.do("location.reload()", 2500)
    a.do("const x=document.querySelector('#overlay-root [data-action=\"em.dismiss\"]');if(x){x.click();await w(1000)}")
    a.do(f"location.hash='#/record/{me}';await w(1500)")
    page_a = text(a)
    check("본인에게는 자기 진료 기록이 보임 → 치료: 예", "타박상" in page_a and ("진료를 받았다는 기록)\t예" in page_a or "진료를 받았다는 기록)\n예" in page_a), page_a[page_a.find("세계"):page_a.find("세계") + 200])
    check("본인 화면에도 직접 추가한 기록", "넘어짐 3번" in page_a)

    b.do("document.querySelector('[data-action=\"rec.mf-del\"]').click();await w(800);"
         "const ok=[...document.querySelectorAll('#sheet-root button')].find(x=>x.textContent.trim()==='지우기');if(ok){ok.click();await w(1500)}")
    check("입력한 가족이 지움", len(state(b)["manualFalls"]) == 1, state(b)["manualFalls"])


def main():
    with CopyServer(SERVER_PORT, {"FD_DEV_TOOLS": "1"}) as server, \
            tempfile.TemporaryDirectory(prefix="fall_rec7_a_") as pa, tempfile.TemporaryDirectory(prefix="fall_rec7_b_") as pb:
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
