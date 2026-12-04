"""Family location sharing (location.js) with two headless Chromes on a copy of the server. Made-up coordinates only:
each page gets a fake navigator.geolocation (the real GPS path is checked on the emulator, run_location_emulator.py).

Run from the project folder with the server venv:  python tools/e2e/run_location.py
"""
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from common import CopyServer

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SERVER_PORT, PORT_A, PORT_B = 8042, 9272, 9273
PW = "Location2026pw"
A_POS, A_MOVED, B_POS = (37.0, 127.0), (37.01, 127.01), (35.5, 129.25)   # 시험용 가짜 좌표
LIB = ("window.w=t=>new Promise(r=>setTimeout(r,t));"
       "window.s=(id,v)=>{const e=document.getElementById(id);e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}))};"
       "window.c=a=>{const e=document.querySelector(`[data-action=\"${a}\"]`);if(!e)throw new Error('no '+a);e.click()};")
# 가짜 위치: mode = ok | denied | unavailable. __geoMove(lat,lng) 로 움직이면 지켜보는 쪽에 새 위치를 줌
FAKE_GEO = """(()=>{const G=window.__geo={lat:%f,lng:%f,mode:'ok',watch:{},n:0,watching:()=>Object.keys(G.watch).length};
const fire=(ok,err)=>{if(G.mode==='ok')ok({coords:{latitude:G.lat,longitude:G.lng,accuracy:12},timestamp:Date.now()});
 else err({code:G.mode==='denied'?1:2,message:G.mode})};
const geo={getCurrentPosition(ok,err){setTimeout(()=>fire(ok,err),30)},
 watchPosition(ok,err){const id=++G.n;G.watch[id]={ok,err};setTimeout(()=>G.watch[id]&&fire(ok,err),30);return id},
 clearWatch(id){delete G.watch[id]}};
Object.defineProperty(navigator,'geolocation',{value:geo,configurable:true});
window.__geoMove=(lat,lng)=>{G.lat=lat;G.lng=lng;Object.values(G.watch).forEach(x=>fire(x.ok,x.err))};return 1})()"""
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}{' — ' + str(detail)[:160] if detail != '' else ''}", flush=True)


class Page:
    def __init__(self, port):
        self.port = port

    def ev(self, js):
        r = subprocess.run(["node", str(HERE / "webview_eval.mjs"), str(self.port), js], capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def do(self, js, wait=900):
        return self.ev(f"(async()=>{{{LIB}{js};await w({wait});return location.hash}})()")

    def text(self):
        return self.ev("document.body.innerText") or ""

    def api(self, method, path, body=None):
        b = "" if body is None else f",headers:{{'Content-Type':'application/json'}},body:JSON.stringify({json.dumps(body)})"
        return self.ev(f"fetch('{path}',{{method:'{method}',credentials:'same-origin'{b}}}).then(async r=>({{status:r.status,data:await r.json().catch(()=>null)}}))")

    def fake_geo(self, pos):
        return self.ev(FAKE_GEO % pos)

    def reload(self, pos):
        self.ev("(location.reload(),1)")
        time.sleep(2.5)
        self.fake_geo(pos)

    def signup(self, name, phone, code=None):
        self.do(f"location.hash='#/ob/signup';await w(700);s('su-name','{name}');s('su-phone','{phone}');s('su-pw','{PW}');s('su-pw2','{PW}');"
                "document.getElementById('su-agree').click();c('signup.submit');await w(1200)")
        self.api("POST", "/api/v2/groups/join", {"code": code}) if code else self.api("POST", "/api/v2/groups")
        self.api("POST", "/api/v2/me/onboarded", {"onboarded": True})

    def start_sharing(self, agree=True):
        return self.do("location.hash='#/settings/location';await w(1200);"
                       + ("document.getElementById('loc-agree').click();" if agree else "") + "c('loc.start');await w(1500)")

    def family(self):
        r = self.api("GET", "/api/v2/family/locations")
        return {p["name"]: p for p in (r["data"] or {}).get("people", [])} if r and r["status"] == 200 else None


def chrome(port, profile, base):
    return subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={port}", "--remote-debugging-address=127.0.0.1",
                             f"--user-data-dir={profile}", "--no-first-run", base + "/app/next/"])


def wait_chrome(port):
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=1)
            return
        except Exception:
            time.sleep(0.5)


def scenario(a, b, base):
    time.sleep(2)
    a.fake_geo(A_POS)
    b.fake_geo(B_POS)
    a.signup("위치에이", "010-0000-4001")
    code = a.ev("fetch('/api/v2/state').then(r=>r.json()).then(j=>j.state.groups[0].invite.code)")
    b.signup("위치비", "010-0000-4002", code)
    a.reload(A_POS)
    b.reload(B_POS)

    # 진입점과 동의 화면
    a.do("location.hash='#/settings';await w(900)")
    check("설정에 '가족에게 내 위치 공유' 항목", "가족에게 내 위치 공유" in a.text())
    a.do("location.hash='#/family';await w(1500)")
    # 2026-11-12 UI: 가족 탭 맨 위 '가족 위치' 요약 카드 (구성원 목록보다 위, 초대하기 아래의 옛 항목은 없음)
    check("가족 탭 맨 위에 '가족 위치' 요약 카드", a.ev("(()=>{const c=document.getElementById('loc-family-card'),m=document.querySelector('[aria-label=\"구성원\"]');"
          "return !!(c&&m&&(c.compareDocumentPosition(m)&Node.DOCUMENT_POSITION_FOLLOWING))})()") is True)
    check("공유 전 요약: 공유하면 서로 볼 수 있다는 안내", "내 위치를 공유하면" in (a.ev("document.getElementById('loc-family-card').innerText") or ""))
    check("하단 탭은 그대로 4개 (홈·예방·가족·설정)", a.ev("document.querySelectorAll('#tabbar .tab').length") == 4)
    check("홈 화면에는 위치 기능을 넣지 않음", a.ev("(async()=>{location.hash='#/';await new Promise(r=>setTimeout(r,900));return !document.getElementById('loc-family-card')&&!document.body.innerText.includes('가족 위치')})()") is True)
    a.start_sharing(agree=False)
    check("동의하지 않으면 켜지지 않음", not a.api("GET", "/api/v2/me/location-share")["data"]["sharing"])
    t = a.text()
    check("동의 화면에 저장·삭제·선택권 안내", all(x in t for x in ("최근 위치 하나만", "바로 지워요", "켜거나 끌 수 없어요", "낙상 감지와 알림은 그대로")), t[:80])

    # 위치 권한 거부
    a.ev("window.__geo.mode='denied'")
    a.start_sharing()
    check("위치 권한을 거부하면 켜지 않음", not a.api("GET", "/api/v2/me/location-share")["data"]["sharing"])
    check("권한 거부 안내", "위치 권한" in a.text())
    a.ev("window.__geo.mode='ok'")

    # 켜기
    a.start_sharing()
    st = a.api("GET", "/api/v2/me/location-share")["data"]
    check("동의하고 켜면 공유 중 (이 기기)", st["sharing"] and st["thisDevice"], st)
    check("공유 중 표시가 화면에 보임", "가족에게 위치 공유 중" in a.text())
    check("켜자마자 위치를 보냄", (a.family() or {}).get("위치에이", {}).get("lat") == A_POS[0], a.family())

    # 공유하지 않는 가족은 볼 수 없음
    b.do("location.hash='#/family/map';await w(1500)")
    check("공유하지 않는 가족에게는 안내만", "위치를 공유하는 가족끼리만" in b.text() and b.ev("document.querySelectorAll('.loc-marker').length") == 0)
    check("공유하지 않으면 위치 API 도 비어 있음", b.family() == {})
    a_id0 = a.ev("fetch('/api/v2/state').then(r=>r.json()).then(j=>j.me_id)")
    b.do("location.hash='#/family';await w(1500)")
    b.do(f"location.hash='#/family/member/{a_id0}';await w(1200)")
    check("공유하지 않는 가족의 구성원 화면에는 '위치 보기' 없음", "위치 보기" not in b.text())

    # 둘 다 공유 → 지도에 둘
    b.start_sharing()
    b.do("location.hash='#/family/map';await w(4000)")
    check("지도에 공유하는 두 사람", b.ev("document.querySelectorAll('.loc-marker').length") == 2,
          b.ev("document.getElementById('loc-map-page').innerText"))
    t = b.text()
    check("이름과 마지막 업데이트 시각", "위치에이" in t and "위치비" in t and "방금 전" in t, t[:120])
    check("지도 타일(OpenStreetMap)과 출처 표시", b.ev("!!document.querySelector('.leaflet-tile-pane') && document.body.innerText.includes('OpenStreetMap')"))

    # 가족 탭 요약 → 지도 → 뒤로, 구성원 화면 '위치 보기', 목록을 눌러 이동, 내 설정 바로가기
    b.do("location.hash='#/family';await w(2500)")
    card = b.ev("document.getElementById('loc-family-card').innerText") or ""
    check("요약 카드에 공유 중인 가족 수와 최근 시각", "1명 공유 중" in card and "가장 최근" in card, card)
    check("요약 카드는 지도 대신 한 줄 (지도 타일을 받지 않음)", b.ev("!document.querySelector('.leaflet-container')") is True)
    b.do("c('loc.map');await w(3000)")
    check("요약 카드를 누르면 가족 위치 지도", b.ev("location.hash") == "#/family/map" and b.ev("document.querySelectorAll('.loc-marker').length") == 2)
    b.do("c('nav.back');await w(1200)")
    check("지도에서 뒤로 가면 가족 탭", b.ev("location.hash") == "#/family")
    a_id = a.ev("fetch('/api/v2/state').then(r=>r.json()).then(j=>j.me_id)")
    b.do(f"location.hash='#/family/member/{a_id}';await w(1200)")
    check("구성원 화면에 '위치 보기' (그 사람이 공유 중일 때)", "위치 보기" in b.text())
    b.do("c('loc.member');await w(3500)")
    check("'위치 보기'는 그 사람에게 맞춘 지도", b.ev("location.hash").startswith("#/family/map?focus=")
          and b.ev("!!document.querySelector('.leaflet-popup') && document.querySelector('.leaflet-popup').innerText.includes('위치에이')") is True,
          b.ev("location.hash"))
    b.do("document.querySelector('.leaflet-popup-close-button')&&document.querySelector('.leaflet-popup-close-button').click();await w(300);"
         "document.querySelector('[data-action=\"loc.focus\"]').click();await w(1200)")
    check("지도 목록에서 사람을 누르면 지도가 그 사람에게 이동", b.ev("!!document.querySelector('.leaflet-popup')") is True)
    b.do("c('loc.settings');await w(1200)")
    check("지도 화면 오른쪽 위에서 내 공유 설정으로", b.ev("location.hash") == "#/settings/location")

    # 움직이면 바로 새 위치
    check("공유를 켠 쪽은 계속 위치를 지켜보는 중", a.ev("FD.Location.watching()") is True,
          a.ev("JSON.stringify({w:FD.Location.watching(),h:location.hash,v:document.visibilityState,st:FD.Location.status()})"))
    a.ev(f"window.__geoMove({A_MOVED[0]},{A_MOVED[1]})")
    # 서버는 5초에 한 번만 저장하므로, 바로 전에 30초 주기 위치를 보냈으면 6초 뒤 다시 보냄 (2026-11-12 수정)
    ok = any((b.family() or {}).get("위치에이", {}).get("lat") == A_MOVED[0] or time.sleep(1) for _ in range(10))
    check("30m 넘게 움직이면 바로(10초 안) 새 위치", ok, b.family())

    # GPS 꺼짐 (위치를 찾지 못함)
    a.ev("window.__geo.mode='unavailable';window.__geoMove(0,0)")
    a.do("location.hash='#/settings/location';await w(900)")
    check("위치를 못 찾으면 GPS 안내, 공유는 유지", "GPS" in a.text() and a.api("GET", "/api/v2/me/location-share")["data"]["sharing"])
    a.ev("window.__geo.mode='ok'")

    # 머무는 동안 10분마다 보내므로 '업데이트 멈춤'은 25분 넘었을 때만 (2026-11-12 간격 변경)
    b.ev("window.__age=12;FD.API.familyLocations=(f=>async()=>{const d=await f();d.people.forEach(p=>{if(p.name==='위치에이')p.updatedAt=Date.now()-window.__age*60000});return d})(FD.API.familyLocations)")
    b.do("location.hash='#/family';await w(500);location.hash='#/family/map';await w(3000)")
    check("12분 전 위치는 아직 정상 표시 (머무는 중 10분 간격)", "25분 넘게 새 위치가 없어요" not in b.text() and b.ev("document.querySelectorAll('.loc-marker--stale').length") == 0)  # 2026-12-04 의도한 변경: 멈춤 문구가 '25분 넘게 새 위치가 없어요'로 바뀜 (UX 점검 3-3)
    check("지도에 '막 출발하면 최대 10분쯤 전 위치' 안내", "최대 10분쯤 전 위치" in b.text())
    b.ev("window.__age=26")
    b.do("location.hash='#/family';await w(500);location.hash='#/family/map';await w(3000)")
    check("25분 넘은 위치는 '업데이트 멈춤'과 회색 표시", "25분 넘게 새 위치가 없어요" in b.text() and b.ev("document.querySelectorAll('.loc-marker--stale').length") == 1)  # 2026-12-04 의도한 변경: 지도 문구 '업데이트 멈춤 (…)' → '25분 넘게 새 위치가 없어요' (UX 점검 3-3)
    b.reload(B_POS)

    # 다른 사람 공유를 끌 수 없음: B 가 A 의 id 를 보내도 A 는 그대로
    a_id = a.ev("fetch('/api/v2/state').then(r=>r.json()).then(j=>j.me_id)")
    b.ev(f"fetch('/api/v2/me/location-share',{{method:'DELETE',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{userId:'{a_id}'}})}}).then(()=>1)")
    check("다른 가족이 내 공유를 끌 수 없음 (자기 것만 꺼짐)", a.api("GET", "/api/v2/me/location-share")["data"]["sharing"]
          and not b.api("GET", "/api/v2/me/location-share")["data"]["sharing"])
    b.start_sharing()

    # 끄면 지도에서 바로 사라짐
    a.do("location.hash='#/settings/location';await w(900);c('loc.stop');await w(500);c('confirm.yes');await w(1200)")
    check("끄면 서버 위치에서 바로 사라짐", "위치에이" not in (b.family() or {}), b.family())
    b.do("location.hash='#/family';await w(500);location.hash='#/family/map';await w(3000)")
    check("끄면 지도에서 바로 사라짐", b.ev("document.querySelectorAll('.loc-marker').length") == 1 and "위치에이" not in b.ev("document.getElementById('loc-list').innerText"))
    check("끄면 공유 중 표시도 사라짐", "가족에게 위치 공유 중" not in a.text())

    # 로그아웃하면 지워짐
    a.start_sharing()
    check("다시 켬", "위치에이" in (b.family() or {}))
    a.api("POST", "/api/v2/auth/logout")
    check("로그아웃하면 위치가 지워짐", "위치에이" not in (b.family() or {}), b.family())

    # 그룹 나가기
    b.api("POST", "/api/v2/groups/leave")
    check("그룹을 나가면 공유가 꺼짐", b.api("GET", "/api/v2/me/location-share")["data"]["sharing"] is False)
    b.reload(B_POS)
    check("그룹을 나간 뒤 이 기기에서 위치를 보내지 않음", b.ev("window.__geo.watching()") == 0)


def main():
    with CopyServer(SERVER_PORT, {"FD_LOCATION_SHARING": "1"}) as server, \
            tempfile.TemporaryDirectory(prefix="fall_chrome_a_") as pa, tempfile.TemporaryDirectory(prefix="fall_chrome_b_") as pb:
        procs = [chrome(PORT_A, pa, server.base), chrome(PORT_B, pb, server.base)]
        try:
            wait_chrome(PORT_A)
            wait_chrome(PORT_B)
            scenario(Page(PORT_A), Page(PORT_B), server.base)
            log = (server.dir / "server.log").read_text(encoding="utf-8", errors="replace")
            check("서버 기록에 좌표가 남지 않음", all(f"{x}" not in log for x in ("37.01", "129.25", "127.01")))
        finally:
            for p in procs:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
            time.sleep(1)
    failed = results.count(False)
    print(f"{results.count(True)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
