"""After a fall: real 119 call records and care (doctor visit) records, entered by people (3단계).

- The app never calls or messages 119. Pressing the in-app 119 phone button only opens the phone's dialer app; the server
  records that the button was pressed (it cannot know whether a call was made). After the incident ends, the person
  who pressed it is asked once "119에 통화하셨나요?" (called / not called / skip; skipping never asks again).
  119 call records are visible to the whole group (사용자 결정 2026-11-16): they describe how the incident was handled.
- Care records (visit, place, tests, clinician's words exactly as typed, next visit) are health information. They are
  visible to the person who was treated and the person who entered them; to the rest of the group only while the
  treated person has agreed to 'care_share' (separate consent, 사용자 결정 2026-11-16). Family may enter them
  (결정 8, entered_by stored). The app never interprets or summarises the clinician's words.
"""
import json
import re
import time

import db
import medications
from accounts import AccountError

CALL_CHOICES = ("called", "not_called", "skip")
YES_NO_UNKNOWN = ("yes", "no", "unknown")
CARE_STATUS = ("done", "planned", "none")
CARE_PLACES = ("er", "hospital", "clinic", "other")
CARE_TESTS = ("xray", "ct", "mri", "blood", "other")
HOSPITAL_MAX, NOTE_MAX, CLINICIAN_MAX = 60, 300, 1000
DAY_MS = 86_400_000
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _now():
    return int(time.time() * 1000)


def _incident(conn, user_id, incident_id):
    me = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not me:
        raise AccountError(401, "로그인이 필요해요. 다시 로그인해 주세요.")
    inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (str(incident_id or ""),)).fetchone()
    if not inc or not me["group_id"] or inc["group_id"] != me["group_id"]:
        raise AccountError(404, "사고를 찾을 수 없어요.")
    return me, inc


def _member(conn, group_id, user_id):
    row = conn.execute("SELECT id FROM users WHERE id = ? AND group_id = ?", (str(user_id or ""), group_id)).fetchone()
    if not row:
        raise AccountError(400, "그룹 구성원을 골라 주세요.", "callerId")
    return row["id"]


def _text(value, limit, field):
    if value is None:
        return None
    if not isinstance(value, str):
        raise AccountError(400, "글을 확인해 주세요.", field)
    value = value.strip()
    if len(value) > limit:
        raise AccountError(400, f"{limit}자까지 쓸 수 있어요.", field)
    return value or None


def _choice(value, allowed, field):
    if value is None or value == "":
        return None
    if value not in allowed:
        raise AccountError(400, "고른 값을 확인해 주세요.", field)
    return value


def _time(value, inc, field, now, future_days=0):
    """ms 시각. 사고 감지 하루 전부터 (지금 + future_days일)까지만."""
    if value is None or value == "":
        return None
    try:
        t = int(value)
    except (TypeError, ValueError):
        raise AccountError(400, "시각을 확인해 주세요.", field)
    if not inc["detected_at"] - DAY_MS <= t <= now + future_days * DAY_MS + 60_000:
        raise AccountError(400, "시각을 확인해 주세요.", field)
    return t


def _date(value, field):
    if value is None or value == "":
        return None
    import followups
    if not isinstance(value, str) or not _DATE.match(value) or followups.real_date(value) is None:
        raise AccountError(400, "날짜를 확인해 주세요.", field)
    return value


# ---- 119 ----
def _call_fields(body, inc, now):
    body = body or {}
    return {
        "called_at": _time(body.get("calledAt"), inc, "calledAt", now),
        "ambulance": _choice(body.get("ambulance"), YES_NO_UNKNOWN, "ambulance"),
        "transported": _choice(body.get("transported"), YES_NO_UNKNOWN, "transported"),
        "hospital": _text(body.get("hospital"), HOSPITAL_MAX, "hospital"),
        "note": _text(body.get("note"), NOTE_MAX, "note"),
    }


def pressed(conn, user_id, incident_id, now=None):
    """119 전화 버튼을 누름: 사람마다 사고당 한 번만 기록하고 진행 기록에 남김 (통화 여부는 모름)."""
    now = _now() if now is None else now
    with db.transaction(conn):
        me, inc = _incident(conn, user_id, incident_id)
        row = conn.execute("SELECT id FROM incident_call_119 WHERE incident_id = ? AND caller_id = ? AND pressed_at IS NOT NULL",
                           (inc["id"], me["id"])).fetchone()
        if row:
            return
        conn.execute("""INSERT INTO incident_call_119 (incident_id, caller_id, pressed_at, prompt, entered_by, entered_at)
                        VALUES (?, ?, ?, 'pending', ?, ?)""", (inc["id"], me["id"], now, me["id"], now))
        conn.execute("INSERT INTO incident_log (incident_id, at, action, user_id) VALUES (?, ?, 'call119_pressed', ?)",
                     (inc["id"], now, me["id"]))


def answer_prompt(conn, user_id, incident_id, choice, details=None, now=None):
    """'119에 통화하셨나요?' 한 번만: called / not_called / skip. 사고가 끝난 뒤에만."""
    now = _now() if now is None else now
    if choice not in CALL_CHOICES:
        raise AccountError(400, "고른 값을 확인해 주세요.", "choice")
    with db.transaction(conn):
        me, inc = _incident(conn, user_id, incident_id)
        row = conn.execute("""SELECT * FROM incident_call_119 WHERE incident_id = ? AND caller_id = ? AND pressed_at IS NOT NULL""",
                           (inc["id"], me["id"])).fetchone()
        if not row or row["prompt"] != "pending":
            raise AccountError(409, "이미 답했어요.")
        if inc["status"] not in ("closed", "reported"):
            raise AccountError(409, "사고가 끝난 뒤에 여쭤볼게요.")
        if choice == "skip":
            conn.execute("UPDATE incident_call_119 SET prompt = 'skipped' WHERE id = ?", (row["id"],))
            return
        f = _call_fields(details, inc, now) if choice == "called" else dict.fromkeys(("called_at", "ambulance", "transported", "hospital", "note"))
        conn.execute("""UPDATE incident_call_119 SET prompt = 'answered', called = ?, called_at = ?, ambulance = ?, transported = ?,
                        hospital = ?, note = ?, entered_by = ?, entered_at = ? WHERE id = ?""",
                     ("yes" if choice == "called" else "no", f["called_at"], f["ambulance"], f["transported"], f["hospital"],
                      f["note"], me["id"], now, row["id"]))


def add_call(conn, user_id, incident_id, body, now=None):
    """사고 기록에서 직접 추가: 통화한 사람(그룹 구성원)을 고르고, 입력한 사람을 저장."""
    now = _now() if now is None else now
    body = body or {}
    with db.transaction(conn):
        me, inc = _incident(conn, user_id, incident_id)
        caller = _member(conn, inc["group_id"], body.get("callerId") or me["id"])
        called = _choice(body.get("called"), ("yes", "no"), "called") or "yes"
        f = _call_fields(body, inc, now)
        conn.execute("""INSERT INTO incident_call_119 (incident_id, caller_id, called, called_at, ambulance, transported, hospital,
                        note, entered_by, entered_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                     (inc["id"], caller, called, f["called_at"], f["ambulance"], f["transported"], f["hospital"], f["note"],
                      me["id"], now))


def _call_row(conn, user_id, record_id):
    row = conn.execute("SELECT * FROM incident_call_119 WHERE id = ?", (_int(record_id),)).fetchone()
    if not row:
        raise AccountError(404, "기록을 찾을 수 없어요.")
    me, inc = _incident(conn, user_id, row["incident_id"])
    return me, inc, row


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def update_call(conn, user_id, record_id, body, now=None):
    """고치기: 입력한 사람이나 통화한 사람만. 버튼을 누른 줄을 나중에 채우는 것도 여기서 (다시 묻지 않음)."""
    now = _now() if now is None else now
    body = body or {}
    with db.transaction(conn):
        me, inc, row = _call_row(conn, user_id, record_id)
        if me["id"] not in (row["entered_by"], row["caller_id"]):
            raise AccountError(403, "입력한 사람만 고칠 수 있어요.")
        # 보낸 칸만 바꾸고 나머지는 그대로 (2026-11-23 점검: 일부만 보내면 나머지가 지워졌음)
        merged = {"called": row["called"], "calledAt": row["called_at"], "ambulance": row["ambulance"],
                  "transported": row["transported"], "hospital": row["hospital"], "note": row["note"]}
        merged.update({k: v for k, v in body.items() if k in merged})
        body = merged
        called = _choice(body.get("called"), ("yes", "no"), "called")
        f = _call_fields(body, inc, now) if called != "no" else dict.fromkeys(("called_at", "ambulance", "transported", "hospital", "note"))
        conn.execute("""UPDATE incident_call_119 SET called = ?, called_at = ?, ambulance = ?, transported = ?, hospital = ?, note = ?,
                        prompt = CASE WHEN prompt = 'pending' THEN 'answered' ELSE prompt END, entered_at = ?
                        WHERE id = ?""",
                     (called, f["called_at"], f["ambulance"], f["transported"], f["hospital"], f["note"], now, row["id"]))
        # entered_by 는 처음 입력한 사람 그대로 (지우기 권한이 고친 사람에게 넘어가지 않게)


def delete_call(conn, user_id, record_id):
    """직접 추가한 기록만 지울 수 있음 (버튼을 누른 기록은 진행 기록과 맞추기 위해 남김)."""
    with db.transaction(conn):
        me, inc, row = _call_row(conn, user_id, record_id)
        if row["pressed_at"] is not None:
            raise AccountError(409, "119 버튼을 누른 기록은 지울 수 없어요. 내용을 고쳐 주세요.")
        if me["id"] != row["entered_by"]:
            raise AccountError(403, "입력한 사람만 지울 수 있어요.")
        conn.execute("DELETE FROM incident_call_119 WHERE id = ?", (row["id"],))


# ---- 진료 ----
def _care_fields(body, inc, now):
    body = body or {}
    tests = body.get("tests") or []
    if not isinstance(tests, list) or len(tests) > len(CARE_TESTS) or any(t not in CARE_TESTS for t in tests):
        raise AccountError(400, "검사를 확인해 주세요.", "tests")
    status = _choice(body.get("status"), CARE_STATUS, "status")
    if not status:
        raise AccountError(400, "진료를 받았는지 골라 주세요.", "status")
    return {
        "status": status,
        "visit_at": _time(body.get("visitAt"), inc, "visitAt", now, future_days=366),
        "place": _choice(body.get("place"), CARE_PLACES, "place"),
        "tests": json.dumps([t for t in CARE_TESTS if t in tests]),
        "clinician_note": _text(body.get("clinicianNote"), CLINICIAN_MAX, "clinicianNote"),
        "revisit_on": _date(body.get("revisitOn"), "revisitOn"),
    }


def _subject(conn, inc, subject_id):
    """진료받은 사람: 사고가 난 그룹의 구성원 (보통 그 집의 감지 대상자. 화면은 대상자를 먼저 보여 줌)."""
    row = conn.execute("SELECT id FROM users WHERE id = ? AND group_id = ?", (str(subject_id or ""), inc["group_id"])).fetchone()
    if not row:
        raise AccountError(400, "진료받은 사람을 골라 주세요.", "subjectId")
    return row["id"]


def add_care(conn, user_id, incident_id, body, now=None):
    now = _now() if now is None else now
    body = body or {}
    with db.transaction(conn):
        me, inc = _incident(conn, user_id, incident_id)
        subject = _subject(conn, inc, body.get("subjectId"))
        f = _care_fields(body, inc, now)
        conn.execute("""INSERT INTO incident_care (incident_id, subject_id, status, visit_at, place, tests, clinician_note, revisit_on,
                        entered_by, entered_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                     (inc["id"], subject, f["status"], f["visit_at"], f["place"], f["tests"], f["clinician_note"], f["revisit_on"],
                      me["id"], now, now))


def _care_row(conn, user_id, care_id):
    row = conn.execute("SELECT * FROM incident_care WHERE id = ?", (_int(care_id),)).fetchone()
    if not row:
        raise AccountError(404, "기록을 찾을 수 없어요.")
    me, inc = _incident(conn, user_id, row["incident_id"])
    if not can_see_care(conn, me["id"], row):
        raise AccountError(404, "기록을 찾을 수 없어요.")
    return me, inc, row


def update_care(conn, user_id, care_id, body, now=None):
    now = _now() if now is None else now
    with db.transaction(conn):
        me, inc, row = _care_row(conn, user_id, care_id)
        if me["id"] != row["entered_by"]:
            raise AccountError(403, "입력한 사람만 고칠 수 있어요.")
        f = _care_fields(body, inc, now)
        conn.execute("""UPDATE incident_care SET status = ?, visit_at = ?, place = ?, tests = ?, clinician_note = ?, revisit_on = ?,
                        updated_at = ? WHERE id = ?""",
                     (f["status"], f["visit_at"], f["place"], f["tests"], f["clinician_note"], f["revisit_on"], now, row["id"]))


def delete_care(conn, user_id, care_id):
    """입력한 사람, 그리고 진료받은 본인이 지울 수 있음 (자기 건강 정보)."""
    with db.transaction(conn):
        me, inc, row = _care_row(conn, user_id, care_id)
        if me["id"] not in (row["entered_by"], row["subject_id"]):
            raise AccountError(403, "입력한 사람이나 본인만 지울 수 있어요.")
        conn.execute("DELETE FROM incident_care WHERE id = ?", (row["id"],))


def can_see_care(conn, viewer_id, row):
    return viewer_id in (row["subject_id"], row["entered_by"]) or medications.consent(conn, row["subject_id"], "care_share")["granted"]


# ---- 화면에 보낼 것 ----
def for_incident(conn, inc, viewer_id):
    """사고 하나의 {calls119, care, call119Prompt}. 사고와 같은 그룹 사람에게만 불림."""
    calls = [{"id": r["id"], "callerId": r["caller_id"], "pressedAt": r["pressed_at"], "prompt": r["prompt"], "called": r["called"],
              "calledAt": r["called_at"], "ambulance": r["ambulance"], "transported": r["transported"], "hospital": r["hospital"],
              "note": r["note"], "enteredBy": r["entered_by"], "enteredAt": r["entered_at"]}
             for r in conn.execute("SELECT * FROM incident_call_119 WHERE incident_id = ? ORDER BY COALESCE(pressed_at, entered_at), id",
                                   (inc["id"],))]
    care = [{"id": r["id"], "subjectId": r["subject_id"], "status": r["status"], "visitAt": r["visit_at"], "place": r["place"],
             "tests": json.loads(r["tests"] or "[]"), "clinicianNote": r["clinician_note"], "revisitOn": r["revisit_on"],
             "enteredBy": r["entered_by"], "enteredAt": r["entered_at"], "updatedAt": r["updated_at"],
             "shared": r["subject_id"] != viewer_id and r["entered_by"] != viewer_id}
            for r in conn.execute("SELECT * FROM incident_care WHERE incident_id = ? ORDER BY COALESCE(visit_at, entered_at), id",
                                  (inc["id"],))
            if can_see_care(conn, viewer_id, r)]
    # 사고가 끝난 뒤 버튼을 누른 본인에게만 한 번 묻기
    prompt = inc["status"] in ("closed", "reported") and any(
        c["callerId"] == viewer_id and c["pressedAt"] is not None and c["prompt"] == "pending" for c in calls)
    return {"calls119": calls, "care": care, "call119Prompt": prompt}


def forget_in_transaction(conn, user_id):
    """그룹을 나가거나 내보내질 때: 그 사람이 진료받은 기록을 지움 (건강 정보)."""
    conn.execute("DELETE FROM incident_care WHERE subject_id = ?", (user_id,))
