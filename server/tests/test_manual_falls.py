"""manual_falls.py: falls the camera missed and near falls, added by hand (7단계) on a temporary database.

Rules checked: anyone in the group adds one for any member and the whole group sees it; only a past date within two
years; the person or whoever entered it may delete it; another group can neither add for its people nor see or delete;
leaving the group deletes the person's entries.
"""
import time

import accounts
import manual_falls
from tests.test_incidents import IncidentTestBase

TODAY = time.strftime("%Y-%m-%d")


class ManualFallTest(IncidentTestBase):
    def add(self, user, **body):
        manual_falls.add(self.conn, user, dict({"subjectId": self.a, "kind": "fall", "date": TODAY, "place": "욕실"}, **body))
        return self.state(user)["manualFalls"][0]

    def test_family_adds_group_sees(self):
        r = self.add(self.b, note="미끄러짐")
        self.assertEqual((r["subjectId"], r["kind"], r["place"], r["note"], r["enteredBy"]), (self.a, "fall", "욕실", "미끄러짐", self.b))
        self.assertEqual(len(self.state(self.a)["manualFalls"]), 1)
        self.assertEqual(len(self.state(self.d)["manualFalls"]), 1)
        self.assertEqual(self.state(self.c)["manualFalls"], [])   # 다른 그룹은 못 봄

    def test_validation(self):
        bad = [{"kind": "slip"}, {"date": "2099-01-01"}, {"date": "20261101"}, {"date": "2000-01-01"}, {"subjectId": self.c},
               {"place": "가" * 41}]
        for extra in bad:
            with self.subTest(extra=extra):
                self.assertAccountError(400, manual_falls.add, self.conn, self.b,
                                        dict({"subjectId": self.a, "kind": "near_miss", "date": TODAY}, **extra))

    def test_delete_rules(self):
        r = self.add(self.b)
        self.assertAccountError(403, manual_falls.delete, self.conn, self.d, r["id"])
        self.assertAccountError(404, manual_falls.delete, self.conn, self.c, r["id"])
        manual_falls.delete(self.conn, self.a, r["id"])   # 넘어진 본인
        self.assertEqual(self.state(self.b)["manualFalls"], [])

    def test_leaving_group_deletes_own_entries(self):
        self.add(self.b, subjectId=self.d)
        self.add(self.b, subjectId=self.a)
        accounts.leave_group(self.conn, self.d)
        self.assertEqual([r["subjectId"] for r in self.state(self.b)["manualFalls"]], [self.a])
