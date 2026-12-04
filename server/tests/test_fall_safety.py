"""낙상 알림 안전장치 (UX 점검 2026-12-04): 필4 가족 모르게 끝나지 않기, 필5 오래 끝나지 않은 확인, 권1 잘못 감지됐어요.

Rules checked: a fall closed by the person before the family alert still tells the family (in-app summary + a
normal-priority push), and an unfinished injury check says so; 15 minutes after a member took over without ending it
the others are told once and one of them can take over; '잘못 감지됐어요' ends the incident for the person or the
family, is recorded, schedules no follow-up check, tells the others, and is refused while another member is checking
(until 15 minutes passed); nothing contacts 119.
"""
import incidents
import push
from tests.test_incidents import IncidentTestBase, S, T, finish_injury_questions

MIN = 60 * S


class QuietCloseTest(IncidentTestBase):
    def test_family_hears_when_person_said_ok_before_alert(self):
        iid = self.fall()
        incidents.self_ok(self.conn, self.a, iid, now=T + 20 * S)
        finish_injury_questions(self.conn, self.a, iid, T + 40 * S)
        self.assertEqual(self.inc(iid)["status"], "closed")
        for user in (self.b, self.d):
            self.assertEqual(self.kinds(user), ["quiet_closed"])
        text = [n["text"] for n in self.state(self.b)["notifs"] if n["kind"] == "quiet_closed"][0]
        self.assertIn("괜찮다고 답했어요", text)
        self.assertIn("안부를 여쭤 보세요", text)
        rows = self.conn.execute("SELECT user_id FROM push_deliveries WHERE kind = 'fall_summary'").fetchall()
        self.assertEqual(sorted(r[0] for r in rows), sorted([self.b, self.d]))
        self.assertEqual(self.kinds(self.c), [])                                   # 다른 그룹
        msg = push.message("tok", iid, kind="fall_summary")["message"]["android"]["notification"]
        self.assertEqual((msg["channel_id"], msg["notification_priority"]), ("daily_notice", "PRIORITY_DEFAULT"))

    def test_unfinished_questions_say_so(self):
        iid = self.fall()
        incidents.self_ok(self.conn, self.a, iid, now=T + 20 * S)
        incidents.tick(self.conn, T + 20 * S + incidents.INJURY_CLOSE_MS)          # 10분 동안 답하지 않음
        self.assertEqual(self.kinds(self.b), ["quiet_incomplete"])
        text = [n["text"] for n in self.state(self.b)["notifs"] if n["kind"] == "quiet_incomplete"][0]
        self.assertIn("끝까지 답하지 않았어요", text)

    def test_after_family_alert_no_duplicate_summary(self):
        iid = self.fall()
        incidents.tick(self.conn, T + 60 * S)
        incidents.self_ok(self.conn, self.a, iid, now=T + 70 * S)
        finish_injury_questions(self.conn, self.a, iid, T + 80 * S)
        self.assertNotIn("quiet_closed", self.kinds(self.b))                       # 이미 알았으니 기존 알림만
        self.assertIn("injury_done", self.kinds(self.b))


class StaleCheckingTest(IncidentTestBase):
    def take(self):
        iid = self.fall()
        incidents.tick(self.conn, T + 60 * S)
        incidents.take_over(self.conn, self.b, iid, now=T + 70 * S)
        return iid

    def test_others_hear_once_and_can_take_over(self):
        iid = self.take()
        self.assertAccountError(409, incidents.take_over, self.conn, self.d, iid, now=T + 70 * S + 14 * MIN)
        incidents.tick(self.conn, T + 70 * S + 15 * MIN - 1)
        self.assertNotIn("checking_stale", self.kinds(self.d))
        incidents.tick(self.conn, T + 70 * S + 15 * MIN)
        incidents.tick(self.conn, T + 70 * S + 16 * MIN)
        self.assertEqual(self.kinds(self.d).count("checking_stale"), 1)            # 한 번만
        self.assertNotIn("checking_stale", self.kinds(self.b))                     # 맡은 사람은 30분 알림을 따로 받음
        incidents.take_over(self.conn, self.d, iid, now=T + 70 * S + 17 * MIN)
        inc = self.inc(iid)
        self.assertEqual((inc["status"], inc["checked_by"]), ("checking", self.d))
        self.assertIn("retaken", self.kinds(self.b))
        self.assertIn("대신 확인을 맡았어요", self.view(self.b, iid)["log"][-1]["text"])
        incidents.close_checked(self.conn, self.d, iid, now=T + 70 * S + 18 * MIN)
        self.assertEqual(self.inc(iid)["status"], "closed")

    def test_same_member_pressing_again_is_harmless(self):
        iid = self.take()
        incidents.take_over(self.conn, self.b, iid, now=T + 80 * S)
        self.assertEqual(self.inc(iid)["checked_at"], T + 70 * S)


class FalseAlarmTest(IncidentTestBase):
    def test_person_ends_it_before_the_alert(self):
        iid = self.fall()
        incidents.false_alarm(self.conn, self.a, iid, now=T + 10 * S)
        v = self.view(self.b, iid)
        self.assertEqual((v["status"], v["result"], v["falseAlarm"], v["falseAlarmBy"]), ("closed", "self", True, self.a))
        self.assertIn("잘못 감지된 알림이라고 끝냈어요", v["log"][-1]["text"])
        self.assertEqual(self.kinds(self.b), ["false_alarm"])
        incidents.tick(self.conn, T + 999 * S)
        self.assertEqual(self.inc(iid)["status"], "closed")                        # 60초 알림·모의 신고 없음
        self.assertIsNone(self.conn.execute("SELECT 1 FROM incident_tracking WHERE incident_id = ?", (iid,)).fetchone())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM push_deliveries WHERE kind = 'false_alarm'").fetchone()[0], 0)

    def test_family_ends_it_after_the_alert(self):
        iid = self.fall()
        incidents.tick(self.conn, T + 60 * S)
        incidents.false_alarm(self.conn, self.b, iid, now=T + 90 * S)
        v = self.view(self.d, iid)
        self.assertEqual((v["status"], v["result"], v["falseAlarm"]), ("closed", "family", True))
        rows = sorted(r[0] for r in self.conn.execute("SELECT user_id FROM push_deliveries WHERE kind = 'false_alarm'"))
        self.assertEqual(rows, [self.d])                                           # 알림을 받았던 다른 가족에게
        self.assertAccountError(409, incidents.false_alarm, self.conn, self.d, iid, now=T + 91 * S)   # 이미 끝남
        self.assertAccountError(404, incidents.false_alarm, self.conn, self.c, iid)                   # 다른 그룹

    def test_only_the_checker_while_checking(self):
        iid = self.fall()
        incidents.tick(self.conn, T + 60 * S)
        incidents.take_over(self.conn, self.b, iid, now=T + 70 * S)
        self.assertAccountError(409, incidents.false_alarm, self.conn, self.d, iid, now=T + 80 * S)
        incidents.false_alarm(self.conn, self.b, iid, now=T + 90 * S)
        self.assertEqual(self.inc(iid)["false_alarm_by"], self.b)
        self.assertIsNone(self.inc(iid)["report_kind"])                           # 119 기록 없음
