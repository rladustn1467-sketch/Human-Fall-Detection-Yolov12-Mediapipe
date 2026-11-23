"""Medications (meds.js, medications.py) with two headless Chromes on a copy of the server: search and labels,
aspirin use, the two consents, what the family sees (member page, fall screen, 119 confirmation), withdrawal,
and declining consent during setup. Made-up medications of made-up test accounts only.

Run from the project folder with the server venv:  python tools/e2e/run_meds.py
"""
import random
import subprocess
import sys
import tempfile
import time

from common import CopyServer
from run_location import Page, chrome, wait_chrome

sys.stdout.reconfigure(encoding="utf-8")
SERVER_PORT, PORT_A, PORT_B = 8052, 9282, 9283
results = []
RIVA = "리바록사반 (Rivaroxaban) — 항응고제 · 피를 묽게 하는 약"


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}{' — ' + str(detail)[:160] if detail != '' else ''}", flush=True)


def phone():
    return f"010-{random.randint(2000, 9999)}-{random.randint(1000, 9999)}"


def me_of(p):
    st = p.api("GET", "/api/v2/state")["data"]
    return next(x for x in st["state"]["people"] if x["id"] == st["me_id"]), st


def type_med(p, text, wait=1200):
    p.do(f"const i=document.querySelector('#pt-medications input, #tags-medications input');i.value={text!r};"
         f"i.dispatchEvent(new Event('input',{{bubbles:true}}));await w({wait})")


def scenario(a, b):
    a.signup("약에이", phone())
    code = a.api("GET", "/api/v2/state")["data"]["state"]["groups"][0]["invite"]["code"]
    a.api("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})
    home = a.api("GET", "/api/v2/state")["data"]["state"]["homes"][0]["id"]
    b.signup("약비", phone(), code)
    a.do("location.reload()", 2500)

    # 1. 검색해서 고르기: 이름 먼저, 분류 다음
    a.do("location.hash='#/settings/profile';await w(1200)")
    type_med(a, "자렐")
    res = a.ev("[...document.querySelectorAll('.med-result')].map(e=>e.innerText).join('|')") or ""
    check("약 이름 검색 결과: 성분 이름 먼저, 분류 다음", RIVA in res, res)
    a.do("document.querySelector('.med-result').click();await w(400)")
    chips = a.ev("[...document.querySelectorAll('.med-chip')].map(e=>e.innerText).join('|')") or ""
    check("고른 약이 칩으로", RIVA in chips, chips)
    check("'혈전용해제' 추천 칩이 없음", "혈전용해제" not in (a.text()))
    check("입력칸: 자동 수정·추천 단어 끔", a.ev("(()=>{const i=document.querySelector('#pt-medications input');"
          "return i.getAttribute('autocorrect')==='off'&&i.spellcheck===false&&i.getAttribute('autocomplete')==='off'})()") is True)

    # 1-1. 한글 조합 중 Enter는 무시, 검색 결과가 있으면 Enter = 맨 위 결과, 표에 없는 글은 '(직접 입력)'
    chip_n = lambda: a.ev("document.querySelectorAll('.med-chip').length")
    before = chip_n()
    type_med(a, "자체로")   # 키보드 자동 수정으로 바뀐 글 (표에 없음)
    a.do("document.querySelector('#pt-medications input').dispatchEvent(new KeyboardEvent('keydown',"
         "{key:'Enter',keyCode:229,isComposing:true,bubbles:true}));await w(300)")
    check("한글 조합 중 Enter는 추가하지 않음", chip_n() == before, chip_n())
    a.do("document.querySelector('#pt-medications input').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));await w(300)")
    chips = a.ev("[...document.querySelectorAll('.med-chip')].map(e=>e.innerText).join('|')") or ""
    check("표에 없는 글은 '(직접 입력)'으로 보임", "자체로 (직접 입력)" in chips, chips)
    a.do("[...document.querySelectorAll('.med-chip')].find(e=>e.innerText.includes('자체로')).click();await w(300)")
    type_med(a, "엘리")
    a.do("document.querySelector('#pt-medications input').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));await w(400)")
    chips = a.ev("[...document.querySelectorAll('.med-chip')].map(e=>e.innerText).join('|')") or ""
    check("검색 결과가 있으면 Enter는 맨 위 결과를 고름", "아픽사반 (Apixaban) — 항응고제 · 피를 묽게 하는 약" in chips, chips)
    a.do("[...document.querySelectorAll('.med-chip')].find(e=>e.innerText.includes('아픽사반')).click();await w(300)")

    # 1-2. 약 종류로 고르기: 이름 모름 / 대표 약 / 직접 입력
    chips_text = lambda: a.ev("[...document.querySelectorAll('.med-chip')].map(e=>e.innerText).join('|')") or ""
    a.do("document.querySelector('[data-c=\"diabetes\"]').click();await w(900)")
    sheet = a.ev("(document.querySelector('.sheet')||{}).innerText||''") or ""
    check("종류를 누르면 '이름을 몰라요'와 직접 입력", "이름을 몰라요" in sheet and "직접 입력" in sheet, sheet[:80])
    check("당뇨약: 국내에서 많이 쓰는 대표 약 예시", "대표적인 약" in sheet and "제미메트" in sheet and "자디앙" in sheet, sheet[:160])
    a.do("c('med.unknown');await w(400)")
    a.do("document.querySelector('[data-c=\"osteo\"]').click();await w(900)")
    sheet = a.ev("(document.querySelector('.sheet')||{}).innerText||''") or ""
    check("확인된 목록이 없는 종류(골다공증약)는 대표 약 예시 없음", "대표적인 약" not in sheet)
    a.do("c('sheet.close');await w(400)")
    a.do("document.querySelector('[data-c=\"bp\"]').click();await w(900);"
         "[...document.querySelectorAll('[data-action=\"med.ex\"]')].find(e=>e.innerText==='트윈스타').click();await w(400)")
    check("혈압약 예시: '텔미사르탄 + 암로디핀 … 혈압약 · 복합제'",
          "텔미사르탄 + 암로디핀 (Telmisartan + Amlodipine) — 혈압약 · 복합제" in chips_text(), chips_text())
    a.do("[...document.querySelectorAll('.med-chip')].find(e=>e.innerText.includes('텔미사르탄')).click();await w(300)")
    check("피를 묽게 하는 약 칩에 약 이름 예시", "아스피린·와파린 등" in (a.ev("document.querySelector('[data-c=\"thinner\"]').innerText") or ""))
    check("이름 모름 → '당뇨약 (이름 모름)'", "당뇨약 (이름 모름)" in chips_text(), chips_text())
    a.do("document.querySelector('[data-c=\"diabetes\"]').click();await w(900);"
         "document.getElementById('med-cat-input').value='메트포르민';c('med.cat-add');await w(400)")
    check("종류 + 직접 입력 → '메트포르민 (당뇨약 · 직접 입력)'", "메트포르민 (당뇨약 · 직접 입력)" in chips_text(), chips_text())
    a.do("document.querySelector('[data-c=\"thinner\"]').click();await w(1200)")
    sheet = a.ev("(document.querySelector('.sheet')||{}).innerText||''") or ""
    check("피를 묽게 하는 약: 대표 약 예시", "대표적인 약" in sheet and "자렐토" in sheet and "와파린" in sheet, sheet[:120])
    a.do("[...document.querySelectorAll('[data-action=\"med.ex\"]')].find(e=>e.innerText==='와파린').click();await w(400)")
    check("예시를 누르면 정확한 이름과 분류", "와파린 (Warfarin) — 항응고제 · 피를 묽게 하는 약" in chips_text(), chips_text())
    a.do("document.querySelector('[data-c=\"thinner\"]').click();await w(1200);c('med.unknown');await w(400)")
    check("'피를 묽게 하는 약 (이름 모름)'", "피를 묽게 하는 약 (이름 모름)" in chips_text(), chips_text())
    for part in ("당뇨약 (이름", "메트포르민", "와파린"):   # 아래 시험을 위해 지움 (이름 모르는 피 묽게 하는 약은 남김)
        a.do(f"[...document.querySelectorAll('.med-chip')].find(e=>e.innerText.includes('{part}')).click();await w(300)")

    # 2. 아스피린은 용도를 물음
    type_med(a, "아스피린")
    a.do("[...document.querySelectorAll('.med-result')].find(e=>e.innerText.startsWith('아스피린\\n')||e.querySelector('.row__title').innerText==='아스피린').click();await w(700)")
    check("아스피린을 고르면 용도를 물음", "어떤 용도로" in a.text())
    a.do("document.querySelector('[data-action=\"med.dose\"][data-v=\"pain\"]').click();await w(500)")
    chips = a.ev("[...document.querySelectorAll('.med-chip')].map(e=>e.innerText).join('|')") or ""
    check("진통·해열용 아스피린 표시", "아스피린 (Aspirin) — 진통·해열 용량" in chips, chips)

    # 3. 저장하려면 동의
    a.do("c('prof.save');await w(900)")
    sheet = a.ev("(document.querySelector('.sheet')||{}).innerText||''") or ""
    check("저장할 때 약 정보 저장 동의를 따로 물음", "약 정보 저장 동의" in sheet and "민감정보" in sheet and "본인만" in sheet, sheet[:80])
    check("미리 체크된 동의 칸 없음", a.ev("!document.querySelector('.sheet input[type=checkbox]:checked')") is True)
    a.do("c('med.consent-yes');await w(1500)")
    me, _ = me_of(a)
    labels = [m["label"] for m in me["medications"] or []]
    check("동의 뒤 저장됨", RIVA in labels and "아스피린 (Aspirin) — 진통·해열 용량" in labels, labels)
    check("저장 동의 기록", me["medConsent"]["store"]["granted"] is True)

    # 4. 가족은 약 목록을 받지 않음
    a_id = me["id"]
    b.do(f"location.hash='#/family/member/{a_id}';await w(1200)")
    check("가족 구성원 화면: 본인만 볼 수 있음", "본인만 볼 수 있어요" in b.text() and "리바록사반" not in b.text())
    st_b = b.api("GET", "/api/v2/state")["data"]
    check("가족의 서버 응답에 약 이름이 없음", "리바록사반" not in str(st_b) and "Rivaroxaban" not in str(st_b))

    # 5. 공유 동의 전 사고: 가족 화면에 약 줄 없음
    r = a.api("POST", "/api/v2/dev/falls", {"location": "거실", "homeId": home})
    check("시험용 낙상 만들기", r and r["status"] == 200, r)
    inc = a.api("GET", "/api/v2/state")["data"]["state"]["incidents"][0]
    a.api("POST", f"/api/v2/incidents/{inc['id']}/help")
    b.do("location.hash='#/';await w(2500)")
    check("공유 동의 전 사고: 가족 화면에 약 줄 없음", "출혈 관련 약" not in b.text())
    b.api("POST", f"/api/v2/incidents/{inc['id']}/take-over")
    b.api("POST", f"/api/v2/incidents/{inc['id']}/close")

    # 6. 공유 동의
    a.do("location.hash='#/settings';await w(600);location.hash='#/settings/profile';await w(1200)")
    a.do("c('med.share');await w(900)")
    sheet = a.ev("(document.querySelector('.sheet')||{}).innerText||''") or ""
    check("공유 동의도 따로 물음 (누구에게, 한 가지만)", "가족 그룹의 구성원" in sheet and "한 가지" in sheet, sheet[:80])
    a.do("c('med.consent-yes');await w(1500)")
    me, _ = me_of(a)
    check("공유 동의 기록", me["medConsent"]["share"]["granted"] is True)

    # 7. 동의 뒤 사고: 가족 화면·119 확인 화면에 한 줄만
    a.api("POST", "/api/v2/dev/falls", {"location": "거실", "homeId": home})
    inc2 = a.api("GET", "/api/v2/state")["data"]["state"]["incidents"][0]
    a.api("POST", f"/api/v2/incidents/{inc2['id']}/help")
    b.do("location.reload()", 3000)
    txt = b.text()
    check("가족 사고 화면: 출혈 관련 약 복용 중 (본인 동의)", "약에이: 출혈 관련 약 복용 중" in txt, txt[-200:])
    check("가족 사고 화면에 약 이름은 없음", "리바록사반" not in txt and "아스피린" not in txt)
    b.do("c('em.report-family');await w(1200)")
    if b.ev("!!document.querySelector('[data-action=\"em.pick\"]')"):
        b.do("document.querySelector('[data-action=\"em.pick\"]').click();await w(400);"
             "const n=document.querySelector('[data-action=\"em.pick-next\"]');if(n)n.click();await w(1200)")
    txt = b.text()
    check("119 신고 확인 화면: 같은 규칙으로 한 줄", "출혈 관련 약 복용 중" in txt and "리바록사반" not in txt, txt[-200:])

    # 8. 공유 철회 → 지난 사고에서도 숨김
    a.api("POST", "/api/v2/me/consents", {"kind": "share", "granted": False})
    st_b = b.api("GET", "/api/v2/state")["data"]["state"]
    shown = [i["medShare"] for i in st_b["incidents"]]
    check("공유 철회 뒤 지난 사고에서도 가족에게 보이지 않음", all(not s for s in shown), shown)
    b.api("POST", f"/api/v2/incidents/{inc2['id']}/take-over")
    b.api("POST", f"/api/v2/incidents/{inc2['id']}/close")

    # 9. 저장 동의 철회 → 약 삭제
    a.api("POST", "/api/v2/me/consents", {"kind": "store", "granted": False})
    me, _ = me_of(a)
    check("저장 동의 철회 → 약 정보 삭제", me["medications"] is None and not me["medConsent"]["share"]["granted"])

    # 10. 처음 설정에서 동의하지 않으면 약 없이 계속
    b.do("FD.Onboarding.startEnable();await w(1200)")
    type_med(b, "와파린")
    b.do("document.querySelector('.med-result').click();await w(400);c('info.next');await w(900)")
    sheet = b.ev("(document.querySelector('.sheet')||{}).innerText||''") or ""
    check("처음 설정: 약이 있으면 저장 동의를 물음", "약 정보 저장 동의" in sheet)
    b.do("c('med.consent-no');await w(1200)")
    check("동의하지 않으면 약 없이 다음 단계로", b.ev("location.hash") == "#/enable/address", b.ev("location.hash"))


def main():
    with CopyServer(SERVER_PORT, {"FD_DEV_TOOLS": "1"}) as server, \
            tempfile.TemporaryDirectory(prefix="fall_chrome_a_") as pa, tempfile.TemporaryDirectory(prefix="fall_chrome_b_") as pb:
        procs = [chrome(PORT_A, pa, server.base), chrome(PORT_B, pb, server.base)]
        try:
            wait_chrome(PORT_A)
            wait_chrome(PORT_B)
            time.sleep(2)
            scenario(Page(PORT_A), Page(PORT_B))
        finally:
            for p in procs:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
            time.sleep(1)
    failed = results.count(False)
    print(f"{results.count(True)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
