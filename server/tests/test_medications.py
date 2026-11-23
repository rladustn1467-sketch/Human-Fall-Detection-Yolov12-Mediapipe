"""medications.py on a temporary database: fixed ingredient table, search, saving with consent, who sees what,
the one line during a fall, withdrawal, leaving the group, the DB 18 migration of old free-text medications,
and the HTTP endpoints.

Run from the project folder with the server venv:
  server\\venv\\Scripts\\python.exe -m unittest discover -s server/tests -t server
"""
import json
import sqlite3
from urllib.parse import quote
import tempfile
import unittest
from pathlib import Path

import accounts
import db
import incidents
import medications
import people
from tests.test_people import PeopleTestBase


class TableTest(unittest.TestCase):
    def test_label_name_first_then_class(self):
        self.assertEqual(medications.label(["warfarin"], "와파린"), "와파린 (Warfarin) — 항응고제 · 피를 묽게 하는 약")
        self.assertEqual(medications.label(["apixaban"], "엘리퀴스"), "아픽사반 (Apixaban) — 항응고제 · 피를 묽게 하는 약")
        self.assertEqual(medications.label(["clopidogrel"], "플라빅스"),
                         "클로피도그렐 (Clopidogrel) — 항혈소판제 · 혈소판이 뭉치지 않게 하는 약")
        self.assertEqual(medications.label([], "혈압약"), "혈압약")   # 표에 없으면 입력한 글 그대로, 분류 없음

    def test_aspirin_dose(self):
        self.assertIn("진통·해열 용량", medications.label(["aspirin"], "아스피린", "pain"))
        self.assertIn("용량 확인 필요", medications.label(["aspirin"], "아스피린", None))
        self.assertFalse(medications.is_bleeding(["aspirin"], "pain"))
        self.assertTrue(medications.is_bleeding(["aspirin"], "low"))     # 저용량 단독도 '복용 중' (사용자 결정)
        self.assertTrue(medications.is_bleeding(["aspirin"], None))      # 모르면 보수적으로
        self.assertTrue(medications.is_bleeding(["warfarin"]))
        self.assertFalse(medications.is_bleeding([]))

    def test_every_ingredient_has_atc_class_and_source(self):
        # 혈압약·당뇨약 추가 (2026-11-16 사용자 요청). ATC 를 확인하지 못한 성분(둘라글루티드)은 None
        for key, (ko, en, atc, cls, sub, src) in medications.INGREDIENTS.items():
            self.assertTrue(ko and en and sub and src.startswith("https://"), key)
            if atc is not None:
                self.assertRegex(atc, r"^[A-Z]\d\d[A-Z]{2}\d\d$", key)
            self.assertIn(cls, (medications.ANTICOAGULANT, medications.ANTIPLATELET, medications.BP, medications.DM))
        self.assertIsNone(medications.INGREDIENTS["dulaglutide"][2])
        for name, keys in medications.ALIASES:
            self.assertTrue(keys and all(k in medications.INGREDIENTS for k in keys), name)
        self.assertNotIn("쿠마딘", [n for n, _ in medications.ALIASES])   # 국내 제품명으로 확인되지 않음
        self.assertNotIn("포시가", [n for n, _ in medications.ALIASES])   # 국내 판매 종료

    def test_bp_and_diabetes(self):
        self.assertEqual(medications.label(["amlodipine"], "노바스크"), "암로디핀 (Amlodipine) — 혈압약 · 칼슘채널차단제")
        self.assertEqual(medications.search("트윈스타")[0]["label"],
                         "텔미사르탄 + 암로디핀 (Telmisartan + Amlodipine) — 혈압약 · 복합제")
        self.assertEqual(medications.search("제미메트")[0]["ingredients"], ["gemigliptin", "metformin"])
        self.assertFalse(medications.is_bleeding(["amlodipine"]))
        self.assertFalse(medications.is_bleeding(["metformin"], None, "diabetes"))
        for cat in ("bp", "diabetes"):
            ex = medications.examples(cat)
            self.assertGreaterEqual(len(ex), 8, cat)
            self.assertTrue(all(e["ingredients"] for e in ex), cat)   # 예시는 모두 성분표에 있음

    def test_search(self):
        r = medications.search("자렐")
        self.assertEqual(r[0]["ingredients"], ["rivaroxaban"])
        self.assertIn("리바록사반 (Rivaroxaban)", r[0]["label"])
        combo = next(x for x in medications.search("플라빅스") if x["name"] == "플라빅스에이")
        self.assertEqual(combo["ingredients"], ["clopidogrel", "aspirin"])
        self.assertIn("복합제", combo["label"])
        asp = next(x for x in medications.search("아스피린") if x["name"] == "아스피린")
        self.assertTrue(asp["askAspirinDose"])
        self.assertEqual(medications.search("warf")[0]["ingredients"], ["warfarin"])
        self.assertEqual(medications.search("  "), [])
        self.assertEqual(medications.search("혈압약"), [])

    def test_categories(self):
        self.assertEqual(medications.label([], "당뇨약", category="diabetes"), "당뇨약 (이름 모름)")
        self.assertEqual(medications.label([], "메트포르민", category="diabetes"), "메트포르민 (당뇨약 · 직접 입력)")
        # 이름을 몰라도 '피를 묽게 하는 약'을 고르면 출혈 관련 약 (가족에게 '등록 안 됨'으로 잘못 보이지 않게)
        self.assertTrue(medications.is_bleeding([], None, "thinner"))
        self.assertFalse(medications.is_bleeding([], None, "diabetes"))
        items = medications.clean_items([{"text": "피를 묽게 하는 약", "category": "thinner"}, "혈압약",
                                         {"text": "메트포르민", "category": "diabetes"}])
        self.assertEqual([i["category"] for i in items], ["thinner", "bp", "diabetes"])
        with self.assertRaises(accounts.AccountError):
            medications.clean_items([{"text": "x", "category": "vitamin"}])
        ex = medications.examples("thinner")
        self.assertIn("자렐토", [e["name"] for e in ex])
        self.assertTrue(all(e["ingredients"] for e in ex))   # 예시는 모두 성분표에 있음
        self.assertEqual(medications.examples("osteo"), [])   # 확인된 목록이 없는 종류는 예시 없음

    def test_clean_items(self):
        self.assertIsNone(medications.clean_items(None))
        self.assertEqual(medications.clean_items([]), [])
        items = medications.clean_items(["자렐토", " 혈압약 ", {"text": "아스피린", "ingredients": ["aspirin"], "aspirinDose": "low"},
                                         "자렐토"])
        self.assertEqual([i["ingredients"] for i in items], [["rivaroxaban"], [], ["aspirin"]])   # 같은 약은 한 번
        combo = medications.clean_items([{"text": "클로스원", "ingredients": ["clopidogrel", "aspirin"]}])
        self.assertEqual(combo[0]["aspirinDose"], "low")   # 복합제의 아스피린은 저용량
        for bad in ([{"text": "x", "ingredients": ["unknown"]}], [{"text": ""}], [{"text": "와파린", "ingredients": ["warfarin"],
                    "aspirinDose": "low"}], [{"text": "아스피린", "ingredients": ["aspirin"], "aspirinDose": "big"}], [3],
                    ["가" * 41], ["약"] * 31):
            with self.assertRaises(accounts.AccountError):
                medications.clean_items(bad)


class SaveAndShareTest(PeopleTestBase):
    def setUp(self):
        super().setUp()
        # 에이: 감지 대상자, 집 하나. 비: 같은 그룹 가족. 씨: 다른 그룹
        self.home = self.setup(self.a)

    def save(self, user, items):
        people.update_profile(self.conn, user, "가족에이" if user == self.a else "가족비", {"medications": items})

    def fall(self, key):
        return incidents.create(self.conn, self.home, "거실", "dev", dedupe_key=key, now=self.now * 1000)[0]

    def inc_of(self, viewer, inc_id):
        return next(i for i in self.state(viewer)["incidents"] if i["id"] == inc_id)

    def test_saving_needs_store_consent(self):
        self.assertAccountError(409, self.save, self.a, ["자렐토"])
        self.save(self.a, [])   # '없음'은 동의 없이 저장 가능
        self.assertEqual(self.me(self.a)["medications"], [])
        medications.set_consent(self.conn, self.a, "store", True, now=self.now)
        self.save(self.a, ["자렐토", "혈압약"])
        meds = self.me(self.a)["medications"]
        # '혈압약'은 약 종류 이름 그대로라 '이름 모름'으로 보임 (사용자 결정 2026-11-16: 종류 칩 → 모름/직접 입력)
        self.assertEqual([m["label"] for m in meds],
                         ["리바록사반 (Rivaroxaban) — 항응고제 · 피를 묽게 하는 약", "혈압약 (이름 모름)"])
        self.assertEqual([m["bleeding"] for m in meds], [True, False])
        self.assertTrue(self.me(self.a)["medConsent"]["store"]["granted"])

    def test_family_never_receives_the_list(self):
        medications.set_consent(self.conn, self.a, "store", True, now=self.now)
        medications.set_consent(self.conn, self.a, "share", True, now=self.now)
        self.save(self.a, ["와파린"])
        other = next(p for p in self.state(self.b)["people"] if p["id"] == self.a)
        self.assertIsNone(other["medications"])
        self.assertTrue(other["medicationsHidden"])
        self.assertNotIn("medConsent", other)
        self.assertNotIn("와파린", json.dumps(self.state(self.b), ensure_ascii=False))

    def test_share_line_only_with_prior_consent(self):
        medications.set_consent(self.conn, self.a, "store", True, now=self.now)
        self.save(self.a, ["엘리퀴스"])
        before = self.fall("k1")   # 공유 동의 전 사고
        self.assertEqual(self.inc_of(self.b, before)["medShare"], {})
        self.assertEqual(self.inc_of(self.a, before)["medShare"], {self.a: "yes"})   # 본인은 봄
        medications.set_consent(self.conn, self.a, "share", True, now=self.now)
        self.assertEqual(self.inc_of(self.b, before)["medShare"], {})   # 사고 뒤 동의는 지난 사고에 적용 안 함
        incidents.self_ok(self.conn, self.a, before, now=self.now * 1000 + 1000)
        from tests.test_incidents import finish_injury_questions   # 결정 9: 질문까지 마쳐야 사고가 닫힘
        finish_injury_questions(self.conn, self.a, before, self.now * 1000 + 2000)
        after = self.fall("k2")
        self.assertEqual(self.inc_of(self.b, after)["medShare"], {self.a: "yes"})
        self.assertNotIn("엘리퀴스", json.dumps(self.inc_of(self.b, after), ensure_ascii=False))

    def test_unknown_name_thinner_is_shared_as_yes(self):
        medications.set_consent(self.conn, self.a, "store", True, now=self.now)
        medications.set_consent(self.conn, self.a, "share", True, now=self.now)
        self.save(self.a, [{"text": "피를 묽게 하는 약", "category": "thinner"}])
        self.assertEqual(self.me(self.a)["medications"][0]["label"], "피를 묽게 하는 약 (이름 모름)")
        inc = self.fall("k1")
        self.assertEqual(self.inc_of(self.b, inc)["medShare"], {self.a: "yes"})

    def test_withdrawing_share_hides_past_incidents(self):
        medications.set_consent(self.conn, self.a, "store", True, now=self.now)
        medications.set_consent(self.conn, self.a, "share", True, now=self.now)
        self.save(self.a, ["혈압약"])
        inc = self.fall("k1")
        self.assertEqual(self.inc_of(self.b, inc)["medShare"], {self.a: "no"})
        medications.set_consent(self.conn, self.a, "share", False, now=self.now)
        self.assertEqual(self.inc_of(self.b, inc)["medShare"], {})

    def test_share_needs_store_and_store_withdrawal_deletes(self):
        self.assertAccountError(409, medications.set_consent, self.conn, self.a, "share", True)
        medications.set_consent(self.conn, self.a, "store", True, now=self.now)
        medications.set_consent(self.conn, self.a, "share", True, now=self.now)
        self.save(self.a, ["와파린"])
        medications.set_consent(self.conn, self.a, "store", False, now=self.now + 1)
        me = self.me(self.a)
        self.assertIsNone(me["medications"])
        self.assertFalse(me["medConsent"]["share"]["granted"])
        self.assertEqual(self.count("user_medications"), 0)
        kinds = [(r["kind"], r["granted"]) for r in self.conn.execute("SELECT kind, granted FROM health_consents ORDER BY id")]
        self.assertEqual(kinds, [("store", 1), ("share", 1), ("store", 0), ("share", 0)])   # 기록은 쌓임
        self.assertAccountError(400, medications.set_consent, self.conn, self.a, "other", True)

    def test_leaving_group_forgets_everything(self):
        medications.set_consent(self.conn, self.a, "store", True, now=self.now)
        medications.set_consent(self.conn, self.a, "share", True, now=self.now)
        self.save(self.a, ["와파린"])
        self.fall("k1")
        accounts.leave_group(self.conn, self.a)
        for table in ("user_medications", "health_consents", "incident_med_snapshots"):
            self.assertEqual(self.count(table), 0, table)

    def test_health_only_for_targets(self):
        self.assertAccountError(409, self.save, self.b, [])


class MigrationTest(unittest.TestCase):
    def test_old_free_text_moves_and_stays_private(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "m.db"
        db.init(path, [m for m in db.MIGRATIONS if m[0] < 18])
        conn = sqlite3.connect(str(path))
        rows = [("u1", '["아스피린", " 혈압약 ", ""]'), ("u2", "[]"), ("u3", None)]
        for n, (uid, meds) in enumerate(rows):
            conn.execute("""INSERT INTO users (id, name, phone, password_hash, created_at, medications)
                            VALUES (?, '이름', ?, 'x', 0, ?)""", (uid, f"0101111000{n}", meds))
        conn.commit()
        conn.close()
        self.assertEqual(db.init(path), max(m[0] for m in db.MIGRATIONS))
        conn = db.connect(path)
        self.addCleanup(conn.close)
        u1 = conn.execute("SELECT * FROM users WHERE id = 'u1'").fetchone()
        self.assertEqual([r["text"] for r in conn.execute("SELECT text FROM user_medications WHERE user_id='u1' ORDER BY pos")],
                         ["아스피린", "혈압약"])
        self.assertEqual(medications.for_owner(conn, u1)[0]["ingredients"], ["aspirin"])   # 표의 이름이면 분류됨
        self.assertTrue(medications.has_bleeding(conn, "u1"))
        self.assertEqual(u1["medications"], '["아스피린", " 혈압약 ", ""]')   # 옛 칸은 지우지 않음
        self.assertEqual(medications.for_owner(conn, conn.execute("SELECT * FROM users WHERE id='u2'").fetchone()), [])
        self.assertIsNone(medications.for_owner(conn, conn.execute("SELECT * FROM users WHERE id='u3'").fetchone()))
        self.assertFalse(medications.consent(conn, "u1", "share")["granted"])   # 동의 기록 없음 → 본인만



class MedicationApiTest(unittest.TestCase):
    """The endpoints on a COPY of the server (login, structured items, consent, what the family receives)."""

    @classmethod
    def setUpClass(cls):
        from tests.test_api_v2 import ServerCopy
        cls.server = ServerCopy()

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def member(self, name, n, code=None):
        from tests.test_auth_api import PW, Browser
        b = Browser(self.server)
        status, _, data = b.call("POST", "/api/v2/auth/signup", {"name": name, "phone": f"010-3{n:03d}-4000", "password": PW},
                                 headers={"X-Forwarded-For": f"198.51.100.{100 + n}", "X-Forwarded-Proto": "https"})
        self.assertEqual(status, 200, data)
        b.id = data["me_id"]
        if code:
            self.assertEqual(b.call("POST", "/api/v2/groups/join", {"code": code})[0], 200)
        else:
            self.assertEqual(b.call("POST", "/api/v2/groups")[0], 200)
        return b

    def test_flow(self):
        from tests.test_auth_api import Browser
        self.assertEqual(Browser(self.server).call("GET", "/api/v2/medications/search?q=" + quote("자렐"))[0], 401)
        a = self.member("약에이", 1)
        code = a.state()["state"]["groups"][0]["invite"]["code"]
        b = self.member("약비", 2, code)
        status, _, data = a.call("GET", "/api/v2/medications/search?q=" + quote("자렐"))
        self.assertEqual((status, data["results"][0]["ingredients"]), (200, ["rivaroxaban"]))
        self.assertEqual(a.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})[0], 200)
        items = [{"text": "아스피린", "ingredients": ["aspirin"], "aspirinDose": "pain"}, "엘리퀴스"]
        status, _, data = a.call("POST", "/api/v2/me/profile", {"name": "약에이", "medications": items})
        self.assertEqual(status, 409, data)   # 저장 동의 전
        self.assertEqual(a.call("POST", "/api/v2/me/consents", {"kind": "store", "granted": True})[0], 200)
        status, _, data = a.call("POST", "/api/v2/me/profile", {"name": "약에이", "medications": items})
        self.assertEqual(status, 200, data)
        me = next(p for p in data["state"]["people"] if p["id"] == a.id)
        self.assertEqual([m["label"] for m in me["medications"]],
                         ["아스피린 (Aspirin) — 진통·해열 용량", "아픽사반 (Apixaban) — 항응고제 · 피를 묽게 하는 약"])
        other = next(p for p in b.state()["state"]["people"] if p["id"] == a.id)
        self.assertEqual((other["medications"], other["medicationsHidden"]), (None, True))
        self.assertEqual(a.call("POST", "/api/v2/me/consents", {"kind": "nope", "granted": True})[0], 400)


if __name__ == "__main__":
    unittest.main()
