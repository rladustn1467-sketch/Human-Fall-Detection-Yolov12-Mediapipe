"""posture.py: posture reports during an open incident (4단계) on a temporary database.

Rules checked: without an open incident the status signal stays at 60 s and nothing is stored; a device fall counts as
'lying' and the phone is asked every 10 s; only lying and not_seen are ever shown as the current state, and only for
20 s after the report (not_lying is stored but shown as 'unknown'); a camera problem stores 'unknown'; a device turned
off is not stored; two or more people are flagged; confirmed lying stretches split on gaps over 20 s; after the incident
ends the interval goes back to 60 s and the current state is unknown. Nothing contacts 119.

Run from the project folder with the server venv:
  server\\venv\\Scripts\\python.exe -m unittest discover -s server/tests -t server
"""
import devices
import incidents
import posture
from tests.test_incidents import S, T, IncidentTestBase


class PostureTest(IncidentTestBase):
    def setUp(self):
        super().setUp()
        code = devices.start_pairing(self.conn, self.a, self.home, "phone", "거실", now=T)["code"]
        self.device_id = devices.pair(self.conn, code, "10.0.0.1", now=T)["deviceId"]

    def device(self):
        return self.conn.execute("SELECT * FROM devices WHERE id = ?", (self.device_id,)).fetchone()

    def beat(self, at, report=None, camera_ok=True):
        return devices.heartbeat(self.conn, self.device(), camera_ok, now=at, posture_report=report)

    def fall(self, at=T):
        return devices.incident_for_fall(self.conn, self.device(), "e" * 32, now=at)

    def summary(self, iid, now):
        return posture.summary(self.conn, self.inc(iid), now)

    def rows(self):
        return [tuple(r) for r in self.conn.execute("SELECT posture, source FROM incident_posture ORDER BY id")]

    def test_no_incident_no_reports(self):
        r = self.beat(T, {"posture": "lying", "persons": 1})
        self.assertEqual((r["heartbeatSeconds"], r["postureReport"]), (60, False))
        self.assertEqual(self.rows(), [])

    def test_fall_counts_as_lying_and_asks_every_10_seconds(self):
        iid = self.fall()
        self.fall()   # 같은 이벤트를 다시 보내도 한 줄
        self.assertEqual(self.rows(), [("lying", "fall_event")])
        s = self.summary(iid, T + 5 * S)
        self.assertEqual((s["current"], s["currentAt"], s["lastLyingAt"]), ("lying", T, T))
        r = self.beat(T + 10 * S, {"posture": "lying", "persons": 1, "frames": 80})
        self.assertEqual((r["heartbeatSeconds"], r["postureReport"]), (10, True))
        self.assertEqual(self.summary(iid, T + 12 * S)["lyingRuns"], [[T, T + 10 * S]])

    def test_only_lying_and_not_seen_are_shown(self):
        iid = self.fall()
        self.beat(T + 10 * S, {"posture": "not_lying", "persons": 1})
        s = self.summary(iid, T + 11 * S)
        self.assertEqual((s["current"], s["currentAt"]), ("unknown", None))   # '낙상 자세 아님'은 보이지 않음
        self.assertEqual(s["lastLyingAt"], T)
        self.beat(T + 20 * S, {"posture": "not_seen", "persons": 0})
        self.assertEqual(self.summary(iid, T + 21 * S)["current"], "not_seen")
        self.beat(T + 30 * S, {"posture": "lying", "persons": 1})
        self.assertEqual(self.summary(iid, T + 50 * S)["current"], "lying")      # 20초까지는 현재
        self.assertEqual(self.summary(iid, T + 51 * S)["current"], "unknown")    # 넘으면 미확인
        self.assertEqual(self.summary(iid, T + 51 * S)["lastLyingAt"], T + 30 * S)

    def test_camera_problem_off_device_and_bad_values(self):
        iid = self.fall()
        self.beat(T + 10 * S, {"posture": "lying", "persons": 1}, camera_ok=False)
        self.assertEqual(self.rows()[-1], ("unknown", "heartbeat"))
        self.beat(T + 20 * S, {"posture": "standing"})
        self.beat(T + 21 * S, "lying")
        self.assertEqual(len(self.rows()), 2)   # 모르는 값은 저장하지 않음
        self.conn.execute("UPDATE devices SET enabled = 0 WHERE id = ?", (self.device_id,))
        self.beat(T + 30 * S, {"posture": "lying", "persons": 1})
        self.assertEqual(len(self.rows()), 2)   # 감지를 끈 기기의 보고는 저장하지 않음
        self.assertEqual(self.summary(iid, T + 31 * S)["current"], "unknown")

    def test_two_people_flagged(self):
        iid = self.fall()
        self.beat(T + 10 * S, {"posture": "lying", "persons": 2})
        self.assertTrue(self.summary(iid, T + 11 * S)["multi"])

    def test_runs_split_on_gaps(self):
        iid = self.fall()
        self.beat(T + 10 * S, {"posture": "lying", "persons": 1})
        self.beat(T + 20 * S, {"posture": "not_seen", "persons": 0})
        self.beat(T + 60 * S, {"posture": "lying", "persons": 1})
        self.beat(T + 70 * S, {"posture": "lying", "persons": 1})
        self.assertEqual(self.summary(iid, T + 71 * S)["lyingRuns"], [[T, T + 10 * S], [T + 60 * S, T + 70 * S]])

    def test_after_the_incident_ends(self):
        iid = self.fall()
        incidents.tick(self.conn, T + 61 * S)
        incidents.take_over(self.conn, self.b, iid, now=T + 62 * S)
        self.beat(T + 63 * S, {"posture": "lying", "persons": 1})
        incidents.close_checked(self.conn, self.b, iid, now=T + 64 * S)
        r = self.beat(T + 65 * S, {"posture": "lying", "persons": 1})
        self.assertEqual((r["heartbeatSeconds"], r["postureReport"]), (60, False))
        s = self.summary(iid, T + 66 * S)
        self.assertEqual((s["current"], s["lastLyingAt"]), ("unknown", T + 63 * S))   # 끝난 뒤 보고는 저장 안 함
