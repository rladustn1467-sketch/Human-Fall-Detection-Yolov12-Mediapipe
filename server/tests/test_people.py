"""people.py and the stage-C parts of accounts.py on a temporary database: profile, health information,
notification settings, homes, first-setup transaction, leaving a group, withdrawal.

Run from the project folder with the server venv:
  server\\venv\\Scripts\\python.exe -m unittest discover -s server/tests -t server
"""
import sqlite3
from datetime import date

import accounts
import people
from tests.test_accounts import IP, PW, AccountsTestBase

TODAY = date(2027, 1, 1)


class PeopleTestBase(AccountsTestBase):
    def setUp(self):
        super().setUp()
        # 그룹 1: 에이(만든 사람)·비 / 그룹 2: 씨
        self.a = self.signup(name="가족에이", phone="010-1000-0001")
        self.b = self.signup(name="가족비", phone="010-1000-0002")
        self.c = self.signup(name="다른집씨", phone="010-1000-0003")
        self.g1 = accounts.create_group(self.conn, self.a, now=self.now)
        code = self.conn.execute("SELECT code FROM invites WHERE group_id = ?", (self.g1,)).fetchone()[0]
        accounts.join_group(self.conn, self.b, code, now=self.now)
        self.g2 = accounts.create_group(self.conn, self.c, now=self.now)

    def setup(self, user, info=None, home=None):
        return people.finish_setup(self.conn, user, info or {}, home or {"mode": "new", "address": ""},
                                   now=self.now, today=TODAY)

    def state(self, user):
        return accounts.state_for(self.conn, user, now=self.now)

    def me(self, user):
        return next(p for p in self.state(user)["people"] if p["id"] == user)

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def fail_on(self, table, action):
        # 일부러 중간에 오류를 내는 트리거 (트랜잭션이 전부 취소되는지 확인용)
        self.conn.execute(f"""CREATE TRIGGER fail_{table}_{action} BEFORE {action} ON {table}
                              BEGIN SELECT RAISE(ABORT, 'test failure'); END""")


class InputTest(PeopleTestBase):
    def test_birth(self):
        self.assertEqual(people.clean_birth("1951-07-08", TODAY), "1951-07-08")
        self.assertIsNone(people.clean_birth(None))
        self.assertIsNone(people.clean_birth(""))
        for bad in ("1951-13-01", "1899-12-31", "2027-01-02", "어제", 19510708):
            self.assertAccountError(400, people.clean_birth, bad, TODAY)

    def test_lists(self):
        self.assertIsNone(people.clean_list(None, "conditions"))
        self.assertEqual(people.clean_list([], "conditions"), [])
        self.assertEqual(people.clean_list([" 고혈압 ", "고혈압", "당뇨"], "conditions"), ["고혈압", "당뇨"])
        self.assertAccountError(400, people.clean_list, ["가" * 31], "conditions")
        self.assertAccountError(400, people.clean_list, [""], "conditions")
        self.assertAccountError(400, people.clean_list, [str(i) for i in range(21)], "conditions")
        self.assertAccountError(400, people.clean_list, "고혈압", "conditions")

    def test_address(self):
        self.assertEqual(people.clean_address("  서울   마포구 1 ", True), "서울 마포구 1")
        self.assertEqual(people.clean_address("", False), "")
        self.assertAccountError(400, people.clean_address, "", True)
        self.assertAccountError(400, people.clean_address, "가" * 201, False)


class ProfileTest(PeopleTestBase):
    def test_name_and_health_only_for_target(self):
        people.update_profile(self.conn, self.a, "새이름", today=TODAY)
        self.assertEqual(self.me(self.a)["name"], "새이름")
        # 감지 대상이 아니면 건강 정보 입력 불가
        self.assertAccountError(409, people.update_profile, self.conn, self.a, "새이름", {"birth": "1950-01-01"}, TODAY)
        self.setup(self.a)
        people.update_profile(self.conn, self.a, "새이름", {"birth": "1950-01-01", "conditions": ["당뇨"], "medications": []}, TODAY)
        me = self.me(self.a)
        self.assertEqual((me["birth"], me["conditions"], me["medications"]), ("1950-01-01", ["당뇨"], []))
        # 보내지 않은 항목은 그대로
        people.update_profile(self.conn, self.a, "새이름", {"medications": None}, TODAY)
        me = self.me(self.a)
        self.assertEqual((me["conditions"], me["medications"]), (["당뇨"], None))

    def test_group_name_follows_the_creators_new_name(self):
        group_name = lambda user: self.state(user)["groups"][0]["name"]
        stored = lambda: self.conn.execute("SELECT name FROM groups WHERE id = ?", (self.g1,)).fetchone()[0]
        self.assertEqual((group_name(self.a), group_name(self.b), stored()), ("가족에이님의 가족",) * 3)
        people.update_profile(self.conn, self.a, "옥수수", today=TODAY)                # 만든 사람이 이름을 바꿈
        self.assertEqual(self.me(self.a)["name"], "옥수수")
        self.assertEqual((group_name(self.a), group_name(self.b)), ("옥수수님의 가족", "옥수수님의 가족"))
        self.assertEqual(stored(), "가족에이님의 가족")                                   # 저장값은 그대로
        people.update_profile(self.conn, self.b, "새비", today=TODAY)                  # 다른 구성원은 그룹 이름과 무관
        self.assertEqual(group_name(self.b), "옥수수님의 가족")
        accounts.leave_group(self.conn, self.a)                                         # 만든 사람이 나가면 저장된 이름
        self.assertEqual(group_name(self.b), "가족에이님의 가족")

    def test_invalid_name_changes_nothing(self):
        self.assertAccountError(400, people.update_profile, self.conn, self.a, "가", None, TODAY)
        self.assertEqual(self.me(self.a)["name"], "가족에이")

    def test_prefs(self):
        self.assertEqual(self.me(self.a)["prefs"], {"device": True, "member": True, "home": True})
        people.set_pref(self.conn, self.a, "home", False)
        self.assertEqual(self.me(self.a)["prefs"], {"device": True, "member": True, "home": False})
        self.assertAccountError(400, people.set_pref, self.conn, self.a, "is_target", True)


class SetupTest(PeopleTestBase):
    def test_new_home_saves_everything(self):
        home_id = self.setup(self.a, {"birth": "1951-07-08", "conditions": ["고혈압"], "medications": None},
                             {"mode": "new", "address": "서울 마포구 월드컵로 100 101동 1203호"})
        me = self.me(self.a)
        self.assertTrue(me["isTarget"] and me["onboarded"])
        self.assertEqual((me["birth"], me["conditions"], me["medications"]), ("1951-07-08", ["고혈압"], None))
        self.assertEqual(me["homeIds"], [home_id])
        home = self.state(self.b)["homes"][0]
        self.assertEqual(home, {"id": home_id, "groupId": self.g1, "address": "서울 마포구 월드컵로 100 101동 1203호",
                                "centralPw": False, "doorPw": False, "centralAccess": None, "doorAccess": None,
                                "adminIds": [self.a],                        # 집을 등록한 사람이 관리자
                                # 2026-12-03 의도한 변경: 집마다 하루 첫 모습 확인 상태가 붙음 (9단계, 처음에는 꺼짐)
                                "daily": {"enabled": False, "deadline": "10:00", "awayUntil": None, "consentBy": None,
                                          "consentAt": None, "today": None}})

    def test_existing_home_of_own_group(self):
        home_id = self.setup(self.a)
        self.assertEqual(self.setup(self.b, home={"mode": "existing", "id": home_id}), home_id)
        self.assertEqual(self.me(self.b)["homeIds"], [home_id])
        self.assertEqual(self.count("homes"), 1)

    def test_other_group_home_is_rejected_and_nothing_is_saved(self):
        home_c = self.setup(self.c)
        err = self.assertAccountError(404, self.setup, self.a, {"birth": "1951-07-08"}, {"mode": "existing", "id": home_c})
        self.assertEqual(err.field, "home")
        me = self.me(self.a)
        self.assertFalse(me["isTarget"] or me["onboarded"])   # 건강 정보도 같이 취소됨
        self.assertIsNone(me["birth"])
        self.assertEqual(self.me(self.c)["homeIds"], [home_c])

    def test_failure_in_the_middle_rolls_back_everything(self):
        self.fail_on("home_members", "INSERT")
        with self.assertRaises(sqlite3.DatabaseError):
            self.setup(self.a, {"birth": "1951-07-08"}, {"mode": "new", "address": "서울"})
        self.assertEqual(self.count("homes"), 0)               # 집도 만들어지지 않음
        self.assertFalse(self.me(self.a)["isTarget"])
        self.assertIsNone(self.me(self.a)["birth"])

    def test_invalid_input_saves_nothing(self):
        self.assertAccountError(400, self.setup, self.a, {"birth": "2999-01-01"})
        self.assertAccountError(400, self.setup, self.a, {}, {"mode": "?"})
        self.assertFalse(self.me(self.a)["isTarget"])
        self.assertEqual(self.count("homes"), 0)

    def test_needs_a_group(self):
        accounts.leave_group(self.conn, self.c)
        self.assertAccountError(409, self.setup, self.c)


class SetupBackTest(PeopleTestBase):
    """Coming back in the setup after it was saved."""

    def homes(self):
        return self.conn.execute("SELECT id, address FROM homes WHERE group_id = ?", (self.g1,)).fetchall()

    def test_changing_the_address_edits_the_saved_home(self):
        home = self.setup(self.a, home={"mode": "new", "address": "처음 주소"})
        again = self.setup(self.a, home={"mode": "existing", "id": home, "address": "고친 주소"})
        self.assertEqual(again, home)
        self.assertEqual([(r["id"], r["address"]) for r in self.homes()], [(home, "고친 주소")])

    def test_saving_again_without_an_address_keeps_it(self):
        home = self.setup(self.a, home={"mode": "new", "address": "처음 주소"})
        self.setup(self.a, home={"mode": "existing", "id": home})
        self.assertEqual(self.homes()[0]["address"], "처음 주소")

    def test_only_the_administrator_changes_the_address(self):
        home = self.setup(self.a, home={"mode": "new", "address": "처음 주소"})
        with self.assertRaises(accounts.AccountError) as e:
            self.setup(self.b, home={"mode": "existing", "id": home, "address": "다른 주소"})
        self.assertEqual(e.exception.status, 403)
        self.assertEqual(self.homes()[0]["address"], "처음 주소")
        self.assertFalse(self.me(self.b)["homeIds"])

    def test_choosing_a_family_home_removes_the_empty_one_just_saved(self):
        family = self.setup(self.a, home={"mode": "new", "address": "가족 집"})
        mine = self.setup(self.b, home={"mode": "new", "address": "내 집"})
        self.setup(self.b, home={"mode": "existing", "id": family, "replaces": mine})
        self.assertEqual([r["id"] for r in self.homes()], [family])
        self.assertEqual(self.me(self.b)["homeIds"], [family])

    def test_leaving_a_family_home_keeps_it_for_the_family(self):
        family = self.setup(self.a, home={"mode": "new", "address": "가족 집"})
        self.setup(self.b, home={"mode": "existing", "id": family})
        mine = self.setup(self.b, home={"mode": "new", "address": "내 집", "replaces": family})
        self.assertEqual(self.me(self.b)["homeIds"], [mine])
        self.assertEqual(self.me(self.a)["homeIds"], [family])
        self.assertEqual(len(self.homes()), 2)

    def test_a_connected_phone_blocks_the_change_and_nothing_is_saved(self):
        home = self.setup(self.a, home={"mode": "new", "address": "처음 주소"})
        self.conn.execute("""INSERT INTO devices (id, group_id, home_id, type, location, enabled_at, token_hash, created_by,
                                                  created_at, self_user_id)
                             VALUES ('d1', ?, ?, 'phone', '거실', 1, 'x', ?, 1, ?)""", (self.g1, home, self.a, self.a))
        with self.assertRaises(accounts.AccountError) as e:
            self.setup(self.a, home={"mode": "new", "address": "새 집", "replaces": home})
        self.assertEqual(e.exception.status, 409)
        self.assertEqual([r["id"] for r in self.homes()], [home])


class HomeTest(PeopleTestBase):
    def test_link_unlink_and_address_permissions(self):
        home_id = self.setup(self.a)
        # 알림만 받는 가족(감지 대상 아님)은 집에 연결할 수 없음 → 현관·주소 수정 권한도 생기지 않음
        err = self.assertAccountError(409, people.link_home, self.conn, self.b, home_id, self.now)
        self.assertEqual(err.field, "home")
        self.assertEqual(self.me(self.b)["homeIds"], [])
        # 비가 감지를 켜면서 다른 집을 고른 경우: 연결 안 된 집은 주소 수정 불가, 연결하면 가능 (젠스파크 설계)
        own = self.setup(self.b)
        self.assertAccountError(403, people.update_home_address, self.conn, self.b, home_id, "서울 1", self.now)
        people.link_home(self.conn, self.b, home_id, self.now)
        people.link_home(self.conn, self.b, home_id, self.now)          # 다시 연결해도 한 번만
        self.assertEqual(sorted(self.me(self.b)["homeIds"]), sorted([own, home_id]))   # 지금 집은 그대로
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM home_members WHERE home_id = ? AND user_id = ?",
                                           (home_id, self.b)).fetchone()[0], 1)
        people.update_home_address(self.conn, self.b, home_id, "서울 마포구 1", self.now)
        self.assertEqual(self.state(self.a)["homes"][0]["address"], "서울 마포구 1")
        people.unlink_home(self.conn, self.b, home_id)
        self.assertEqual(self.me(self.b)["homeIds"], [own])
        self.assertAccountError(409, people.unlink_home, self.conn, self.b, home_id)
        self.assertEqual(self.count("homes"), 2)                # 집은 그룹에 남음 (에이의 집, 비의 집)

    def test_other_group_home_ids_are_not_found(self):
        home_a = self.setup(self.a, home={"mode": "new", "address": "에이네 집"})
        for fn, args in ((people.link_home, (home_a, self.now)), (people.unlink_home, (home_a,)),
                         (people.update_home_address, (home_a, "바꿈", self.now))):
            err = self.assertAccountError(404, fn, self.conn, self.c, *args)
            self.assertEqual(err.message, "집을 찾을 수 없어요.")
        self.assertEqual(self.state(self.a)["homes"][0]["address"], "에이네 집")
        self.assertEqual(self.state(self.c)["homes"], [])       # 다른 그룹의 집은 상태에도 없음


class MemberTest(PeopleTestBase):
    """User decision 2026-10-30: joining stays immediate but the family is told; any member can remove another
    member, which also makes a new invite code."""

    def notifs(self, user, kind):
        return [n for n in self.state(user)["notifs"] if n["kind"] == kind]

    def code(self, group):
        return self.conn.execute("SELECT code FROM invites WHERE group_id = ?", (group,)).fetchone()[0]

    def test_joining_tells_the_family(self):
        d = self.signup(name="새가족디", phone="010-1000-0004")
        accounts.join_group(self.conn, d, self.code(self.g1), now=self.now + 5)
        self.assertEqual([n["text"] for n in self.notifs(self.a, "member_joined")],
                         ["가족비님이 그룹에 들어왔어요", "새가족디님이 그룹에 들어왔어요"])   # 비는 setUp 에서 참여
        for user in (self.a, self.b):
            got = [n for n in self.notifs(user, "member_joined") if n["text"].startswith("새가족디")]
            self.assertEqual(len(got), 1)
            self.assertIsNone(got[0]["incidentId"])
        self.assertEqual(self.notifs(d, "member_joined"), [])                    # 들어온 본인에게는 없음
        self.assertEqual(self.notifs(self.c, "member_joined"), [])               # 다른 그룹 없음

    def test_remove_member(self):
        d = self.signup(name="가족디", phone="010-1000-0004")
        accounts.join_group(self.conn, d, self.code(self.g1), now=self.now)
        home_id = self.setup(self.a)
        self.setup(self.b, {"birth": "1950-01-02", "conditions": ["당뇨"]}, {"mode": "existing", "id": home_id})
        old = self.code(self.g1)
        accounts.remove_member(self.conn, self.a, self.b, now=self.now + 10)
        row = self.conn.execute("SELECT * FROM users WHERE id = ?", (self.b,)).fetchone()
        self.assertEqual((row["group_id"], row["is_target"], row["birth"], row["conditions"]), (None, 0, None, None))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM home_members WHERE user_id = ?", (self.b,)).fetchone()[0], 0)
        self.assertNotIn(self.b, [p["id"] for p in self.state(self.a)["people"]])
        self.assertNotEqual(self.code(self.g1), old)                              # 초대 코드도 새로
        e = self.signup(name="새이", phone="010-1000-0005")
        self.assertAccountError(400, accounts.join_group, self.conn, e, old, now=self.now + 11)   # 예전 코드는 못 씀
        got = self.notifs(d, "member_removed")
        self.assertEqual([n["text"] for n in got], ["가족에이님이 가족 한 명을 그룹에서 내보냈어요"])
        self.assertEqual(self.notifs(self.a, "member_removed"), [])              # 내보낸 본인에게는 없음
        self.assertEqual(len(self.state(self.a)["homes"]), 1)                     # 집은 그대로

    def test_remove_rules(self):
        self.assertAccountError(400, accounts.remove_member, self.conn, self.a, self.a, now=self.now)   # 본인은 '나가기'
        self.assertAccountError(404, accounts.remove_member, self.conn, self.a, self.c, now=self.now)   # 다른 그룹
        self.assertAccountError(404, accounts.remove_member, self.conn, self.a, "u_none", now=self.now)
        accounts.remove_member(self.conn, self.a, self.b, now=self.now)
        self.assertAccountError(404, accounts.remove_member, self.conn, self.a, self.b, now=self.now)   # 이미 나감
        self.assertAccountError(409, accounts.remove_member, self.conn, self.b, self.a, now=self.now)   # 그룹 없는 사람


class LeaveAndWithdrawTest(PeopleTestBase):
    def test_leave_clears_shared_profile_but_keeps_group_for_others(self):
        home_id = self.setup(self.a, {"birth": "1951-07-08", "conditions": ["당뇨"]})
        self.setup(self.b, home={"mode": "existing", "id": home_id})
        accounts.leave_group(self.conn, self.a)
        row = self.conn.execute("SELECT * FROM users WHERE id = ?", (self.a,)).fetchone()
        self.assertEqual((row["is_target"], row["birth"], row["conditions"], row["group_id"]), (0, None, None, None))
        self.assertEqual(self.me(self.a)["homeIds"], [])
        self.assertEqual(self.me(self.b)["homeIds"], [home_id])   # 남은 가족과 집은 그대로
        self.assertEqual(len(self.state(self.b)["homes"]), 1)

    def test_last_member_leaving_deletes_group_and_homes(self):
        self.setup(self.c)
        accounts.leave_group(self.conn, self.c)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM groups WHERE id = ?", (self.g2,)).fetchone())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM homes WHERE group_id = ?", (self.g2,)).fetchone()[0], 0)

    def test_withdraw_needs_the_password(self):
        err = self.assertAccountError(401, accounts.withdraw, self.conn, self.a, "wrong999", IP, self.now)
        self.assertEqual(err.field, "password")
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM users WHERE id = ?", (self.a,)).fetchone())
        limit, _ = accounts.LOGIN_LIMIT_PER_PHONE
        for _ in range(limit - 1):
            self.assertAccountError(401, accounts.withdraw, self.conn, self.a, "wrong999", IP, self.now)
        self.assertAccountError(429, accounts.withdraw, self.conn, self.a, PW, IP, self.now)

    def test_withdraw_with_others_left(self):
        home_id = self.setup(self.a, {"birth": "1951-07-08"})
        self.setup(self.b, home={"mode": "existing", "id": home_id})
        accounts.create_session(self.conn, self.a, now=self.now)
        accounts.withdraw(self.conn, self.a, PW, IP, self.now)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM users WHERE id = ?", (self.a,)).fetchone())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (self.a,)).fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM home_members WHERE user_id = ?", (self.a,)).fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM auth_failures WHERE key LIKE '%01010000001%'").fetchone()[0], 0)
        # 그룹·집·다른 가족은 그대로
        state_b = self.state(self.b)
        self.assertEqual([p["name"] for p in state_b["people"]], ["가족비"])
        self.assertEqual([h["id"] for h in state_b["homes"]], [home_id])
        self.assertEqual(self.me(self.b)["homeIds"], [home_id])
        # 같은 번호로 다시 가입할 수 있음 (계정이 남아 있지 않음)
        self.signup(name="다시가입", phone="010-1000-0001")

    def test_withdraw_last_member_deletes_group_and_homes(self):
        self.setup(self.c)
        accounts.withdraw(self.conn, self.c, PW, IP, self.now)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM groups WHERE id = ?", (self.g2,)).fetchone())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM homes WHERE group_id = ?", (self.g2,)).fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM invites WHERE group_id = ?", (self.g2,)).fetchone()[0], 0)
        # 다른 그룹은 영향 없음
        self.assertEqual(len(self.state(self.a)["people"]), 2)

    def test_withdraw_failure_in_the_middle_deletes_nothing(self):
        self.setup(self.c)
        accounts.create_session(self.conn, self.c, now=self.now)
        self.fail_on("groups", "DELETE")   # 마지막 구성원 → 그룹 삭제 단계에서 오류
        with self.assertRaises(sqlite3.DatabaseError):
            accounts.withdraw(self.conn, self.c, PW, IP, self.now)
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM users WHERE id = ?", (self.c,)).fetchone())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (self.c,)).fetchone()[0], 1)
        self.assertEqual(self.me(self.c)["homeIds"], [self.state(self.c)["homes"][0]["id"]])
