"""Family location sharing (location.py) over HTTP on COPIES of the server, with made-up coordinates only.

Run from the project folder with the server venv:
  server\\venv\\Scripts\\python.exe -m unittest discover -s server/tests -t server
"""
import itertools
import sqlite3
import unittest
import uuid
from contextlib import closing

from tests.test_api_v2 import ServerCopy
from tests.test_auth_api import PW, Browser

# 시험용 가짜 좌표 (실제 사람의 위치가 아님)
A_POS = {"lat": 37.0, "lng": 127.0, "accuracy": 20, "ageMs": 0}
B_POS = {"lat": 35.5, "lng": 129.25, "accuracy": 8, "ageMs": 1500}
# 가입 횟수 제한(같은 주소에서 1시간 20번)에 걸리지 않게 가입마다 다른 시험용 주소 (앞단 프록시가 알려 준 것처럼)
_IPS = (f"198.51.100.{n}" for n in itertools.count(1))


class LocationOffTest(unittest.TestCase):
    """Without FD_LOCATION_SHARING the feature does not exist (production stays as it was)."""

    def test_off_by_default(self):
        server = ServerCopy()
        try:
            b = Browser(server)
            b.call("POST", "/api/v2/auth/signup", {"name": "꺼짐", "phone": "010-1000-2000", "password": PW})
            self.assertFalse(b.state()["state"]["features"]["locationSharing"])
            for method, path in (("GET", "/api/v2/me/location-share"), ("POST", "/api/v2/me/location-share"),
                                 ("DELETE", "/api/v2/me/location-share"), ("POST", "/api/v2/me/location"),
                                 ("GET", "/api/v2/family/locations")):
                self.assertEqual(b.call(method, path, {"agree": True})[0], 404, path)
        finally:
            server.close()


class LocationApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ServerCopy({"FD_LOCATION_SHARING": "1"})

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def phone(self):
        return "010-" + str(uuid.uuid4().int)[:4] + "-" + str(uuid.uuid4().int)[:4]

    def member(self, name, code=None, group=True):
        b = Browser(self.server)
        b.phone = self.phone()
        status, _, data = b.call("POST", "/api/v2/auth/signup", {"name": name, "phone": b.phone, "password": PW},
                                 headers={"X-Forwarded-For": next(_IPS), "X-Forwarded-Proto": "https"})
        self.assertEqual(status, 200, data)
        b.id = data["me_id"]
        if code:
            self.assertEqual(b.call("POST", "/api/v2/groups/join", {"code": code})[0], 200)
        elif group:
            self.assertEqual(b.call("POST", "/api/v2/groups")[0], 200)
        return b

    def code(self, b):
        return b.state()["state"]["groups"][0]["invite"]["code"]

    def family(self, *names):
        first = self.member(names[0])
        return [first] + [self.member(n, self.code(first)) for n in names[1:]]

    def share(self, b, pos=None):
        status, _, data = b.call("POST", "/api/v2/me/location-share", {"agree": True})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["sharing"])
        if pos:
            status, _, data = b.call("POST", "/api/v2/me/location", pos)
            self.assertEqual(status, 200, data)
            self.assertTrue(data["saved"])

    def seen(self, viewer):
        status, _, data = viewer.call("GET", "/api/v2/family/locations")
        self.assertEqual(status, 200, data)
        return {p["name"]: p for p in data["people"]}

    def sql(self, query, args=()):
        with closing(sqlite3.connect(self.server.db_path)) as c, c:
            return c.execute(query, args).fetchall()

    def rows(self, table, user_id):
        return self.sql(f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (user_id,))[0][0]

    # ---- 켜기·동의 ----
    def test_needs_consent_and_a_family_group(self):
        alone = self.member("혼자", group=False)
        self.assertEqual(alone.call("POST", "/api/v2/me/location-share", {"agree": True})[0], 409)
        b = self.member("동의안함")
        for body in ({}, {"agree": False}, {"agree": "true"}):
            self.assertEqual(b.call("POST", "/api/v2/me/location-share", body)[0], 400, body)
        self.assertFalse(b.call("GET", "/api/v2/me/location-share")[2]["sharing"])
        self.assertTrue(b.state()["state"]["features"]["locationSharing"])

    def test_sharing_members_see_each_other_and_others_see_nothing(self):
        a, b, c = self.family("공유에이", "공유비", "안공유씨")
        self.share(a, A_POS)
        self.share(b, B_POS)
        seen = self.seen(a)
        self.assertEqual(set(seen), {"공유에이", "공유비"})            # 공유하지 않는 사람은 목록에도 없음
        self.assertEqual((seen["공유비"]["lat"], seen["공유비"]["lng"], seen["공유비"]["accuracy"]), (35.5, 129.25, 8))
        self.assertTrue(seen["공유에이"]["me"])
        self.assertIsNotNone(seen["공유비"]["updatedAt"])
        # 공유하지 않는 가족은 다른 사람 위치를 볼 수 없음
        status, _, data = c.call("GET", "/api/v2/family/locations")
        self.assertEqual((status, data["sharing"], data["people"]), (200, False, []))
        # 다른 그룹 사람은 공유해도 이 가족의 위치를 볼 수 없음
        other = self.member("다른그룹")
        self.share(other, A_POS)
        self.assertEqual(set(self.seen(other)), {"다른그룹"})
        # 로그인하지 않으면 401
        self.assertEqual(Browser(self.server).call("GET", "/api/v2/family/locations")[0], 401)

    def test_positions_never_go_into_the_shared_state(self):
        a, b = self.family("상태에이", "상태비")
        self.share(a, {"lat": 33.123456, "lng": 126.654321, "accuracy": 5, "ageMs": 0})
        for viewer in (a, b):
            text = str(viewer.state())
            self.assertNotIn("33.12346", text)
            self.assertNotIn("126.65432", text)
            self.assertNotIn("33.123456", text)
        log = (self.server.dir / "server.log").read_text(encoding="utf-8")
        self.assertNotIn("33.12", log)
        self.assertNotIn("126.65", log)

    def test_only_the_latest_position_is_kept(self):
        (a,) = self.family("최신만")
        self.share(a, A_POS)
        import time
        # 5초 제한을 지난 것처럼
        self.sql("UPDATE live_locations SET received_at = received_at - 10 WHERE user_id = ?", (a.id,))
        status, _, data = a.call("POST", "/api/v2/me/location", B_POS)
        self.assertEqual((status, data["saved"]), (200, True))
        self.assertEqual(self.rows("live_locations", a.id), 1)
        self.assertEqual(self.seen(a)["최신만"]["lat"], 35.5)
        # 바로 다시 보내면 저장하지 않고 넘김 (오류 아님)
        self.assertEqual(a.call("POST", "/api/v2/me/location", A_POS)[2]["saved"], False)
        self.assertEqual(self.seen(a)["최신만"]["lat"], 35.5)
        self.assertLess(abs(self.seen(a)["최신만"]["updatedAt"] / 1000 - (time.time() - 1.5)), 15)

    def test_bad_values_are_refused_without_echoing_them(self):
        (a,) = self.family("값검사")
        self.share(a)
        for body in ({"lat": 91, "lng": 0}, {"lat": 0, "lng": 181}, {"lat": "37", "lng": 127}, {"lat": None, "lng": 1},
                     {"lat": True, "lng": 1}, {"lat": 1, "lng": 1, "accuracy": -1}, {"lat": 1, "lng": 1, "ageMs": 3_600_000}):
            status, _, data = a.call("POST", "/api/v2/me/location", body)
            self.assertEqual(status, 400, body)
            self.assertNotIn(str(body.get("lat")), str(data.get("detail", "")) if isinstance(data, dict) else "")
        status, _, data = a.call("POST", "/api/v2/me/location", {"lat": [1], "lng": {"x": 1}})
        self.assertIn(status, (400, 422))
        self.assertNotIn("'x'", str(data))

    # ---- 끄기·지우기 ----
    def test_stopping_removes_the_position_at_once_and_restart_starts_empty(self):
        a, b = self.family("끄는에이", "보는비")
        self.share(a, A_POS)
        self.share(b, B_POS)
        self.assertIn("끄는에이", self.seen(b))
        self.assertEqual(a.call("DELETE", "/api/v2/me/location-share")[0], 200)
        self.assertNotIn("끄는에이", self.seen(b))
        self.assertEqual((self.rows("location_shares", a.id), self.rows("live_locations", a.id)), (0, 0))
        self.assertEqual(a.call("POST", "/api/v2/me/location", A_POS)[0], 409)     # 꺼진 뒤 보내면 거부
        self.share(a)
        self.assertIsNone(self.seen(b)["끄는에이"]["lat"])                          # 다시 켜면 예전 위치 없음

    def test_logout_withdraw_leave_and_removal_delete_the_position(self):
        a, b, c, d, e = self.family("남는에이", "로그아웃비", "탈퇴씨", "나가는디", "내보낼이")
        for x, pos in ((a, A_POS), (b, B_POS), (c, B_POS), (d, B_POS), (e, B_POS)):
            self.share(x, pos)
        self.assertEqual(len(self.seen(a)), 5)
        self.assertEqual(b.call("POST", "/api/v2/auth/logout")[0], 200)
        self.assertEqual(c.call("POST", "/api/v2/me/withdraw", {"password": PW})[0], 200)
        self.assertEqual(d.call("POST", "/api/v2/groups/leave")[0], 200)
        self.assertEqual(a.call("POST", f"/api/v2/groups/members/{e.id}/remove")[0], 200)
        self.assertEqual(set(self.seen(a)), {"남는에이"})
        for x in (b, c, d, e):
            self.assertEqual((self.rows("location_shares", x.id), self.rows("live_locations", x.id)), (0, 0), x.id)
        # 다시 로그인해도 공유는 꺼진 채 (로그인 세션마다 다시 켜야 함)
        self.assertFalse(e.call("GET", "/api/v2/me/location-share")[2]["sharing"])

    def test_nobody_can_turn_someone_elses_sharing_on_or_off(self):
        a, b = self.family("본인에이", "남비")
        self.share(a, A_POS)
        # 사람 id 를 받는 위치 API 는 없음: 다른 사람 id 를 보내도 본인 것만 바뀜
        b.call("DELETE", "/api/v2/me/location-share", {"userId": a.id})
        b.call("POST", "/api/v2/me/location", dict(A_POS, userId=a.id))
        self.share(b)
        self.assertEqual(self.seen(b)["본인에이"]["lat"], 37.0)
        status, _, data = b.call("POST", "/api/v2/me/location-share", {"agree": True, "userId": a.id})
        self.assertEqual(status, 200)
        self.assertTrue(a.call("GET", "/api/v2/me/location-share")[2]["sharing"])

    def test_only_the_phone_that_turned_it_on_sends_positions(self):
        (a,) = self.family("두기기")
        self.share(a, A_POS)
        other = Browser(self.server)
        self.assertEqual(other.call("POST", "/api/v2/auth/login", {"phone": a.phone, "password": PW})[0], 200)
        mine, theirs = a.call("GET", "/api/v2/me/location-share")[2], other.call("GET", "/api/v2/me/location-share")[2]
        self.assertEqual((mine["sharing"], mine["thisDevice"]), (True, True))
        self.assertEqual((theirs["sharing"], theirs["thisDevice"]), (True, False))
        self.assertEqual(other.call("POST", "/api/v2/me/location", B_POS)[0], 409)
        self.assertEqual(self.seen(a)["두기기"]["lat"], 37.0)
        # 다른 기기에서 로그아웃해도 이 기기의 공유는 그대로
        self.assertEqual(other.call("POST", "/api/v2/auth/logout")[0], 200)
        self.assertTrue(a.call("GET", "/api/v2/me/location-share")[2]["thisDevice"])

    # ---- 감지용 휴대폰 ----
    def test_a_phone_used_as_its_owners_fall_detector_cannot_share(self):
        (a,) = self.family("감지폰")
        status, _, data = a.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})
        self.assertEqual(status, 200, data)
        home_id = data["state"]["homes"][0]["id"]
        self.share(a, A_POS)
        status, _, data = a.call("POST", f"/api/v2/homes/{home_id}/devices/pairing", {"type": "phone", "location": "거실", "own": True})
        self.assertEqual(status, 200, data)
        status, _, data = self.server.request("POST", "/api/v2/device/pair", {"code": data["pairing"]["code"], "mode": "self"})
        self.assertEqual(status, 200, data)
        # 연결하는 순간 공유가 끝나고 위치가 지워짐
        self.assertEqual((self.rows("location_shares", a.id), self.rows("live_locations", a.id)), (0, 0))
        status, _, data = a.call("POST", "/api/v2/me/location-share", {"agree": True})
        self.assertEqual(status, 409)
        self.assertIn("감지 기기", data["detail"] if "detail" in data else str(data))
        self.assertTrue(a.call("GET", "/api/v2/me/location-share")[2]["detectorPhone"])

    # ---- 보안 연결 ----
    def test_only_https_or_this_computer(self):
        (a,) = self.family("연결검사")
        self.share(a)
        remote_http = {"X-Forwarded-For": "203.0.113.7"}
        remote_https = {"X-Forwarded-For": "203.0.113.7", "X-Forwarded-Proto": "https"}
        self.assertEqual(a.call("GET", "/api/v2/family/locations", headers=remote_http)[0], 403)
        self.assertEqual(a.call("POST", "/api/v2/me/location", A_POS, headers=remote_http)[0], 403)
        self.assertEqual(a.call("GET", "/api/v2/family/locations", headers=remote_https)[0], 200)


if __name__ == "__main__":
    unittest.main()
