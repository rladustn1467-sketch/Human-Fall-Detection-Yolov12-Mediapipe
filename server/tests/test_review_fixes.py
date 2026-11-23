"""Problems found in the 2026-11-23 code review of steps 1-8, each pinned by a test.

- A help request is never closed by the injury questions or the 10-minute expiry, and '괜찮아요' during help keeps
  the simulated-report countdown (a warning is not overridden by 'fine'); help after '괜찮아요' restarts the countdown.
- The 'head impact + bleeding medicine' follow-up reason is used only with the person's 'share' consent (no leak).
- A follow-up with pain that has nothing to compare with is not 'recovered'.
- A partial edit of a 119 call record keeps the other fields.
- Leaving the group ends that person's active follow-up tracking.
- Impossible dates (2026-02-31) are refused.
"""
import accounts
import care
import followups
import incidents
import injury
import manual_falls
import medications
from tests.test_incidents import S, T, IncidentTestBase
from tests.test_followups import OK, FollowupTest

H = followups.H


class HelpIsNotClosedTest(IncidentTestBase):
    n = 0

    def ans(self, iid, item, value, at):
        HelpIsNotClosedTest.n += 1
        return injury.answer(self.conn, self.a, iid, item, value, f"rv{HelpIsNotClosedTest.n:06d}x", now=at)

    def test_help_after_ok_is_not_closed_at_ten_minutes(self):
        iid = self.fall()
        incidents.self_ok(self.conn, self.a, iid, now=T + 5 * S)
        self.assertIsNone(self.inc(iid)["auto_report_at"])
        incidents.self_help(self.conn, self.a, iid, now=T + 8 * 60 * S)
        inc = self.inc(iid)
        self.assertEqual((inc["status"], inc["auto_report_at"]), ("help", T + 8 * 60 * S + incidents.AUTO_REPORT_MS))   # 다시 시작
        incidents.tick(self.conn, T + 10 * 60 * S + 6 * S)   # 괜찮아요(5초) + 10분이 지난 뒤
        self.assertEqual(self.inc(iid)["status"], "help")   # 10분 미완료로 닫지 않음
        incidents.tick(self.conn, T + 8 * 60 * S + incidents.AUTO_REPORT_MS)
        self.assertEqual(self.inc(iid)["status"], "reported")   # 모의 신고 시간은 그대로 감

    def test_ok_after_warning_answer_keeps_countdown(self):
        iid = self.fall()
        incidents.self_help(self.conn, self.a, iid, now=T + 5 * S)
        self.ans(iid, "breath", "yes", T + 6 * S)   # 위험 답
        before = self.inc(iid)["auto_report_at"]
        incidents.self_ok(self.conn, self.a, iid, now=T + 20 * S)
        inc = self.inc(iid)
        self.assertEqual((inc["status"], inc["auto_report_at"]), ("help", before))

    def test_answers_after_help_do_not_close(self):
        iid = self.fall()
        incidents.self_help(self.conn, self.a, iid, now=T + 5 * S)
        for k, item in enumerate(injury.CORE):
            self.ans(iid, item, "no", T + (6 + k) * S)
        self.ans(iid, "pain", "none", T + 20 * S)
        self.ans(iid, "getup", "yes", T + 21 * S)
        inc = self.inc(iid)
        self.assertEqual(inc["status"], "help")   # 가족이 처리할 때까지 열려 있음
        self.assertEqual(injury.summary(self.conn, iid)["state"], "done")

    def test_ok_and_answers_without_help_still_close(self):
        iid = self.fall()
        incidents.self_ok(self.conn, self.a, iid, now=T + 5 * S)
        for k, item in enumerate(injury.CORE):
            self.ans(iid, item, "no", T + (6 + k) * S)
        self.ans(iid, "pain", "none", T + 20 * S)
        self.ans(iid, "getup", "yes", T + 21 * S)
        self.assertEqual(self.inc(iid)["status"], "closed")   # 원래 동작은 그대로


class FollowupFixTest(FollowupTest):
    def test_bleeding_med_reason_only_with_share_consent(self):
        medications.set_consent(self.conn, self.a, "store", True, now=1)
        self.conn.execute("INSERT INTO user_medications (user_id, pos, text, ingredients, created_at) VALUES (?, 0, '와파린', '[\"warfarin\"]', 1)", (self.a,))
        self.conn.execute("UPDATE users SET meds_entered_at = 1 WHERE id = ?", (self.a,))
        iid = self.ended()
        self.due(iid, 24)
        r = self.submit(iid, 24, dict(OK, head="yes") if self.check(iid, 24)["questions"]["askHead"] else dict(OK))
        self.assertNotIn("head_bleeding_med", r["reasons"])   # 머리 답이 없어도, 동의가 없으면 이유가 생기지 않음

    def test_uncompared_pain_is_not_recovered(self):
        iid = self.ended()
        for p in (24, 48):
            self.due(iid, p)
            self.submit(iid, p, OK)
        self.due(iid, 72)
        self.submit(iid, 72, dict(OK, pain="hip_leg:little"))
        self.assertEqual(self.view(self.a, iid)["endReason"], "symptoms_left")

    def test_leaving_ends_tracking(self):
        iid = self.ended()
        self.conn.execute("UPDATE incident_tracking SET subject_id = ? WHERE incident_id = ?", (self.d, iid))
        accounts.leave_group(self.conn, self.d)
        tr = self.view(self.a, iid)
        self.assertEqual((tr["state"], tr["endReason"]), ("ended", "unconfirmed"))


class SmallFixTest(IncidentTestBase):
    def test_partial_call_edit_keeps_fields(self):
        iid = self.fall()
        care.add_call(self.conn, self.b, iid, {"called": "yes", "hospital": "한빛병원", "note": "메모"}, now=T + H)
        rid = self.view(self.b, iid)["calls119"][0]["id"]
        care.update_call(self.conn, self.b, rid, {"ambulance": "yes"}, now=T + 2 * H)
        c = self.view(self.b, iid)["calls119"][0]
        self.assertEqual((c["called"], c["hospital"], c["note"], c["ambulance"]), ("yes", "한빛병원", "메모", "yes"))

    def test_impossible_dates_refused(self):
        self.assertAccountError(400, manual_falls.add, self.conn, self.b, {"subjectId": self.a, "kind": "fall", "date": "2026-02-31"})
        self.assertIsNone(followups.real_date("2026-99-99"))
        self.assertEqual(str(followups.real_date("2024-02-29")), "2024-02-29")
