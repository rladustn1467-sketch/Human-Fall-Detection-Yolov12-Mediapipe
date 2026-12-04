"""Injury questions right after a fall (2-1단계, emergency.js + injury.py) with two headless Chromes on a copy of the
server: '괜찮아요' → questions → closed without a family alert; going back to a previous question; '도움이 필요해요' →
questions → warning answer → '움직이지 말고 기다리세요' and the family screen summary; 119 confirmation; history.
Test falls from the developer tool only (FD_DEV_TOOLS=1 copy server). Nothing contacts 119.

Run from the project folder with the server venv:  python tools/e2e/run_injury.py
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
SERVER_PORT, PORT_A, PORT_B = 8062, 9292, 9293
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}{' — ' + str(detail)[:200] if detail != '' else ''}", flush=True)


def phone():
    return f"010-{random.randint(2000, 9999)}-{random.randint(1000, 9999)}"


def overlay(p):
    return p.ev("(document.getElementById('overlay-root')||{}).innerText||''") or ""


def wait_text(p, text, seconds=15):
    """화면 상태는 몇 초마다 새로 받으므로, 글자가 보일 때까지 기다림."""
    end = time.time() + seconds
    while time.time() < end:
        if text in overlay(p):
            return True
        time.sleep(0.5)
    return False


def click_answer(p, v):
    p.do(f"document.querySelector('[data-action=\"inj.ans\"][data-v=\"{v}\"]').click();await w(1300)")


def scenario(a, b, server):
    a.signup("부상에이", phone())
    code = a.api("GET", "/api/v2/state")["data"]["state"]["groups"][0]["invite"]["code"]
    a.api("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})
    home = a.api("GET", "/api/v2/state")["data"]["state"]["homes"][0]["id"]
    b.signup("부상비", phone(), code)
    a.do("location.reload()", 2500)
    b.do("location.reload()", 2500)

    # 1. '괜찮아요' → 질문 → 위험 없이 끝나면 종료 (가족 알림 없음)
    a.api("POST", "/api/v2/dev/falls", {"homeId": home})
    check("낙상 화면이 뜸", wait_text(a, "괜찮으세요?"), overlay(a)[:80])   # 2026-12-04 의도한 변경 (UX 점검): 첫 화면 문구 '넘어지신 것 같아요. 괜찮으세요?'
    a.do("document.querySelector('[data-action=\"em.ok\"]').click();await w(1500)")
    txt = overlay(a)
    check("'괜찮아요' 뒤 첫 질문", "숨쉬기 힘들거나 가슴이 아프세요?" in txt, txt[:120])
    check("넘어진 사람 화면에 경과 시간 없음", "경과" not in txt)
    check("큰 버튼 네·아니요·모르겠어요", all(x in txt for x in ("네", "아니요", "모르겠어요")))
    click_answer(a, "no")
    check("다음 질문: 머리 부딪힘", "넘어질 때 머리를 부딪히셨어요?" in overlay(a))
    a.do("document.querySelector('[data-action=\"inj.back\"]').click();await w(800)")
    check("이전 질문으로 돌아감", "숨쉬기 힘들거나" in overlay(a))
    click_answer(a, "unknown")   # 답을 바꿈
    for _ in range(7):           # 머리 ~ 구토: 모두 아니요
        click_answer(a, "no")
    check("아픈 곳 질문", "아픈 곳이 있으세요?" in overlay(a), overlay(a)[:80])   # 2026-12-04 의도한 변경 (UX 점검): 높임말 통일
    a.do("document.querySelector('[data-action=\"inj.pain\"][data-site=\"hip_leg\"][data-lv=\"little\"]').click();await w(400);"
         "document.querySelector('[data-action=\"inj.pain-done\"]').click();await w(2000)")
    st = a.api("GET", "/api/v2/state")["data"]["state"]
    first = st["incidents"][0]
    check("숨쉬기를 '모르겠어요'로 바꾼 뒤 '혼자 일어남'은 묻지 않고 종료",
          first["status"] == "closed" and first["result"] == "self" and first["injury"]["state"] == "done", first["status"])
    check("되돌려 바꾼 답이 저장됨", first["injury"]["answers"]["breath"]["answer"] == "unknown")
    notifs_b = b.api("GET", "/api/v2/state")["data"]["state"]["notifs"]
    check("가족에게는 끝난 뒤 요약 알림만 (60초 전에 응답)", [n["kind"] for n in notifs_b if n.get("incidentId") == first["id"]] == ["quiet_closed"])   # 2026-12-04 의도한 변경 (UX 점검): 필4 가족 모르게 끝나지 않게

    # 2. '도움이 필요해요' → 질문 → 위험 답 → 멈춤
    a.api("POST", "/api/v2/dev/falls", {"homeId": home})
    wait_text(a, "괜찮으세요?")
    a.do("document.querySelector('[data-action=\"em.help\"]').click();await w(1500)")
    txt = overlay(a)
    check("도움 요청 뒤에도 질문", "숨쉬기 힘들거나" in txt and "도움을 요청했어요" in txt, txt[:120])
    click_answer(a, "no")
    click_answer(a, "yes")   # 머리 부딪힘: 위험 답
    txt = overlay(a)
    check("위험 답이면 '움직이지 말고 기다리세요'", "움직이지 말고 기다리세요" in txt, txt[:160])
    check("위험 답 뒤 질문을 멈춤", "목·허리·엉덩이" not in txt)
    b.do("location.reload()", 3000)
    fam = overlay(b)
    check("가족 화면: 감지 기준 경과 시간", "낙상 감지 후" in fam and "경과" in fam, fam[:200])
    check("가족 화면: 지금 모습·일어났는지 알 수 없음", "지금 모습은 알 수 없어요" in fam and "일어났는지는 앱이 알 수 없어요" in fam)   # 2026-12-04 의도한 변경 (UX 점검): 자세 문구 3-3
    check("가족 화면: 부상 확인 요약 (위험 답 먼저)", "부상 확인" in fam and "머리 부딪힘: 네" in fam, fam[:400])
    check("가족 화면: 확인 안 된 항목 수", "확인 안 된 항목" in fam)
    check("'바닥에 N분'이라고 쓰지 않음", "바닥에" not in fam)
    b.do("document.querySelector('[data-action=\"em.report-family\"]').click();await w(1200)")
    check("119 신고 확인 화면에 부상 확인 답", "부상 확인 (본인 답)" in overlay(b) and "머리 부딪힘" in overlay(b))
    b.do("document.querySelector('[data-action=\"em.back\"]').click();await w(800)")
    inc2 = a.api("GET", "/api/v2/state")["data"]["state"]["incidents"][0]
    b.api("POST", f"/api/v2/incidents/{inc2['id']}/take-over")
    b.api("POST", f"/api/v2/incidents/{inc2['id']}/close")

    # 3. 사고 기록에 부상 확인
    b.do("location.reload()", 2500)   # API 로 닫았으므로 화면 상태를 새로 받음
    b.do(f"location.hash='#/history/{inc2['id']}';await w(1500)")
    page = b.ev("(document.getElementById('view')||document.querySelector('main')||document.body).innerText") or ""
    check("사고 기록에 부상 확인 요약", "부상 확인" in page and "머리 부딪힘" in page,
          b.ev("location.hash") + " " + page[:300] + " / injury=" + str(b.ev(f"JSON.stringify((FD.Store.Sel.historyItem('{inc2['id']}')||{{}}).injury)"))[:200])

    # 4. 감지 폰이 먼저 묻는 사고 (2-2단계): 30초 전에는 본인 폰에 질문 없음, 30초 뒤에는 본인 폰에서도 질문
    a.api("POST", "/api/v2/dev/falls", {"homeId": home})
    wait_text(a, "괜찮으세요?")
    inc4 = a.api("GET", "/api/v2/state")["data"]["state"]["incidents"][0]
    c = sqlite3.connect(server.db_path, timeout=10)
    # 개발용 낙상(source 'dev')은 질문을 본인 폰 버튼 뒤에 시작하므로, 감지 폰 낙상처럼 감지 시각에 'device' 로 시작
    c.execute("INSERT INTO incident_injury_checks (incident_id, state, started_at, started_by) VALUES (?, 'asking', ?, 'device')",
              (inc4["id"], inc4["detectedAt"]))
    c.commit()
    a.do("location.reload()", 2500)
    txt = overlay(a)
    check("감지 폰이 묻는 동안 본인 폰은 '괜찮으세요?' 화면", "괜찮으세요?" in txt and "숨쉬기 힘들거나" not in txt, txt[:120])   # 2026-12-04 의도한 변경 (UX 점검): 첫 화면 문구
    c.execute("UPDATE incident_injury_checks SET started_at = started_at - 31000 WHERE incident_id = ?", (inc4["id"],))
    c.execute("UPDATE incidents SET detected_at = detected_at - 31000 WHERE id = ?", (inc4["id"],))
    c.commit()
    c.close()
    a.do("location.reload()", 2500)   # DB 를 직접 고쳤으므로 상태를 새로 받음 (실제로는 시간이 지나며 화면이 바뀜)
    check("감지 폰 30초 무응답 → 본인 폰에서도 질문", wait_text(a, "감지 폰에 답이 없어 여기서도 여쭤볼게요", 15), overlay(a)[:160])
    txt = overlay(a)
    check("본인 폰 질문 화면에 '괜찮아요'·'도움이 필요해요' 버튼도", "숨쉬기 힘들거나" in txt and "괜찮아요" in txt and "도움이 필요해요" in txt)
    click_answer(a, "no")
    st4 = next(i for i in a.api("GET", "/api/v2/state")["data"]["state"]["incidents"] if i["id"] == inc4["id"])
    check("본인 폰 답은 '본인 폰'으로 저장", st4["injury"]["answers"]["breath"]["on"] == "own_phone", st4["injury"]["answers"])
    b.api("POST", f"/api/v2/incidents/{inc4['id']}/take-over")
    b.api("POST", f"/api/v2/incidents/{inc4['id']}/close")

    # 5. '잘못 감지됐어요' (UX 점검 권1, 2026-12-04): 넘어진 분 화면에서 바로 끝냄, 가족에게 알림, 낙상 뒤 확인 없음
    # 앞 사고는 가족 알림(60초) 뒤에야 가족이 맡고 끝낼 수 있으므로, 끝날 때까지 기다린 뒤 새 낙상을 만듦
    st = lambda: next(i for i in a.api("GET", "/api/v2/state")["data"]["state"]["incidents"] if i["id"] == inc4["id"])["status"]
    end = time.time() + 90
    while st() not in ("closed", "reported") and time.time() < end:
        b.api("POST", f"/api/v2/incidents/{inc4['id']}/take-over")
        b.api("POST", f"/api/v2/incidents/{inc4['id']}/close")
        time.sleep(3)
    check("앞 사고가 끝남", st() == "closed", st())
    a.api("POST", f"/api/v2/incidents/{inc4['id']}/dismiss")
    a.do("location.reload()", 2500)   # 앞 사고의 끝 화면을 닫은 상태로 다시 그림
    a.api("POST", "/api/v2/dev/falls", {"homeId": home})
    check("새 낙상 화면", wait_text(a, "괜찮으세요?"), overlay(a)[:80])
    txt = overlay(a)
    check("넘어진 분 화면: 주 버튼 2개 + 모의 119 전화 하나 + 잘못 감지", "괜찮아요" in txt and "도움이 필요해요" in txt
          and txt.count("모의 119") == 1 and "잘못 감지됐어요" in txt and "모의 119 신고하기" not in txt, txt[:300])
    a.do("document.querySelector('[data-action=\"em.false\"]').click();await w(600);"
         "[...document.querySelectorAll('button')].find(x=>x.innerText.trim()==='네, 넘어지지 않았어요').click();await w(1500)")
    # 본인이 스스로 끝낸 알림은 본인에게 끝 화면을 띄우지 않음 ('괜찮아요'와 같음): 낙상 화면이 닫히면 됨
    end5 = time.time() + 10
    while "괜찮으세요?" in overlay(a) and time.time() < end5:
        time.sleep(0.5)
    check("넘어진 분의 낙상 화면이 닫힘", "괜찮으세요?" not in overlay(a), overlay(a)[:200])
    inc5 = a.api("GET", "/api/v2/state")["data"]["state"]["incidents"][0]
    check("서버에 잘못 감지로 기록, 낙상 뒤 확인 없음", inc5["falseAlarm"] and inc5["status"] == "closed" and not (inc5.get("tracking") or {}).get("checks"), inc5.get("tracking"))
    kinds5 = [n["kind"] for n in b.api("GET", "/api/v2/state")["data"]["state"]["notifs"] if n.get("incidentId") == inc5["id"]]
    check("가족에게 '잘못 감지' 알림", kinds5 == ["false_alarm"], kinds5)


def main():
    with CopyServer(SERVER_PORT, {"FD_DEV_TOOLS": "1"}) as server, \
            tempfile.TemporaryDirectory(prefix="fall_chrome_a_") as pa, tempfile.TemporaryDirectory(prefix="fall_chrome_b_") as pb:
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
