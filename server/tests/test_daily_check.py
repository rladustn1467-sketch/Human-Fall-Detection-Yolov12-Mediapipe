"""daily_check.py: 하루 첫 모습 확인 (9단계) on a temporary database.

Rules checked: nothing starts before the person being watched agrees; a sighting before the deadline means no
question; no sighting → the detection phone asks (dailyAsk) and the person gets a gentle push; 30 minutes later the
family (not the person, not another group) is told once, with a normal-priority push; a later sighting, an answer on
the detection phone or own phone, or the family's "안부를 확인했어요" ends it (family told only if they were alerted);
away, a stopped detection phone and a start after the deadline skip the day; leaving the group ends the consent;
wrong input is refused; nothing ever contacts 119.
"""
from datetime import datetime, timedelta

import accounts
import daily_check
import devices
import followups
import push
from accounts import AccountError
from tests.test_device_alerts import DeviceTestBase

MIN = 60_000


def at(h, m=0, days=0):
    """A Korea time on 2027-01-15 (+days) in ms."""
    return int((datetime(2027, 1, 15, h, m, tzinfo=followups.KST) + timedelta(days=days)).timestamp() * 1000)


class DailyTestBase(DeviceTestBase):
    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM notifications")
        self.last = at(6)   # 시험 시계: 마지막으로 쓴 시각 ('오늘'을 정함)

    def turn_on(self, deadline="10:00", now=None):
        now = now or at(6)
        self.last = max(self.last, now)
        daily_check.set_settings(self.conn, self.b, self.home, True, deadline, now=now)   # 가족이 켬
        daily_check.consent(self.conn, self.a, self.home, True, now=now)                  # 본인이 동의
        self.conn.execute("DELETE FROM notifications")   # 켜고 동의할 때의 알림은 ConsentTest 에서 봄

    def beat(self, t, seen=None, camera_ok=True):
        self.last = max(self.last, t)
        return devices.heartbeat(self.conn, self.row(), camera_ok, now=t, first_seen_at=seen)

    def tick(self, t):
        self.last = max(self.last, t)
        self.beat(t)                       # 감지 폰은 1분마다 신호를 보냄 (켜져 있음)
        daily_check.tick(self.conn, now=t)

    def daily(self, user=None):
        """What the app gets for the home (state 'homes[].daily'), on the test clock."""
        visible = any(h["id"] == self.home for h in self.state(user or self.b)["homes"])
        self.assertTrue(visible)
        return daily_check.state_part(self.conn, [self.home], now=self.last)[self.home]

    def today(self):
        return self.daily()["today"]

    def kinds(self, user):
        return [r["kind"] for r in self.conn.execute("SELECT kind FROM notifications WHERE user_id = ? ORDER BY created_at", (user,))
                if r["kind"].startswith("daily")]


class ConsentTest(DailyTestBase):
    def test_nothing_starts_until_the_person_agrees(self):
        daily_check.set_settings(self.conn, self.b, self.home, True, "10:00", now=at(6))
        self.assertEqual(self.kinds(self.a), ["daily_consent"])        # 본인에게 동의를 부탁
        d = self.daily()
        self.assertEqual((d["enabled"], d["consentBy"]), (True, None))
        self.tick(at(10, 40))
        self.assertIsNone(self.today())                                # 동의 전에는 묻지도 알리지도 않음
        self.last = at(6, 1, days=1)
        daily_check.consent(self.conn, self.a, self.home, True, now=self.last)
        self.assertEqual(self.daily()["consentBy"], self.a)
        self.assertAccountError(403, daily_check.consent, self.conn, self.b, self.home, True)   # 가족은 대신 동의 못 함

    def test_person_turning_it_on_is_consent_and_can_withdraw(self):
        daily_check.set_settings(self.conn, self.a, self.home, True, "09:00", now=at(6))
        self.assertEqual((self.daily()["consentBy"], self.daily()["deadline"]), (self.a, "09:00"))
        daily_check.consent(self.conn, self.a, self.home, False, now=at(7))
        self.assertEqual((self.daily()["enabled"], self.daily()["consentBy"]), (False, None))
        self.tick(at(9, 40))
        self.assertIsNone(self.today())

    def test_leaving_the_group_ends_the_consent(self):
        self.turn_on()
        accounts.leave_group(self.conn, self.a)
        row = self.conn.execute("SELECT * FROM home_daily_check WHERE home_id = ?", (self.home,)).fetchone()
        self.assertEqual((row["enabled"], row["consent_by"]), (0, None))


class FlowTest(DailyTestBase):
    def test_seen_in_the_morning_means_nothing_happens(self):
        self.turn_on()
        r = self.beat(at(7, 12), seen=at(7, 12))
        self.assertFalse(r["dailyAsk"])
        self.tick(at(10, 0))
        self.tick(at(10, 40))
        t = self.today()
        self.assertEqual((t["state"], t["firstSeenAt"]), ("ok", at(7, 12)))
        self.assertEqual([self.kinds(u) for u in (self.a, self.b, self.d)], [[], [], []])
        self.assertEqual(self.pushes("daily_missed"), [])

    def test_not_seen_asks_first_then_tells_the_family_once(self):
        self.turn_on()
        self.tick(at(9, 59))
        self.assertIsNone(self.today())
        self.tick(at(10, 0))
        self.assertEqual(self.today()["state"], "asking")
        self.assertTrue(self.beat(at(10, 1))["dailyAsk"])               # 감지 폰이 화면·음성으로 물음
        self.assertEqual(self.pushes("daily_ask"), [self.a])             # 본인 폰에도 조용히
        self.tick(at(10, 29))
        self.assertEqual(self.today()["state"], "asking")                # 30분 기다림
        self.tick(at(10, 30))
        self.tick(at(10, 45))
        self.assertEqual(self.today()["state"], "alerted")
        for user in (self.b, self.d):
            self.assertEqual(self.kinds(user), ["daily_missed"])         # 한 번만
        self.assertEqual(self.kinds(self.a), [])                         # 본인에게는 가족 알림이 가지 않음
        self.assertEqual(self.kinds(self.c), [])                         # 다른 그룹
        self.assertEqual(self.pushes("daily_missed"), sorted([self.b, self.d]))
        texts = [n["text"] for n in self.state(self.b)["notifs"] if n["kind"] == "daily_missed"]
        self.assertIn("전화로 안부를 여쭤 보세요", texts[0])
        for word in ("119", "응급", "위험"):
            self.assertNotIn(word, texts[0] + push.PUSH_TEXT["daily_missed"])

    def test_seen_after_the_alert_tells_the_family(self):
        self.turn_on()
        self.tick(at(10, 0))
        self.tick(at(10, 30))
        self.beat(at(10, 42), seen=at(10, 42))
        t = self.today()
        self.assertEqual((t["state"], t["seenAfterAlertAt"], t["firstSeenAt"]), ("ok", at(10, 42), at(10, 42)))
        self.assertFalse(self.beat(at(10, 43))["dailyAsk"])
        self.assertEqual(self.kinds(self.b), ["daily_missed", "daily_seen"])
        text = [n["text"] for n in self.state(self.b)["notifs"] if n["kind"] == "daily_seen"][0]
        self.assertIn("10:42에 모습이 확인됐어요", text)
        self.assertEqual(self.pushes("daily_seen"), sorted([self.b, self.d]))

    def test_answer_on_the_detection_phone_before_the_alert(self):
        self.turn_on()
        self.tick(at(10, 0))
        daily_check.device_answer(self.conn, self.row(), now=at(10, 5))
        self.tick(at(10, 40))
        t = self.today()
        self.assertEqual((t["state"], t["answeredOn"]), ("ok", "detector_phone"))
        self.assertEqual(self.kinds(self.b), [])                         # 가족은 몰라도 됨
        self.assertEqual(self.pushes("daily_missed"), [])

    def test_own_phone_and_family_answers(self):
        self.turn_on()
        self.tick(at(10, 0))
        daily_check.answer(self.conn, self.a, self.home, now=at(10, 3))
        self.assertEqual(self.today()["answeredOn"], "own_phone")
        self.assertAccountError(409, daily_check.answer, self.conn, self.a, self.home, now=at(10, 4))   # 끝난 뒤
        # 다음 날: 가족이 전화로 안부를 확인함
        self.tick(at(10, 0, days=1))
        self.tick(at(10, 30, days=1))
        daily_check.answer(self.conn, self.b, self.home, now=at(10, 50, days=1))
        t = self.today()
        self.assertEqual((t["state"], t["answeredOn"], t["answeredBy"]), ("ok", "family_phone", self.b))
        self.assertEqual(self.kinds(self.d)[-1], "daily_seen")           # 다른 가족에게 알림
        self.assertNotIn("daily_seen", self.kinds(self.b))               # 확인한 사람에게는 보내지 않음
        self.assertAccountError(404, daily_check.answer, self.conn, self.c, self.home)   # 다른 그룹


class SkipTest(DailyTestBase):
    def test_away_skips_the_day(self):
        self.turn_on()
        daily_check.set_away(self.conn, self.d, self.home, "2027-01-16", now=at(8))
        self.assertEqual(self.daily()["awayUntil"], "2027-01-16")
        self.tick(at(10, 30))
        self.assertEqual((self.today()["state"], self.today()["skipReason"]), ("skipped", "away"))
        self.tick(at(10, 30, days=2))                                    # 끝나는 날 다음 날부터 다시
        self.assertEqual(self.today()["state"], "asking")
        for user in (self.a, self.b):   # 누가 바꿨는지 그룹 모두에게 (비는 집에 연결되지 않은 가족)
            self.assertIn("home_changed", [r["kind"] for r in self.conn.execute(
                "SELECT kind FROM notifications WHERE user_id = ?", (user,))])
        for bad in ("2027-01-14", "2027-02-31", "2027-04-30", 5):
            with self.subTest(bad=bad):
                self.assertAccountError(400, daily_check.set_away, self.conn, self.b, self.home, bad, now=at(8))

    def test_away_set_while_asking(self):
        self.turn_on()
        self.tick(at(10, 0))
        daily_check.set_away(self.conn, self.b, self.home, "2027-01-15", now=at(10, 10))
        self.tick(at(10, 30))
        self.assertEqual((self.today()["state"], self.today()["skipReason"]), ("skipped", "away"))
        self.assertEqual(self.pushes("daily_missed"), [])

    def test_stopped_detection_phone_is_not_no_person(self):
        self.turn_on()
        self.beat(at(9, 0))
        self.last = at(10, 30)
        daily_check.tick(self.conn, now=self.last)                        # 마지막 신호가 1시간 반 전
        self.assertEqual((self.today()["state"], self.today()["skipReason"]), ("skipped", "device"))
        self.assertEqual(self.pushes("daily_missed"), [])

    def test_turned_on_after_the_deadline_starts_tomorrow(self):
        self.turn_on(now=at(11))
        self.tick(at(11, 1))
        self.assertEqual((self.today()["state"], self.today()["skipReason"]), ("skipped", "late_start"))
        self.tick(at(10, 0, days=1))
        self.assertEqual(self.today()["state"], "asking")


class InputTest(DailyTestBase):
    def test_settings_input_and_rights(self):
        for bad in ("05:50", "14:10", "10:05", "1000", None, 600):
            with self.subTest(bad=bad):
                if bad is None:
                    continue
                self.assertAccountError(400, daily_check.set_settings, self.conn, self.b, self.home, True, bad)
        self.assertAccountError(400, daily_check.set_settings, self.conn, self.b, self.home, "yes")
        self.assertAccountError(404, daily_check.set_settings, self.conn, self.c, self.home, True)   # 다른 그룹
        daily_check.set_settings(self.conn, self.d, self.home, True, "14:00")   # 가족 누구나 바꿀 수 있음
        self.assertEqual(self.daily()["deadline"], "14:00")

    def test_home_without_a_watched_person(self):
        self.conn.execute("UPDATE users SET is_target = 0 WHERE id = ?", (self.a,))
        self.assertAccountError(400, daily_check.set_settings, self.conn, self.b, self.home, True)

    def test_device_seen_values_are_checked(self):
        self.turn_on()
        for bad in ("07:00", True, at(10, 0) + 10 * MIN, at(10, 0) - 48 * 3600_000):
            self.beat(at(10, 0) - MIN, seen=bad)
        self.assertIsNone(self.today())
        self.beat(at(9, 0), seen=at(8, 0))
        self.beat(at(9, 1), seen=at(7, 30))                               # 더 이른 값이 오면 바꿈
        self.beat(at(9, 2), seen=at(8, 30))
        self.assertEqual(self.today()["firstSeenAt"], at(7, 30))

    def test_push_uses_the_normal_channel(self):
        msg = push.message("tok", None, kind="daily_missed")["message"]
        self.assertEqual((msg["android"]["notification"]["channel_id"], msg["android"]["notification"]["notification_priority"],
                          msg["data"]["kind"]), ("daily_notice", "PRIORITY_DEFAULT", "daily"))
        fall = push.message("tok", "inc_1", kind="detected")["message"]
        self.assertEqual(fall["android"]["notification"]["channel_id"], "fall_alert")   # 낙상 경보는 그대로

    def test_never_contacts_119(self):
        self.turn_on()
        self.tick(at(10, 0))
        self.tick(at(10, 30))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM notification_deliveries").fetchone()[0], 0)   # 문자 없음
