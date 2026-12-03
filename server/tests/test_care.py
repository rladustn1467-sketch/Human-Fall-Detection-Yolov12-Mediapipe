"""care.py: real 119 call records and care records after a fall (3단계) on a temporary database, plus HTTP endpoints.

Rules checked: pressing the 119 button is logged once per person; the "통화하셨나요?" question is shown only to the
person who pressed, only after the incident ended, and only once (skip never asks again); call records are visible to
the whole group; care records are visible to the treated person and the person who entered them, and to the rest of
the group only while the treated person agrees to 'care_share' (withdrawing hides them again); only the person who
entered a record can change it; the treated person can delete it; another group cannot touch anything; leaving the
group deletes that person's care records. Nothing contacts 119.

Run from the project folder with the server venv:
  server\\venv\\Scripts\\python.exe -m unittest discover -s server/tests -t server
"""
import unittest

import accounts
import care
import incidents
import medications
from tests.test_incidents import S, T, IncidentTestBase

H = 3_600_000


class Call119Test(IncidentTestBase):
    def ended(self):
        """60초 무응답 → 가족 비가 맡음 (checking). 사고는 아직 열림."""
        iid = self.fall()
        incidents.tick(self.conn, T + 61 * S)
        incidents.take_over(self.conn, self.b, iid, now=T + 70 * S)
        return iid

    def test_press_logged_once_and_visible_to_group(self):
        iid = self.fall()
        care.pressed(self.conn, self.b, iid, now=T + 20 * S)
        care.pressed(self.conn, self.b, iid, now=T + 25 * S)   # 다시 눌러도 한 줄
        v = self.view(self.d, iid)
        self.assertEqual(len(v["calls119"]), 1)
        c = v["calls119"][0]
        self.assertEqual((c["callerId"], c["pressedAt"], c["prompt"], c["called"]), (self.b, T + 20 * S, "pending", None))
        self.assertIn("모의 119 전화 버튼을 눌렀어요 (실제로 전화가 걸리지 않아요)", " ".join(l["text"] for l in v["log"]))   # 2026-12-03 결정
        self.assertFalse(self.view(self.b, iid)["call119Prompt"])   # 사고가 열려 있으면 묻지 않음

    def test_prompt_only_to_presser_after_end_and_once(self):
        iid = self.ended()
        care.pressed(self.conn, self.b, iid, now=T + 80 * S)
        incidents.close_checked(self.conn, self.b, iid, now=T + 90 * S)
        self.assertTrue(self.view(self.b, iid)["call119Prompt"])
        self.assertFalse(self.view(self.d, iid)["call119Prompt"])   # 누르지 않은 가족에게는 묻지 않음
        self.assertFalse(self.view(self.a, iid)["call119Prompt"])
        care.answer_prompt(self.conn, self.b, iid, "called", {"calledAt": T + 85 * S, "ambulance": "yes", "transported": "yes",
                                                              "hospital": "  한빛병원 ", "note": "구급대가 10분 뒤 도착"}, now=T + H)
        self.assertFalse(self.view(self.b, iid)["call119Prompt"])
        c = self.view(self.d, iid)["calls119"][0]   # 그룹 가족 모두 봄 (사용자 결정 2026-11-16)
        self.assertEqual((c["prompt"], c["called"], c["calledAt"], c["hospital"], c["enteredBy"]),
                         ("answered", "yes", T + 85 * S, "한빛병원", self.b))
        self.assertAccountError(409, care.answer_prompt, self.conn, self.b, iid, "skip", None, now=T + H)

    def test_skip_never_asks_again_and_not_called_clears_details(self):
        iid = self.ended()
        care.pressed(self.conn, self.b, iid, now=T + 80 * S)
        care.pressed(self.conn, self.d, iid, now=T + 81 * S)
        incidents.close_checked(self.conn, self.b, iid, now=T + 90 * S)
        care.answer_prompt(self.conn, self.b, iid, "skip", None, now=T + H)
        care.answer_prompt(self.conn, self.d, iid, "not_called", {"hospital": "무시됨"}, now=T + H)
        v = self.view(self.b, iid)
        self.assertFalse(v["call119Prompt"])
        rows = {c["callerId"]: c for c in v["calls119"]}
        self.assertEqual((rows[self.b]["prompt"], rows[self.b]["called"]), ("skipped", None))
        self.assertEqual((rows[self.d]["prompt"], rows[self.d]["called"], rows[self.d]["hospital"]), ("answered", "no", None))
        # 건너뛴 사람도 나중에 사고 기록에서 직접 채울 수 있음
        care.update_call(self.conn, self.b, rows[self.b]["id"], {"called": "yes", "ambulance": "unknown"}, now=T + 2 * H)
        c = next(c for c in self.view(self.d, iid)["calls119"] if c["callerId"] == self.b)
        self.assertEqual((c["prompt"], c["called"], c["ambulance"]), ("skipped", "yes", "unknown"))

    def test_add_edit_delete_rules(self):
        iid = self.ended()
        care.add_call(self.conn, self.d, iid, {"callerId": self.b, "called": "yes", "note": "처리 메모"}, now=T + H)
        rid = self.view(self.a, iid)["calls119"][0]["id"]
        self.assertAccountError(403, care.update_call, self.conn, self.a, rid, {"called": "no"}, now=T + H)
        care.update_call(self.conn, self.b, rid, {"called": "yes", "hospital": "병원"}, now=T + H)   # 통화한 사람도 고침
        self.assertAccountError(403, care.delete_call, self.conn, self.b, rid)   # 지우기는 입력한 사람(디)만
        self.assertAccountError(400, care.add_call, self.conn, self.d, iid, {"callerId": self.c}, now=T + H)   # 다른 그룹 사람
        self.assertAccountError(400, care.add_call, self.conn, self.d, iid, {"note": "가" * 301}, now=T + H)
        self.assertAccountError(400, care.add_call, self.conn, self.d, iid, {"ambulance": "maybe"}, now=T + H)
        self.assertAccountError(400, care.add_call, self.conn, self.d, iid, {"calledAt": T - 2 * 86_400_000}, now=T + H)
        self.assertAccountError(404, care.add_call, self.conn, self.c, iid, {}, now=T + H)   # 다른 그룹은 없는 사고
        self.assertAccountError(404, care.pressed, self.conn, self.c, iid, now=T + H)
        care.pressed(self.conn, self.d, iid, now=T + H)
        pressed = next(c for c in self.view(self.d, iid)["calls119"] if c["pressedAt"])
        self.assertAccountError(409, care.delete_call, self.conn, self.d, pressed["id"])   # 버튼 기록은 남김

    def test_entered_by_can_delete_manual_record(self):
        iid = self.ended()
        care.add_call(self.conn, self.d, iid, {"called": "no"}, now=T + H)
        rid = self.view(self.d, iid)["calls119"][0]["id"]
        care.delete_call(self.conn, self.d, rid)
        self.assertEqual(self.view(self.d, iid)["calls119"], [])


class CareTest(IncidentTestBase):
    VISIT = {"status": "done", "place": "er", "tests": ["ct", "xray"], "clinicianNote": "  뼈에 금이 가지 않았다고 함. 2주 뒤 다시 오라고 함 ",
             "revisitOn": "2027-01-29"}

    def add(self, user, iid, subject=None, **extra):
        body = dict(self.VISIT, subjectId=subject or self.a, visitAt=T + 2 * H, **extra)
        care.add_care(self.conn, user, iid, body, now=T + 3 * H)
        return self.view(user, iid)["care"][-1]

    def test_visible_to_subject_and_entered_by_only(self):
        iid = self.fall()
        c = self.add(self.b, iid)   # 가족이 대신 입력 (결정 8)
        self.assertEqual((c["subjectId"], c["enteredBy"], c["place"], c["tests"], c["clinicianNote"], c["revisitOn"]),
                         (self.a, self.b, "er", ["xray", "ct"], "뼈에 금이 가지 않았다고 함. 2주 뒤 다시 오라고 함", "2027-01-29"))
        self.assertEqual(len(self.view(self.a, iid)["care"]), 1)   # 진료받은 본인
        self.assertEqual(self.view(self.d, iid)["care"], [])        # 다른 가족은 동의 전에는 못 봄

    def test_share_consent_and_withdraw(self):
        iid = self.fall()
        self.add(self.b, iid)
        medications.set_consent(self.conn, self.a, "care_share", True, now=1)
        c = self.view(self.d, iid)["care"]
        self.assertEqual((len(c), c[0]["shared"]), (1, True))
        self.assertEqual(medications.owner_consents(self.conn, self.a)["care_share"]["granted"], True)
        medications.set_consent(self.conn, self.a, "care_share", False, now=2)
        self.assertEqual(self.view(self.d, iid)["care"], [])   # 철회하면 다시 숨김 (지난 기록도)
        self.assertAccountError(404, care.update_care, self.conn, self.d, c[0]["id"], self.VISIT, now=T + 4 * H)

    def test_edit_by_entered_by_delete_by_subject(self):
        iid = self.fall()
        c = self.add(self.b, iid)
        self.assertAccountError(403, care.update_care, self.conn, self.a, c["id"], self.VISIT, now=T + 4 * H)
        care.update_care(self.conn, self.b, c["id"], dict(self.VISIT, status="planned", clinicianNote=None), now=T + 4 * H)
        c2 = self.view(self.b, iid)["care"][0]
        self.assertEqual((c2["status"], c2["clinicianNote"], c2["updatedAt"]), ("planned", None, T + 4 * H))
        care.delete_care(self.conn, self.a, c["id"])   # 본인은 자기 건강 정보를 지울 수 있음
        self.assertEqual(self.view(self.b, iid)["care"], [])

    def test_validation(self):
        iid = self.fall()
        bad = [({"status": None}, "status"), ({"place": "home"}, "place"), ({"tests": ["pet"]}, "tests"),
               ({"clinicianNote": "가" * 1001}, "clinicianNote"), ({"revisitOn": "29/01/2027"}, "revisitOn")]
        for extra, field in bad:
            with self.subTest(field=field):
                body = dict(self.VISIT, subjectId=self.a, **extra)
                self.assertAccountError(400, care.add_care, self.conn, self.b, iid, body, now=T + H)
        self.assertAccountError(400, care.add_care, self.conn, self.b, iid, dict(self.VISIT, subjectId=self.c), now=T + H)
        self.assertAccountError(404, care.add_care, self.conn, self.c, iid, dict(self.VISIT, subjectId=self.c), now=T + H)
        # 예정 진료는 앞으로의 날짜도 됨
        care.add_care(self.conn, self.b, iid, dict(self.VISIT, subjectId=self.a, status="planned", visitAt=T + 30 * 86_400_000), now=T + H)

    def test_leaving_group_deletes_own_care_records(self):
        iid = self.fall()
        self.add(self.b, iid, subject=self.d)
        self.add(self.b, iid, subject=self.a)
        accounts.leave_group(self.conn, self.d)
        rows = self.conn.execute("SELECT subject_id FROM incident_care").fetchall()
        self.assertEqual([r[0] for r in rows], [self.a])


class CareApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_api_v2 import ServerCopy
        cls.server = ServerCopy({"FD_DEV_TOOLS": "1"})

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def test_endpoints(self):
        from tests.test_auth_api import PW, Browser
        a = Browser(self.server)
        status, _, data = a.call("POST", "/api/v2/auth/signup", {"name": "기록에이", "phone": "010-5102-4000", "password": PW},
                                 headers={"X-Forwarded-For": "198.51.100.202", "X-Forwarded-Proto": "https"})
        self.assertEqual(status, 200, data)
        me = data["me_id"]
        a.call("POST", "/api/v2/groups")
        a.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})
        home = a.state()["state"]["homes"][0]["id"]
        self.assertEqual(a.call("POST", "/api/v2/dev/falls", {"homeId": home})[0], 200)
        iid = a.state()["state"]["incidents"][0]["id"]
        self.assertEqual(a.call("POST", f"/api/v2/incidents/{iid}/call119/pressed")[0], 200)
        status, _, data = a.call("POST", f"/api/v2/incidents/{iid}/call119/prompt", {"choice": "skip"})
        self.assertEqual(status, 409, data)   # 사고가 끝나기 전에는 묻지 않음
        a.call("POST", f"/api/v2/incidents/{iid}/self-ok")
        for n in range(12):   # 부상 질문을 위험 없이 마쳐 사고를 닫음
            inc = a.state()["state"]["incidents"][0]
            if inc["status"] == "closed":
                break
            item = inc["injury"]["next"]
            a.call("POST", f"/api/v2/incidents/{iid}/answers",
                   {"item": item, "answer": "none" if item == "pain" else "yes" if item == "getup" else "no", "uid": f"care-api-{n:04d}"})
        inc = a.state()["state"]["incidents"][0]
        self.assertEqual((inc["status"], inc["call119Prompt"]), ("closed", True))
        status, _, data = a.call("POST", f"/api/v2/incidents/{iid}/call119/prompt",
                                 {"choice": "called", "details": {"ambulance": "no", "note": "상담만 받음"}})
        self.assertEqual(status, 200, data)
        inc = data["state"]["incidents"][0]
        self.assertEqual((inc["call119Prompt"], inc["calls119"][0]["called"], inc["calls119"][0]["note"]), (False, "yes", "상담만 받음"))
        status, _, data = a.call("POST", f"/api/v2/incidents/{iid}/care",
                                 {"subjectId": me, "status": "done", "place": "clinic", "tests": ["xray"], "clinicianNote": "타박상"})
        self.assertEqual(status, 200, data)
        cid = data["state"]["incidents"][0]["care"][0]["id"]
        status, _, data = a.call("PUT", f"/api/v2/care/{cid}", {"status": "done", "place": "hospital"})
        self.assertEqual((status, data["state"]["incidents"][0]["care"][0]["place"]), (200, "hospital"))
        self.assertEqual(a.call("POST", "/api/v2/me/consents", {"kind": "care_share", "granted": True})[0], 200)
        self.assertEqual(a.call("DELETE", f"/api/v2/care/{cid}")[0], 200)
        self.assertEqual(a.state()["state"]["incidents"][0]["care"], [])
        self.assertEqual(a.call("POST", f"/api/v2/incidents/{iid}/care", {"subjectId": me, "status": "x" * 50})[0], 400)


if __name__ == "__main__":
    unittest.main()
