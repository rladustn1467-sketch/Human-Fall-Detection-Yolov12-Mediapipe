"""Falls the camera missed and near falls, added by hand for the doctor's record (7단계).

Anyone in the group may add one for any member (사용자 결정 2026-11-20); the whole group sees them, like the incidents
the app detected. Only when, where (a short place) and whether it was a fall or a near fall are kept, with who entered
it; symptoms and care belong in the care records (3단계 rules). The person it is about, or whoever entered it, may
delete it. Leaving the group deletes the person's own entries.
"""
import re
import time

import db
from accounts import AccountError

KINDS = ("fall", "near_miss")
PLACE_MAX, NOTE_MAX = 40, 200
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def now_ms():
    return int(time.time() * 1000)


def _me(conn, user_id):
    me = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not me or not me["group_id"]:
        raise AccountError(404, "그룹이 없어요.")
    return me


def add(conn, user_id, body, now=None):
    now = now_ms() if now is None else now
    body = body if isinstance(body, dict) else {}
    with db.transaction(conn):
        me = _me(conn, user_id)
        subject = conn.execute("SELECT id FROM users WHERE id = ? AND group_id = ?",
                               (str(body.get("subjectId") or ""), me["group_id"])).fetchone()
        if not subject:
            raise AccountError(400, "누가 넘어졌는지 골라 주세요.", "subjectId")
        kind = body.get("kind")
        if kind not in KINDS:
            raise AccountError(400, "넘어졌는지, 넘어질 뻔했는지 골라 주세요.", "kind")
        day = body.get("date")
        import followups
        if not _DATE.match(str(day or "")) or followups.real_date(day) is None:
            raise AccountError(400, "날짜를 확인해 주세요.", "date")
        today = followups.kst_today(now).isoformat()   # 한국 날짜 기준
        if day > today or day < str(int(today[:4]) - 2) + today[4:]:
            raise AccountError(400, "최근 2년 안의 지난 날짜를 골라 주세요.", "date")
        place = _text(body.get("place"), PLACE_MAX, "place")
        note = _text(body.get("note"), NOTE_MAX, "note")
        conn.execute("""INSERT INTO manual_falls (group_id, subject_id, kind, occurred_on, place, note, entered_by, entered_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (me["group_id"], subject["id"], kind, day, place, note, me["id"], now))


def _text(value, limit, field):
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise AccountError(400, f"{limit}자까지 쓸 수 있어요.", field)
    return value.strip() or None


def delete(conn, user_id, record_id):
    with db.transaction(conn):
        me = _me(conn, user_id)
        try:
            rid = int(record_id)
        except (TypeError, ValueError):
            rid = -1
        row = conn.execute("SELECT * FROM manual_falls WHERE id = ? AND group_id = ?", (rid, me["group_id"])).fetchone()
        if not row:
            raise AccountError(404, "기록을 찾을 수 없어요.")
        if me["id"] not in (row["subject_id"], row["entered_by"]):
            raise AccountError(403, "넘어진 본인이나 입력한 사람만 지울 수 있어요.")
        conn.execute("DELETE FROM manual_falls WHERE id = ?", (rid,))


def for_group(conn, group_id):
    return [{"id": r["id"], "subjectId": r["subject_id"], "kind": r["kind"], "date": r["occurred_on"], "place": r["place"],
             "note": r["note"], "enteredBy": r["entered_by"], "enteredAt": r["entered_at"]}
            for r in conn.execute("SELECT * FROM manual_falls WHERE group_id = ? ORDER BY occurred_on DESC, id DESC", (group_id,))]


def forget_in_transaction(conn, user_id):
    conn.execute("DELETE FROM manual_falls WHERE subject_id = ?", (user_id,))
