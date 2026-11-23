"""prevention.py: the prevention tab (8단계) on a temporary database.

Rules checked: Stay Independent scoring as published (items 1-2 two points, others one; 4 or more flags 'talk to a
doctor'); the home checklist counts items to fix; chair stand below the CDC age/sex norm is flagged (no norm under
60 or without sex); balance under the tandem stage is flagged; self-checks and measurements are seen only by the
person; exercise days are seen by the group, once per day and program, own delete only; cheering once per week and
not oneself; another group sees nothing; leaving the group removes the person's rows.
"""
from datetime import date

import accounts
import prevention
from tests.test_incidents import IncidentTestBase

TODAY = date.today().isoformat()


class PreventionTest(IncidentTestBase):
    def prevent(self, user):
        return self.state(user)["prevention"]

    def test_stay_independent_scoring_and_owner_only(self):
        answers = [True, False] + [False] * 10
        prevention.add_entry(self.conn, self.a, "stay_independent", answers)
        e = self.prevent(self.a)["entries"][0]
        self.assertEqual((e["score"], e["flag"]), (2, False))
        prevention.add_entry(self.conn, self.a, "stay_independent", [True, True] + [False] * 10)
        self.assertEqual((self.prevent(self.a)["entries"][0]["score"], self.prevent(self.a)["entries"][0]["flag"]), (4, True))
        self.assertEqual(self.prevent(self.b)["entries"], [])   # 가족은 설문 결과를 못 봄
        self.assertAccountError(400, prevention.add_entry, self.conn, self.a, "stay_independent", [True] * 11)
        self.assertAccountError(400, prevention.add_entry, self.conn, self.a, "fes_i", [1] * 7)   # 두려움 설문은 넣지 않음

    def test_home_check_counts_items_to_fix(self):
        prevention.add_entry(self.conn, self.a, "home_check", [True] * 18 + [False] * 3)
        self.assertEqual(self.prevent(self.a)["entries"][0]["score"], 3)

    def test_chair_stand_norms(self):
        self.assertTrue(prevention.chair_below(9, 72, "f"))     # 70~74세 여자 10번 미만
        self.assertFalse(prevention.chair_below(10, 72, "f"))
        self.assertTrue(prevention.chair_below(11, 66, "m"))    # 65~69세 남자 12번 미만
        self.assertIsNone(prevention.chair_below(5, 55, "m"))   # 60세 미만은 기준 없음
        self.assertIsNone(prevention.chair_below(5, 70, None))
        self.conn.execute("UPDATE users SET birth = '1950-01-01' WHERE id = ?", (self.a,))
        prevention.add_entry(self.conn, self.a, "chair_stand", {"count": 7, "sex": "f"})
        e = self.prevent(self.a)["entries"][0]
        self.assertTrue(e["flag"])
        self.assertEqual(e["data"]["count"], 7)
        self.assertAccountError(400, prevention.add_entry, self.conn, self.a, "chair_stand", {"count": 99})

    def test_balance(self):
        # 2026-11-23 사용자 요청: 단계마다 버틴 시간을 저장 (못 버틴 단계에서 CDC 방법대로 멈춤)
        prevention.add_entry(self.conn, self.a, "balance", {"times": [10, 10, 4.3]})
        e = self.prevent(self.a)["entries"][0]
        self.assertEqual((e["data"]["stage"], e["data"]["times"], e["flag"]), (2, [10.0, 10.0, 4.3], True))   # 일렬로 10초를 못 버팀
        prevention.add_entry(self.conn, self.a, "balance", {"times": [10, 10, 10, 6]})
        self.assertEqual((self.prevent(self.a)["entries"][0]["data"]["stage"], self.prevent(self.a)["entries"][0]["flag"]), (3, False))
        prevention.add_entry(self.conn, self.a, "balance", {"times": [10, 10, 10, 10]})
        self.assertEqual(self.prevent(self.a)["entries"][0]["data"]["stage"], 4)
        for bad in ({"times": [10, 5, 10]}, {"times": [10, 10]}, {"times": [11]}, {"stage": 3}):   # 못 버틴 뒤 계속, 버텼는데 멈춤
            with self.subTest(bad=bad):
                self.assertAccountError(400, prevention.add_entry, self.conn, self.a, "balance", bad)

    def test_one_leg_both_feet_average(self):
        # 질병관리청: 양발 2번씩 평균. 30초 이상 낮음, 10~30초 주의, 10초 미만 높음
        prevention.add_entry(self.conn, self.a, "one_leg", {"right": [12, 8], "left": [6, 6]})
        e = self.prevent(self.a)["entries"][0]
        self.assertEqual((e["data"]["avg"], e["data"]["level"], e["flag"]), (8.0, "high", True))
        prevention.add_entry(self.conn, self.a, "one_leg", {"right": [30, 35], "left": [31, 40]})
        self.assertEqual(self.prevent(self.a)["entries"][0]["data"]["level"], "low")
        prevention.add_entry(self.conn, self.a, "one_leg", {"right": [15, 15], "left": [15, 15]})
        self.assertEqual(self.prevent(self.a)["entries"][0]["data"]["level"], "caution")
        self.assertAccountError(400, prevention.add_entry, self.conn, self.a, "one_leg", {"right": [10], "left": [10, 10]})

    def test_exercise_log_group_and_cheer(self):
        prevention.log_exercise(self.conn, self.a, TODAY, "basic")
        prevention.log_exercise(self.conn, self.a, TODAY, "basic")    # 같은 날 같은 운동은 한 번
        ex = self.prevent(self.b)["exercise"]
        self.assertEqual([(x["userId"], x["day"], x["program"]) for x in ex], [(self.a, TODAY, "basic")])
        self.assertEqual(self.prevent(self.c)["exercise"], [])        # 다른 그룹
        self.assertAccountError(400, prevention.log_exercise, self.conn, self.a, "2099-01-01", "basic")
        self.assertAccountError(404, prevention.delete_exercise, self.conn, self.b, ex[0]["id"])   # 남의 기록
        prevention.cheer(self.conn, self.b, self.a, "2026-W48")
        prevention.cheer(self.conn, self.b, self.a, "2026-W48")
        self.assertEqual(self.prevent(self.a)["cheers"], [{"to": self.a, "from": self.b, "week": "2026-W48"}])
        self.assertAccountError(400, prevention.cheer, self.conn, self.a, self.a, "2026-W48")   # 자기 자신
        self.assertAccountError(400, prevention.cheer, self.conn, self.c, self.a, "2026-W48")   # 다른 그룹
        prevention.delete_exercise(self.conn, self.a, ex[0]["id"])
        self.assertEqual(self.prevent(self.a)["exercise"], [])

    def test_leaving_group_removes_rows(self):
        prevention.add_entry(self.conn, self.d, "balance", {"times": [10, 10, 10, 10]})   # 2026-11-23: 균형 기록이 단계별 시간으로 바뀜
        prevention.log_exercise(self.conn, self.d, TODAY, "general")
        prevention.cheer(self.conn, self.b, self.d, "2026-W48")
        accounts.leave_group(self.conn, self.d)
        self.assertEqual(self.prevent(self.b)["exercise"], [])
        self.assertEqual(self.prevent(self.b)["cheers"], [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM prevent_entries").fetchone()[0], 0)
