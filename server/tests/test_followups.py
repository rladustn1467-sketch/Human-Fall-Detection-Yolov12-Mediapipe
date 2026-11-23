"""followups.py: checks 24/48/72 hours after a fall (5-1단계) on a temporary database.

Rules checked: every ended incident is tracked; times count from detection and night times move to 08:00 (Korea);
due -> the person is told, 1 h -> told again, 2 h -> the family is told, next check -> 'missed'; a danger sign gives
'now' and tells the family; worse / a new pain site / a first 'much' give 'today'; the comparison uses the answers right
after the fall at 24 h and the previous check later; 72 h with the same pain adds one extra check; endings: recovered,
symptoms left, unconfirmed, 다 나았어요, 넘어지지 않았어요; a family member can answer (family_phone); the same answer
sent twice is saved once; another group cannot see or answer. Nothing contacts 119.
"""
from datetime import datetime, timezone, timedelta

import followups
import incidents
import injury
from tests.test_incidents import S, T, IncidentTestBase

H = followups.H
KST = timezone(timedelta(hours=9))
# 7단계에서 24시간 확인에 '혼자 일어나기까지 1시간 넘게 걸렸나요?'가 더해짐 (의도된 변경): 기본 답에 넣음 (다른 확인에서는 쓰지 않음)
OK = {"redFlags": [], "pain": "none", "daily": "yes", "care": "not_yet", "longLie": "no"}


class FollowupTest(IncidentTestBase):
    n = 0

    def ended(self, at=T, pain=None):
        """A fall the person answered right after (optionally with pain), then closed by the family."""
        iid = self.fall(at=at)
        incidents.self_ok(self.conn, self.a, iid, now=at + 5 * S)
        for k, item in enumerate(injury.CORE):
            self.answer0(iid, item, "no", at + (6 + k) * S)
        if pain:
            self.answer0(iid, "pain", pain, at + 20 * S)
        if self.inc(iid)["status"] not in ("closed", "reported"):
            incidents.tick(self.conn, at + 11 * 60 * S)   # 질문을 다 마치지 않았으면 10분 뒤 '미완료'로 닫힘
        return iid

    def answer0(self, iid, item, value, at):
        FollowupTest.n += 1
        injury.answer(self.conn, self.a, iid, item, value, f"u0{FollowupTest.n:06d}x", now=at)

    def view(self, user, iid):
        return super().view(user, iid)["tracking"]

    def check(self, iid, phase):
        return next(c for c in self.view(self.a, iid)["checks"] if c["phase"] == phase)

    def submit(self, iid, phase, answers, user=None, at=None, subject=None, uid=None):
        FollowupTest.n += 1
        c = self.check(iid, phase)
        return followups.answer(self.conn, user or self.a, c["id"], answers, uid or f"fu{FollowupTest.n:08d}", subject,
                                now=at or c["dueAt"] + 60 * S)

    def due(self, iid, phase):
        c = self.check(iid, phase)
        followups.tick(self.conn, c["dueAt"])
        return c

    def test_scheduled_from_detection_and_night_moves_to_8(self):
        iid = self.ended()
        tr = self.view(self.b, iid)
        self.assertEqual((tr["state"], tr["subjectId"]), ("active", self.a))
        self.assertEqual([c["dueAt"] for c in tr["checks"]], [T + 24 * H, T + 48 * H, T + 72 * H])   # T = 17:00 KST
        night = int(datetime(2027, 1, 20, 23, 30, tzinfo=KST).timestamp() * 1000)
        self.assertEqual(datetime.fromtimestamp(followups.daytime(night) / 1000, KST).strftime("%m-%d %H:%M"), "01-21 08:00")
        early = int(datetime(2027, 1, 20, 3, 0, tzinfo=KST).timestamp() * 1000)
        self.assertEqual(datetime.fromtimestamp(followups.daytime(early) / 1000, KST).strftime("%m-%d %H:%M"), "01-20 08:00")

    def test_due_reminder_family_and_missed(self):
        iid = self.ended()
        self.due(iid, 24)
        self.assertIn("followup_due", self.kinds(self.a))
        self.assertNotIn("followup_due", self.kinds(self.b))
        followups.tick(self.conn, T + 25 * H)
        self.assertIn("followup_reminder", self.kinds(self.a))
        self.assertNotIn("followup_missed", self.kinds(self.b))
        followups.tick(self.conn, T + 26 * H)
        self.assertIn("followup_missed", self.kinds(self.b))
        self.assertIn("followup_missed", self.kinds(self.d))
        followups.tick(self.conn, T + 48 * H)
        self.assertEqual(self.check(iid, 24)["status"], "missed")
        self.assertEqual(self.check(iid, 48)["status"], "due")

    def test_danger_sign_now_and_family_told(self):
        iid = self.ended()
        self.due(iid, 24)
        r = self.submit(iid, 24, dict(OK, redFlags=["headache_worse"]))
        self.assertEqual(r["result"], "now")
        self.assertIn("followup_now", self.kinds(self.b))
        self.assertEqual(self.check(iid, 24)["answers"]["rf_headache_worse"], "yes")

    def test_compare_with_fall_then_previous_and_extension(self):
        iid = self.ended(pain="hip_leg:much")
        self.due(iid, 24)
        q = self.check(iid, 24)["questions"]
        self.assertEqual((q["compare"], q["compareWith"]), ([{"site": "hip_leg", "level": "much"}], "fall"))
        r = self.submit(iid, 24, dict(OK, pain="hip_leg:much,arm:little", compare={"hip_leg": "same"}))
        self.assertEqual((r["result"], r["reasons"]), ("today", ["new_site"]))   # 새로 아픈 곳 (팔)
        self.due(iid, 48)
        q = self.check(iid, 48)["questions"]
        self.assertEqual(({c["site"] for c in q["compare"]}, q["compareWith"]), ({"hip_leg", "arm"}, "previous"))
        r = self.submit(iid, 48, dict(OK, pain="hip_leg:much", compare={"hip_leg": "worse", "arm": "better"}))
        self.assertEqual(r["reasons"], ["worse"])
        self.due(iid, 72)
        r = self.submit(iid, 72, dict(OK, pain="hip_leg:little", compare={"hip_leg": "same"}))
        self.assertEqual(r["reasons"], ["not_better"])        # 72시간에도 그대로, 진료 안 받음
        tr = self.view(self.a, iid)
        self.assertEqual([c["phase"] for c in tr["checks"]], [24, 48, 72, 99])   # 한 번만 연장
        self.due(iid, 99)
        self.submit(iid, 99, dict(OK, pain="none", compare={"hip_leg": "better"}, care="clinic"))
        self.assertEqual((self.view(self.a, iid)["state"], self.view(self.a, iid)["endReason"]), ("ended", "recovered"))

    def test_recovered_and_unconfirmed(self):
        iid = self.ended()
        for p in (24, 48, 72):
            self.due(iid, p)
            self.assertEqual(self.submit(iid, p, OK)["result"], "ok")
        tr = self.view(self.a, iid)
        self.assertEqual((tr["state"], tr["endReason"]), ("ended", "recovered"))
        iid2 = self.ended(at=T + 100 * H)
        self.due(iid2, 24)
        followups.tick(self.conn, T + 100 * H + 200 * H)   # 끝까지 답 없음
        self.assertEqual(self.view(self.a, iid2)["endReason"], "unconfirmed")

    def test_first_much_without_baseline_and_unknown_head_asked(self):
        iid = self.fall()
        incidents.tick(self.conn, T + 61 * S)
        incidents.take_over(self.conn, self.b, iid, now=T + 70 * S)
        incidents.close_checked(self.conn, self.b, iid, now=T + 80 * S)   # 본인 답 없이 가족이 닫음
        self.due(iid, 24)
        q = self.check(iid, 24)["questions"]
        self.assertTrue(q["askHead"])                         # ③ 확인 안 된 머리 부딪힘은 다시 물음
        self.assertAccountError(400, self.submit, iid, 24, OK)
        r = self.submit(iid, 24, dict(OK, head="unknown", pain="head:much"))
        self.assertEqual(r["reasons"], ["much_first"])
        self.due(iid, 48)
        self.assertTrue(self.check(iid, 48)["questions"]["askHead"])   # '모름'이면 계속 물음

    def test_family_answers_for_the_person_once(self):
        iid = self.ended()
        self.due(iid, 24)
        r1 = self.submit(iid, 24, OK, user=self.b, uid="same-answer-1")
        r2 = self.submit(iid, 24, OK, user=self.b, uid="same-answer-1")
        self.assertEqual((r1["duplicate"], r2["duplicate"]), (False, True))
        c = self.check(iid, 24)
        self.assertEqual((c["answeredBy"], c["answeredOn"]), (self.b, "family_phone"))
        self.assertAccountError(409, self.submit, iid, 24, OK, user=self.a)
        self.assertAccountError(404, followups.answer, self.conn, self.c, c["id"], OK, "other-group-1", now=T + 25 * H)

    def test_self_end_not_a_fall_and_symptom(self):
        iid = self.ended()
        followups.symptom(self.conn, self.a, iid, now=T + 2 * H)
        self.assertIn("followup_symptom", self.kinds(self.b))
        followups.end(self.conn, self.b, iid, "not_a_fall", now=T + 3 * H)
        tr = self.view(self.a, iid)
        self.assertEqual((tr["state"], tr["endReason"], tr["endedBy"]), ("ended", "not_a_fall", self.b))
        self.assertTrue(all(c["status"] == "cancelled" for c in tr["checks"]))
        self.assertAccountError(409, followups.end, self.conn, self.a, iid, "self", now=T + 4 * H)
        self.assertAccountError(404, followups.symptom, self.conn, self.c, iid, now=T + 4 * H)
        followups.tick(self.conn, T + 30 * H)
        self.assertNotIn("followup_due", self.kinds(self.a))   # 멈춘 뒤에는 알리지 않음

    def test_long_lie_asked_once_at_24h(self):
        iid = self.ended()
        self.due(iid, 24)
        self.assertTrue(self.check(iid, 24)["questions"]["askLongLie"])
        no_answer = dict(OK)
        del no_answer["longLie"]
        self.assertAccountError(400, self.submit, iid, 24, no_answer)
        self.submit(iid, 24, dict(OK, longLie="yes"))
        self.assertEqual(self.check(iid, 24)["answers"]["long_lie"], "yes")
        self.due(iid, 48)
        self.assertFalse(self.check(iid, 48)["questions"]["askLongLie"])   # 한 번만

    def test_not_answerable_before_due_and_validation(self):
        iid = self.ended()
        self.assertAccountError(409, self.submit, iid, 24, OK, at=T + 2 * H)   # 아직 예정 전
        self.due(iid, 24)
        for bad in (dict(OK, redFlags=["ear"]), dict(OK, pain="leg:lots"), dict(OK, daily="maybe"), dict(OK, care="home")):
            with self.subTest(bad=bad):
                self.assertAccountError(400, self.submit, iid, 24, bad)


class DeviceFollowupTest(FollowupTest):
    """5-2단계: a spare detector phone in the home answers the check (no names; 'who fell' stays with the family)."""

    def setUp(self):
        super().setUp()
        import devices
        self.devices = devices
        code = devices.start_pairing(self.conn, self.a, self.home, "phone", "거실", now=T)["code"]
        self.device_id = devices.pair(self.conn, code, "10.0.0.1", now=T)["deviceId"]

    def device(self):
        return self.conn.execute("SELECT * FROM devices WHERE id = ?", (self.device_id,)).fetchone()

    def test_signal_says_when_due_and_phone_answers(self):
        iid = self.ended()
        self.assertIsNone(self.devices.heartbeat(self.conn, self.device(), True, now=T + 2 * H)["followupDue"])
        c = self.due(iid, 24)
        due = self.devices.heartbeat(self.conn, self.device(), True, now=T + 24 * H + 60 * S)["followupDue"]
        self.assertEqual(due, {"incidentId": iid, "followupId": c["id"], "phase": 24})
        st = followups.device_state(self.conn, self.device(), iid)
        self.assertTrue(st["ask"])
        self.assertNotIn("askWho", st["questions"])
        self.assertNotIn("추적에이", str(st))   # 이름 없음
        r = followups.device_answer(self.conn, self.device(), iid, c["id"], dict(OK, redFlags=["seizure"]), "device-ans-01", now=T + 24 * H + 2 * 60 * S)
        self.assertEqual((r["result"], r["duplicate"]), ("now", False))
        again = followups.device_answer(self.conn, self.device(), iid, c["id"], dict(OK), "device-ans-01", now=T + 24 * H + 3 * 60 * S)
        self.assertTrue(again["duplicate"])
        done = self.check(iid, 24)
        self.assertEqual((done["answeredOn"], done["answeredBy"]), ("detector_phone", None))
        row = self.conn.execute("SELECT device_id FROM incident_answers WHERE answer_uid = 'device-ans-01:daily'").fetchone()
        self.assertEqual(row[0], self.device_id)
        self.assertIn("followup_now", self.kinds(self.a))   # 감지 폰에서 답했으니 본인에게도 알림
        self.assertIn("followup_now", self.kinds(self.b))
        self.assertEqual(followups.device_state(self.conn, self.device(), iid)["reason"], "none")

    def test_who_unknown_stays_with_family_phones(self):
        iid = self.ended()
        self.conn.execute("UPDATE incident_tracking SET subject_id = NULL WHERE incident_id = ?", (iid,))
        c = self.due(iid, 24)
        self.assertIsNone(self.devices.heartbeat(self.conn, self.device(), True, now=T + 24 * H + 60 * S)["followupDue"])
        self.assertEqual(followups.device_state(self.conn, self.device(), iid)["reason"], "who_unknown")
        self.assertAccountError(409, followups.device_answer, self.conn, self.device(), iid, c["id"], OK, "device-ans-02", now=T + 25 * H)

    def test_other_home_and_own_phone_cannot(self):
        iid = self.ended()
        c = self.due(iid, 24)
        self.conn.execute("UPDATE devices SET self_user_id = ? WHERE id = ?", (self.a, self.device_id))   # '이 휴대폰으로 감지'
        self.assertIsNone(self.devices.heartbeat(self.conn, self.device(), True, now=T + 24 * H + 60 * S)["followupDue"])
        self.assertAccountError(404, followups.device_state, self.conn, self.device(), iid)
        self.conn.execute("UPDATE devices SET self_user_id = NULL, home_id = ? WHERE id = ?", (self.home_c, self.device_id))
        self.assertAccountError(404, followups.device_answer, self.conn, self.device(), iid, c["id"], OK, "device-ans-03", now=T + 25 * H)


class DeviceFollowupHelpTest(DeviceFollowupTest):
    """6단계: 감지 폰 확인 화면의 '도와 주세요' (버튼이나 음성 '도와줘') → 그룹 모두에게 바로 알림."""

    def test_help_on_check_screen(self):
        iid = self.ended()
        followups.device_symptom(self.conn, self.device(), iid, now=T + 30 * H)
        self.assertIn("followup_symptom", self.kinds(self.a))
        self.assertIn("followup_symptom", self.kinds(self.b))
        followups.end(self.conn, self.a, iid, "self", now=T + 31 * H)
        self.assertAccountError(409, followups.device_symptom, self.conn, self.device(), iid, now=T + 32 * H)
