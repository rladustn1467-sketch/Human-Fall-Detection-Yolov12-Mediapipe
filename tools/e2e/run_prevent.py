"""The prevention tab (8단계, prevent.js + prevention.py) with two headless Chromes on a copy of the server.

Checks: the self-check (CDC STEADI Stay Independent, translated by the app, source shown) scores items 1-2 as two
points and says 4 or more → talk to a doctor, with a tip per 'yes'; the chair stand times 30 s and compares with the
age/sex norm; the balance test goes stage by stage; a risk sign puts "운동을 시작하기 전에 의사와 상담하세요" first and
suggests the basic program; exercise links go to the KDCA pages; '오늘 운동했어요' counts toward 3 a week; the family
sees the exercise days (not the self-check) and can cheer once; the home checklist (KDCA, source shown) lists what to fix.

Run from the project folder with the server venv:  python tools/e2e/run_prevent.py
"""
import random
import subprocess
import sys
import tempfile
import time

from common import CopyServer
from run_location import Page, chrome, wait_chrome

sys.stdout.reconfigure(encoding="utf-8")
SERVER_PORT, PORT_A, PORT_B = 8068, 9303, 9304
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


def answer_all(p, n, yes):
    js = "".join(f"document.querySelector('#sheet-root [data-group=\"q{i}\"] [data-v=\"{'yes' if i in yes else 'no'}\"]').click();" for i in range(n))
    p.do(js + "await w(300);document.querySelector('#sheet-root [data-action=\"pv.save-q\"]').click();await w(1500)")


def scenario(a, b):
    a.signup("예방에이", phone())
    code = a.api("GET", "/api/v2/state")["data"]["state"]["groups"][0]["invite"]["code"]
    a.api("POST", "/api/v2/me/setup", {"info": {"birth": "1950-01-01"}, "home": {"mode": "new", "address": ""}})
    b.signup("예방가족비", phone(), code)
    a.do("location.reload()", 2500)
    a.do("location.hash='#/prevent';await w(1500)")
    t = text(a)
    check("예방 탭: 점검·몸 기능·운동·집 안 점검", all(k in t for k in ("나의 점검 (12문항)", "몸 기능 확인", "운동", "집 안 점검 (21문항)")), t[:200])
    check("출처 표시 (CDC 번역, 질병관리청 공공누리)", "공식 한국어판이 아니에요" in t and "공공누리 제4유형" in t and "공공누리 제1유형" in t)
    links = a.ev("[...document.querySelectorAll('#prevent-module a[href*=\"kdca.go.kr\"]')].map(x=>x.href)") or []
    check("운동은 질병관리청 누리집으로 연결", len(links) == 2, links)
    # 2026-11-23 사용자 요청: 운동 영상은 썸네일 카드로, 운동이 맨 위 · 점검은 뒤로
    vids = a.ev("[...document.querySelectorAll('#pv-exercise a.pv-video')].map(x=>x.href+'|'+x.querySelector('img').getAttribute('src'))") or []
    # 2026-12-03 사용자 요청: 공식 기관 영상 10개 추가. 예방 탭에는 대표 2개 + '더보기' → 운동 영상 페이지 (종류 칩 + 전체)
    check("예방 탭에는 대표 영상 2개 (유튜브 그림, 누르면 영상)", len(vids) == 2 and all("youtube.com/watch?v=" in v and "i.ytimg.com/vi/" in v for v in vids), vids)
    a.do("document.querySelector('[data-action=\"pv.videos\"]').click();await w(800)")
    n_all = a.ev("location.hash+'|'+document.querySelectorAll('#pv-videos-page a.pv-video').length")
    a.do("document.querySelector('[data-action=\"pv.vcat\"][data-v=\"balance\"]').click();await w(500)")
    bal = a.ev("[...document.querySelectorAll('#pv-videos-page a.pv-video')].map(x=>x.innerText)") or []
    check("더보기 → 운동 영상 페이지 12개, '균형'을 고르면 균형 영상만", n_all == "#/prevent/videos|12" and len(bal) >= 1 and all("균형" in b for b in bal), (n_all, bal))
    a.do("location.hash='#/prevent';await w(1000)")
    order = a.ev("[...document.querySelectorAll('#prevent-module .pv-card')].map(x=>x.id)") or []
    check("순서: 운동 → 몸 기능 확인 → 나의 점검 → 집 안 점검", [x for x in order if x != "pv-family"] == ["pv-exercise", "pv-measure", "pv-si", "pv-home"], order)

    # 나의 점검: 1·2번 '예' → 4점
    a.do("document.querySelector('[data-action=\"pv.si\"]').click();await w(800)")
    check("점검 질문 12개", sheet(a).count("아니요") == 12, sheet(a)[:120])
    answer_all(a, 12, {0, 1})
    t = text(a)
    check("1·2번은 2점씩 → 4점, 의사와 이야기", "4점" in t and "4점 이상이에요" in t, t[t.find("나의 점검"):t.find("나의 점검") + 200])
    check("'예'라고 한 항목마다 안내", "다음 진료 때 꼭 말해 주세요" in t and "보조기가 몸에 맞는지" in t)
    # 2026-12-03 사용자 요청: 운동 기록과 운동 영상 사이에 접힌 채로, 펼치면 이유가 줄마다
    order2 = a.ev("[...document.querySelectorAll('#prevent-module .pv-track, #prevent-module .pv-warn, #prevent-module .pv-card')].map(x=>x.id).slice(0,3).join(',')")
    check("위험 신호 → 의사와 상담 (운동 기록과 운동 영상 사이, 접힘)", "운동을 시작하기 전에 의사와 상담하세요" in t and order2 == "pv-track,pv-warn,pv-exercise"
          and "4점 이상이면 넘어질 위험이 있어요" not in t, order2)
    a.do("document.querySelector('[data-action=\"pv.warn\"]').click();await w(500)")
    check("펼치면 이유가 보임", "나의 점검 4점" in text(a) and "4점 이상이면 넘어질 위험이 있어요" in text(a))
    a.do("document.querySelector('[data-action=\"pv.warn\"]').click();await w(300)")

    # 30초 의자에서 일어서기
    # 2026-11-23 의도한 변경: 시작 뒤 3·2·1 준비를 먼저 보여 줌 (자세 잡는 시간이 기록에 안 들어가게)
    a.do("document.querySelector('[data-action=\"pv.chair\"]').click();await w(800);document.querySelector('#sheet-root [data-action=\"pv.timer\"]').click();await w(300)")
    rd = a.ev("(()=>{const o=document.getElementById('pv-timer');return o.className+'|'+o.textContent})()")
    check("시작하면 먼저 3·2·1 준비", "is-ready" in rd and rd.split("|")[1] in ("3", "2"), rd)   # 명령이 오가는 시간 때문에 3 또는 2
    a.do("await w(5000)")
    left = a.ev("document.getElementById('pv-timer').textContent")
    check("30초 타이머가 줄어듦", left in ("28", "27", "26"), left)   # 준비 3초가 앞에 붙어 대기가 길어짐 (2026-11-23 의도한 변경)
    a.do("document.querySelector('#sheet-root [data-group=\"sex\"] [data-v=\"f\"]').click();document.getElementById('pv-count').value='7';"
         "document.querySelector('#sheet-root [data-action=\"pv.chair-save\"]').click();await w(1500)")
    check("의자 일어서기 7번: 나이 평균보다 적어요", "7번" in text(a) and "나이 평균보다 적어요" in text(a))

    # 균형 검사: 1·2단계 버팀, 3단계 못 버팀
    a.do("document.querySelector('[data-action=\"pv.balance\"]').click();await w(800)")
    check("균형 1단계 안내", "두 발을 나란히 붙이고 서기" in sheet(a))
    a.do("document.querySelector('#sheet-root [data-action=\"pv.bal-ok\"]').click();await w(400);document.querySelector('#sheet-root [data-action=\"pv.bal-ok\"]').click();await w(400)")
    check("균형 3단계 (일렬)", "일렬로 놓고 서기" in sheet(a))
    # 2026-11-23 사용자 요청으로 바뀐 흐름 (의도한 변경): '못 버텼어요'는 바로 저장하고 닫지 않고,
    # 버틴 시간을 적은 뒤 단계별 결과(성공/실패/안 함)를 보여 줘요. 저장은 결과 화면에서 해요.
    a.do("document.querySelector('#sheet-root [data-action=\"pv.bal-start\"]').click();await w(4600);"
         "document.querySelector('#sheet-root [data-action=\"pv.bal-fail\"]').click();await w(500)")
    r = a.ev("(document.getElementById('pv-bal-result')||{}).innerText||''")
    check("못 버텨도 창이 닫히지 않고 단계별 결과를 보여 줌", "1단계" in r and "성공 · 10초" in r and "실패 · 1." in r and "하지 않음" in r, r)
    check("결과 화면에서 3단계 실패, 4단계는 안전을 위해 안 함", r.count("성공") == 2 and r.count("하지 않음") == 1, r)
    a.do("document.querySelector('#sheet-root [data-action=\"pv.bal-save\"]').click();await w(1500)")
    t = text(a)
    check("균형: 2단계까지, 일렬 서기 어려움", "2단계까지 10초" in t and "일렬로 서기가 어려워요" in t)
    check("카드에 단계별 결과 한 줄", "1단계 성공 · 2단계 성공 · 3단계 실패(1." in t and "4단계 안 함" in t, t[t.find("균형 검사"):t.find("균형 검사") + 160])
    saved = [e for e in a.api("GET", "/api/v2/state")["data"]["state"]["prevention"]["entries"] if e["kind"] == "balance"][0]["data"]
    check("서버에 단계별 시간이 저장됨", saved["stage"] == 2 and saved["times"][:2] == [10, 10] and 1 <= saved["times"][2] < 3, saved)

    # 한 발 서기 (질병관리청): 오른발·왼발 2번씩, 평균과 위험 정도
    a.do("document.querySelector('[data-action=\"pv.oneleg\"]').click();await w(800)")
    check("한 발 서기 1번째는 오른발", "오른발로 서기 1번째" in sheet(a))
    a.do("document.querySelector('#sheet-root [data-action=\"pv.ol-start\"]').click();await w(4300);"
         "document.querySelector('#sheet-root [data-action=\"pv.ol-stop\"]').click();await w(200)")
    v = a.ev("document.getElementById('pv-ol-sec').value")
    check("멈춤을 누르면 잰 시간이 칸에 들어감", v not in ("", None) and 1 <= float(v) < 3, v)
    nxt = "document.querySelector('#sheet-root [data-action=\"pv.ol-next\"]').click();await w(400)"
    a.do(nxt)   # 1번째(오른발): 타이머로 잰 값
    check("2번째는 왼발", "왼발로 서기 1번째" in sheet(a))
    a.do("document.getElementById('pv-ol-sec').value='7';" + nxt)   # 직접 적은 값
    check("3번째는 오른발 2번째", "오른발로 서기 2번째" in sheet(a))
    a.do("document.getElementById('pv-ol-sec').value='6';" + nxt)
    check("4번째는 왼발 2번째", "왼발로 서기 2번째" in sheet(a))
    a.do("document.getElementById('pv-ol-sec').value='99';document.querySelector('#sheet-root [data-action=\"pv.ol-next\"]').click();await w(300)")
    check("60초가 넘는 값은 받지 않음", "0~60 사이" in sheet(a))
    a.do("document.getElementById('pv-ol-sec').value='5';document.querySelector('#sheet-root [data-action=\"pv.ol-next\"]').click();await w(400)")
    r = a.ev("(document.getElementById('pv-ol-result')||{}).innerText||''")
    check("결과: 양발 각각 2번", "오른발" in r and "왼발" in r and "7초" in r and "6초" in r and "5초" in r, r)
    check("평균 10초 미만 → 위험 높음", "위험 높음" in sheet(a))
    a.do("document.querySelector('#sheet-root [data-action=\"pv.ol-save\"]').click();await w(1500)")
    t = text(a)
    check("카드에 한 발 서기 평균과 양발 기록", "한 발 서기" in t and "위험 높음" in t and "왼발 7초·5초" in t, t[t.find("한 발 서기"):t.find("한 발 서기") + 120])
    check("결과로 기초군 운동을 권함", "기초군 운동</b>이 적합해요" in (a.ev("document.getElementById('pv-exercise').innerHTML") or ""))
    first = a.ev("document.querySelector('#pv-exercise a.pv-video').innerText") or ""
    check("추천 영상(기초군)이 맨 앞에 '추천' 표시", "기초군" in first and "추천" in first, first)

    # 오늘 운동했어요
    a.do("document.querySelector('[data-action=\"pv.done\"][data-v=\"basic\"]').click();await w(1500)")
    check("이번 주 1 / 3일", "이번 주 1 / 3일" in text(a).replace("\n", " "), text(a)[text(a).find("이번 주"):text(a).find("이번 주") + 40])

    # 가족: 운동한 날은 보이고 점검 결과는 안 보임, 응원
    b.do("location.reload()", 2500)
    b.do("location.hash='#/prevent';await w(1500)")
    t = text(b)
    check("가족은 운동한 날을 봄", "예방에이 · 이번 주 1일" in t, t[t.find("가족 운동"):t.find("가족 운동") + 80])
    check("가족은 점검 결과를 못 봄", b.api("GET", "/api/v2/state")["data"]["state"]["prevention"]["entries"] == [] and "4점" not in t)
    b.do("document.querySelector('[data-action=\"pv.cheer\"]').click();await w(1500)")
    check("응원하기 → 응원했어요", "응원했어요" in text(b))
    a.do("location.reload()", 2500)
    a.do("location.hash='#/prevent';await w(1500)")
    check("본인에게 응원이 보임", "예방가족비님이 이번 주 운동을 응원했어요" in text(a))

    # 집 안 점검: 마지막 2개 '아니요'
    a.do("document.querySelector('[data-action=\"pv.home\"]').click();await w(800)")
    answer_all(a, 21, set(range(19)))
    t = text(a)
    check("집 안 점검: 손볼 것 2가지와 목록", "2가지를 손보면 좋아요" in t and "안경이 잘 맞고 깨끗해요 (손보면 좋아요)" in t, t[t.find("집 안 점검"):t.find("집 안 점검") + 200])


def main():
    with CopyServer(SERVER_PORT, {"FD_DEV_TOOLS": "1"}) as server, \
            tempfile.TemporaryDirectory(prefix="fall_pv_a_") as pa, tempfile.TemporaryDirectory(prefix="fall_pv_b_") as pb:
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
