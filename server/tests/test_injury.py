"""injury.py: questions right after a fall (2-1단계) on a temporary database, plus the answers endpoint over HTTP.

Rules checked: '괜찮아요' does not close the incident; the 60-second family alert does not go out after it; a warning
answer stops the questions and raises 'help' (family alert, 180-second simulated report); finishing without a warning
closes the incident; 10 minutes after '괜찮아요' an unfinished check closes as 미완료; '모르겠어요' about the head counts
as a warning; retried answers are saved once; another group cannot answer.

Run from the project folder with the server venv:
  server\\venv\\Scripts\\python.exe -m unittest discover -s server/tests -t server
"""
import unittest

import incidents
import injury
from tests.test_incidents import S, T, IncidentTestBase


class InjuryTest(IncidentTestBase):
    n = 0

    def ans(self, iid, item, value, at, user=None):
        InjuryTest.n += 1
        return injury.answer(self.conn, user or self.a, iid, item, value, f"uid{InjuryTest.n:06d}x", now=at)

    def started(self):
        iid = self.fall()
        incidents.self_ok(self.conn, self.a, iid, now=T + 10 * S)
        return iid

    def test_order_and_finish_closes(self):
        iid = self.started()
        order = []
        for k, item in enumerate(injury.CORE):
            order.append(injury.summary(self.conn, iid)["next"])
            self.ans(iid, item, "no", T + (11 + k) * S)
        self.assertEqual(order, injury.CORE)
        self.assertEqual(injury.summary(self.conn, iid)["next"], "pain")
        self.ans(iid, "pain", "hip_leg:little", T + 20 * S)
        self.assertEqual(injury.summary(self.conn, iid)["next"], "getup")   # 1~6-2가 모두 '아니요'
        r = self.ans(iid, "getup", "yes", T + 21 * S)
        self.assertTrue(r["done"])
        inc = self.inc(iid)
        self.assertEqual((inc["status"], inc["result"]), ("closed", "self"))
        v = self.view(self.a, iid)
        self.assertEqual((v["injury"]["state"], v["injury"]["answers"]["pain"]["answer"], v["injury"]["unconfirmed"]),
                         ("done", "hip_leg:little", []))
        self.assertEqual(self.kinds(self.b), ["quiet_closed"])  # 2026-12-04 의도한 변경 (UX 점검 필4·필5): 가족 알림 전에 끝나도 요약 알림

    def test_getup_skipped_when_dizzy(self):
        iid = self.started()
        for item in injury.CORE:
            self.ans(iid, item, "yes" if item == "dizzy" else "no", T + 11 * S)
        self.ans(iid, "pain", "none", T + 12 * S)
        self.assertEqual(self.inc(iid)["status"], "closed")   # 어지러우면 '혼자 일어날 수 있는지'는 묻지 않음

    def test_red_answer_stops_and_alerts_family(self):
        iid = self.started()
        self.ans(iid, "breath", "no", T + 11 * S)
        r = self.ans(iid, "head", "yes", T + 12 * S)
        self.assertTrue(r["red"])
        inc = self.inc(iid)
        self.assertEqual((inc["status"], inc["family_notified_at"], inc["auto_report_at"]),
                         ("help", T + 12 * S, T + 12 * S + incidents.AUTO_REPORT_MS))
        self.assertIn("injury_red", self.kinds(self.b))
        s = injury.summary(self.conn, iid)
        self.assertEqual((s["state"], s["red"], s["next"]), ("red_flag", ["head"], None))
        self.assertIn("spine", s["unconfirmed"])   # 멈춘 뒤 남은 질문은 '확인 안 됨'
        self.assertAccountError(409, self.ans, iid, "spine", "no", T + 13 * S)
        incidents.tick(self.conn, T + 12 * S + incidents.AUTO_REPORT_MS)
        self.assertEqual(self.inc(iid)["status"], "reported")   # 180초 모의 신고는 그대로

    def test_unknown_head_is_red(self):
        iid = self.started()
        self.ans(iid, "breath", "no", T + 11 * S)
        self.assertTrue(self.ans(iid, "head", "unknown", T + 12 * S)["red"])

    def test_no_family_alert_after_ok_and_ten_minute_close(self):
        iid = self.started()
        self.ans(iid, "breath", "no", T + 11 * S)
        incidents.tick(self.conn, T + 60 * S)
        self.assertEqual(self.inc(iid)["status"], "detected")   # '괜찮아요' 뒤에는 60초 알림 없음
        self.assertEqual(self.kinds(self.b), [])
        incidents.tick(self.conn, T + 10 * S + incidents.INJURY_CLOSE_MS - 1)
        self.assertEqual(self.inc(iid)["status"], "detected")
        incidents.tick(self.conn, T + 10 * S + incidents.INJURY_CLOSE_MS)
        inc = self.inc(iid)
        self.assertEqual((inc["status"], inc["result"]), ("closed", "self"))
        s = injury.summary(self.conn, iid)
        self.assertEqual(s["state"], "incomplete")
        self.assertIn("head", s["unconfirmed"])   # 답하지 않은 항목은 정상으로 보지 않음

    def test_without_ok_the_60_second_alert_is_unchanged(self):
        iid = self.fall()
        incidents.tick(self.conn, T + 60 * S)
        self.assertEqual(self.inc(iid)["status"], "no_response")
        incidents.self_ok(self.conn, self.a, iid, now=T + 70 * S)   # 알림 뒤 '괜찮아요': 모의 신고 멈추고 질문
        inc = self.inc(iid)
        self.assertEqual((inc["status"], inc["auto_report_at"]), ("no_response", None))
        incidents.tick(self.conn, T + 500 * S)                       # 10분 미완료 종료 전: 모의 신고도 없음
        self.assertEqual(self.inc(iid)["status"], "no_response")
        self.ans(iid, "breath", "yes", T + 71 * S)                   # 위험 답이면 다시 도움 요청 + 180초
        inc = self.inc(iid)
        self.assertEqual((inc["status"], inc["auto_report_at"]), ("help", T + 71 * S + incidents.AUTO_REPORT_MS))

    def test_retry_once_and_own_change(self):
        iid = self.started()
        injury.answer(self.conn, self.a, iid, "breath", "no", "same-uid-1", now=T + 11 * S)
        self.assertTrue(injury.answer(self.conn, self.a, iid, "breath", "no", "same-uid-1", now=T + 12 * S)["duplicate"])
        self.assertEqual(self.count("incident_answers"), 1)
        self.ans(iid, "breath", "unknown", T + 13 * S)   # 같은 사람이 답을 바꿈 (되돌리기)
        self.assertEqual(injury.summary(self.conn, iid)["answers"]["breath"]["answer"], "unknown")
        self.assertEqual(self.count("incident_answers"), 1)

    def test_who_may_answer_and_input(self):
        iid = self.started()
        self.assertAccountError(403, self.ans, iid, "breath", "no", T + 11 * S, self.b)   # 가족은 이 단계에서 답하지 않음
        self.assertAccountError(404, self.ans, iid, "breath", "no", T + 11 * S, self.c)   # 다른 그룹
        self.assertAccountError(400, self.ans, iid, "nope", "no", T + 11 * S)
        self.assertAccountError(400, self.ans, iid, "breath", "maybe", T + 11 * S)
        self.assertAccountError(400, self.ans, iid, "pain", "knee:much", T + 11 * S)
        self.assertAccountError(400, injury.answer, self.conn, self.a, iid, "breath", "no", "bad uid!", T + 11 * S)

    def test_help_first_then_questions(self):
        iid = self.fall()
        incidents.self_help(self.conn, self.a, iid, now=T + 5 * S)
        self.ans(iid, "breath", "no", T + 6 * S)   # 도움 요청 뒤에도 답할 수 있고, 가족 화면에 보임
        self.assertEqual(self.view(self.b, iid)["injury"]["answers"]["breath"]["answer"], "no")


class DetectorPhoneTest(IncidentTestBase):
    """2-2단계: 감지 폰이 보낸 낙상은 그 폰에서 바로 질문. 본인 폰 '괜찮아요'면 감지 폰 질문 종료."""

    def device_fall(self, at=T):
        self.dev = {"id": "dev_test", "home_id": self.home}
        return incidents.create(self.conn, self.home, "거실", "device", now=at, detected_at=at)[0]

    def test_detector_asks_first_and_own_phone_after_30_seconds(self):
        iid = self.device_fall()
        st = injury.device_state(self.conn, self.dev, iid)
        self.assertEqual((st["ask"], st["next"]), (True, "breath"))
        s = injury.summary(self.conn, iid)
        self.assertEqual((s["startedBy"], s["ownPhoneAt"]), ("device", T + injury.OWN_PHONE_FALLBACK_MS))
        injury.device_answer(self.conn, self.dev, iid, "breath", "no", "dev-uid-0001", now=T + 5 * S)
        s = injury.summary(self.conn, iid)
        self.assertIsNone(s["ownPhoneAt"])                       # 감지 폰에서 답하고 있으면 본인 폰으로 넘기지 않음
        self.assertEqual(s["answers"]["breath"]["on"], "detector_phone")
        self.assertEqual(injury.device_state(self.conn, self.dev, iid)["next"], "head")

    def test_own_phone_ok_stops_detector_and_continues(self):
        iid = self.device_fall()
        injury.device_answer(self.conn, self.dev, iid, "breath", "no", "dev-uid-0002", now=T + 5 * S)
        incidents.self_ok(self.conn, self.a, iid, now=T + 10 * S)
        st = injury.device_state(self.conn, self.dev, iid)
        self.assertEqual((st["stop"], st["reason"]), (True, "own_phone"))
        self.assertAccountError(409, injury.device_answer, self.conn, self.dev, iid, "head", "no", "dev-uid-0003", 0, T + 11 * S)
        self.assertEqual(self.inc(iid)["status"], "detected")    # '괜찮아요'만으로 닫지 않음
        self.assertEqual(injury.summary(self.conn, iid)["next"], "head")   # 본인 폰에서 이어서 (답한 항목은 건너뜀)

    def test_detector_red_and_conflict(self):
        iid = self.device_fall()
        incidents.self_ok(self.conn, self.a, iid, now=T + 3 * S)
        injury.answer(self.conn, self.a, iid, "breath", "no", "own-uid-0001", now=T + 4 * S)
        # 감지 폰이 오프라인이었다가 늦게 보낸 위험 답: '괜찮아요' 뒤라 감지 폰 답은 받지 않음 (본인 폰이 우선)
        self.assertAccountError(409, injury.device_answer, self.conn, self.dev, iid, "breath", "yes", "dev-uid-0004", 2000, T + 6 * S)
        # '괜찮아요' 전에 답했는데 늦게 도착한 위험 답은 받음 (안전 쪽 우선, 다른 기기 답으로 함께 기록)
        r = injury.device_answer(self.conn, self.dev, iid, "breath", "yes", "dev-uid-0008", 4000, T + 6 * S)
        self.assertTrue(r["red"])
        self.assertEqual(injury.summary(self.conn, iid)["conflicts"][0]["on"], "detector_phone")

    def test_detector_red_raises_help(self):
        iid = self.device_fall()
        r = injury.device_answer(self.conn, self.dev, iid, "breath", "yes", "dev-uid-0005", now=T + 5 * S)
        self.assertTrue(r["red"])
        self.assertEqual(self.inc(iid)["status"], "help")
        self.assertIn("injury_red", self.kinds(self.b))
        self.assertEqual(injury.device_state(self.conn, self.dev, iid)["reason"], "red")

    def test_conflicting_red_from_other_device_kept(self):
        iid = self.device_fall()
        injury.answer(self.conn, self.a, iid, "breath", "no", "own-uid-0002", now=T + 4 * S)   # 본인 폰 (괜찮아요 없이)
        r = injury.device_answer(self.conn, self.dev, iid, "breath", "yes", "dev-uid-0006", now=T + 5 * S)
        self.assertTrue(r["red"])                                 # 안전 쪽 우선: 늦은 위험 답도 반영
        s = injury.summary(self.conn, iid)
        self.assertEqual((s["answers"]["breath"]["answer"], s["conflicts"][0]["answer"]), ("no", "yes"))

    def test_other_home_device_and_offline_time(self):
        iid = self.device_fall()
        other = {"id": "dev_other", "home_id": self.home_c}
        self.assertAccountError(404, injury.device_state, self.conn, other, iid)
        injury.device_answer(self.conn, self.dev, iid, "breath", "no", "dev-uid-0007", 3000, T + 20 * S)
        self.assertEqual(injury.summary(self.conn, iid)["answers"]["breath"]["at"], T + 17 * S)   # 실제로 답한 시각

    def test_closing_marks_unfinished_as_incomplete(self):
        iid = self.device_fall()
        incidents.tick(self.conn, T + 60 * S)
        incidents.take_over(self.conn, self.b, iid, now=T + 70 * S)
        incidents.close_checked(self.conn, self.b, iid, now=T + 80 * S)
        self.assertEqual(injury.summary(self.conn, iid)["state"], "incomplete")
        self.assertEqual(injury.device_state(self.conn, self.dev, iid)["reason"], "closed")

    def test_help_from_detector_phone(self):
        # 6단계: 감지 폰의 '도와 주세요' 버튼 또는 음성 '도와줘' → 도움 요청처럼 가족에게 알림 (119 연락 없음)
        iid = self.device_fall()
        injury.device_help(self.conn, self.dev, iid, now=T + 8 * S)
        inc = self.inc(iid)
        self.assertEqual((inc["status"], inc["auto_report_at"]), ("help", T + 8 * S + incidents.AUTO_REPORT_MS))
        self.assertIn("device_help", self.kinds(self.b))
        self.assertIn("감지 폰에서 도움을 요청해", " ".join(l["text"] for l in self.view(self.b, iid)["log"]))
        self.assertAccountError(404, injury.device_help, self.conn, {"id": "x", "home_id": self.home_c}, iid, now=T + 9 * S)
        incidents.take_over(self.conn, self.b, iid, now=T + 20 * S)
        incidents.close_checked(self.conn, self.b, iid, now=T + 30 * S)
        self.assertAccountError(409, injury.device_help, self.conn, self.dev, iid, now=T + 40 * S)


class InjuryApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_api_v2 import ServerCopy
        cls.server = ServerCopy({"FD_DEV_TOOLS": "1"})

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def test_answer_endpoint(self):
        from tests.test_auth_api import PW, Browser
        a = Browser(self.server)
        status, _, data = a.call("POST", "/api/v2/auth/signup", {"name": "질문에이", "phone": "010-5101-4000", "password": PW},
                                 headers={"X-Forwarded-For": "198.51.100.201", "X-Forwarded-Proto": "https"})
        self.assertEqual(status, 200, data)
        a.call("POST", "/api/v2/groups")
        a.call("POST", "/api/v2/me/setup", {"info": {}, "home": {"mode": "new", "address": ""}})
        home = a.state()["state"]["homes"][0]["id"]
        self.assertEqual(a.call("POST", "/api/v2/dev/falls", {"homeId": home})[0], 200)
        iid = a.state()["state"]["incidents"][0]["id"]
        self.assertEqual(a.call("POST", f"/api/v2/incidents/{iid}/self-ok")[0], 200)
        status, _, data = a.call("POST", f"/api/v2/incidents/{iid}/answers", {"item": "breath", "answer": "no", "uid": "api-uid-0001"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["injury"], {"red": False, "done": False, "duplicate": False})
        inc = data["state"]["incidents"][0]
        self.assertEqual((inc["status"], inc["injury"]["next"]), ("detected", "head"))
        status, _, data = a.call("POST", f"/api/v2/incidents/{iid}/answers", {"item": "head", "answer": "yes", "uid": "api-uid-0002"})
        self.assertEqual((status, data["injury"]["red"], data["state"]["incidents"][0]["status"]), (200, True, "help"))


if __name__ == "__main__":
    unittest.main()
