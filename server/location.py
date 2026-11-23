"""Family location sharing (optional, off unless FD_LOCATION_SHARING=1). Separate from fall detection.

Rules (user decisions 2026-11-11, reports/가족 안심 위치 공유 설계.md, simplified for the school demo):
- Off by default. Each person turns their own sharing on (with consent) and off; no API changes anybody else's.
- Only people who share see the others who share in the same family group (the server checks the group on every
  read; group ids never come from the browser). Not sharing changes nothing else in the service.
- The share belongs to the login (session) that turned it on: only that phone sends positions.
- The phone sends its position only while the app is open (foreground). The server keeps ONE latest position per
  person (no history, no route) and deletes it when sharing stops, at logout (the share belongs to the login
  session: ON DELETE CASCADE), on leaving or being removed from the group (accounts._leave) and on withdrawal.
- A phone used as a fall detector for its owner ("이 휴대폰으로 감지하기", devices.self_user_id) cannot share: its
  position is the home's, not the person's. Pairing a phone that way ends the owner's sharing.
- Positions never go into /api/v2/state (polled by every family phone) or into logs; only GET /api/v2/family/locations
  returns them, to people who share themselves.
"""
import math
import os

from accounts import AccountError

UPLOAD_MIN_SECONDS = 5          # 이보다 자주 오면 저장하지 않고 넘김 (오류는 아님)
MAX_FIX_AGE_SECONDS = 600       # 폰이 알려 준 위치의 나이 상한 (그보다 오래된 위치는 받지 않음)
HIDE_AFTER_SECONDS = 24 * 3600  # 이보다 오래된 위치는 보여 주지 않고 지움
MAX_ACCURACY_M = 100_000


def enabled():
    return os.environ.get("FD_LOCATION_SHARING", "").strip().lower() in ("1", "true", "yes", "on")


def _group(conn, user_id):
    row = conn.execute("SELECT group_id FROM users WHERE id = ?", (user_id,)).fetchone()
    return row["group_id"] if row else None


def _share(conn, user_id, now):
    """The person's share, only while it belongs to their current group and a live login session."""
    return conn.execute("""SELECT s.*, l.received_at FROM location_shares s
                           JOIN users u ON u.id = s.user_id AND u.group_id = s.group_id
                           JOIN sessions se ON se.token_hash = s.session_hash
                           LEFT JOIN live_locations l ON l.user_id = s.user_id
                           WHERE s.user_id = ? AND se.expires_at > ?""", (user_id, now)).fetchone()


def is_detector_phone_owner(conn, user_id):
    return conn.execute("SELECT 1 FROM devices WHERE self_user_id = ?", (user_id,)).fetchone() is not None


def status(conn, user_id, session_hash, now):
    """thisDevice: the share was turned on with this login (this phone sends the position; another one would be refused)."""
    s = _share(conn, user_id, now)
    return {"enabled": True, "sharing": s is not None, "thisDevice": bool(s and s["session_hash"] == session_hash),
            "startedAt": int(s["started_at"] * 1000) if s else None,
            "lastSentAt": int(s["received_at"] * 1000) if s and s["received_at"] else None,
            "detectorPhone": is_detector_phone_owner(conn, user_id), "inGroup": _group(conn, user_id) is not None}


def start(conn, user_id, session_hash, agree, now):
    if agree is not True:
        raise AccountError(400, "위치 공유에 동의해야 켤 수 있어요.", "agree")
    group_id = _group(conn, user_id)
    if not group_id:
        raise AccountError(409, "가족 그룹에 들어간 뒤 켤 수 있어요.")
    if is_detector_phone_owner(conn, user_id):
        raise AccountError(409, "이 휴대폰을 낙상 감지 기기로 쓰는 중이라 위치 공유를 켤 수 없어요.")
    # 다시 켜면 이전 위치는 지움 (새로 받은 위치만 보이도록)
    conn.execute("DELETE FROM location_shares WHERE user_id = ?", (user_id,))
    conn.execute("""INSERT INTO location_shares (user_id, group_id, session_hash, started_at, agreed_at)
                    VALUES (?, ?, ?, ?, ?)""", (user_id, group_id, session_hash, now, now))


def stop(conn, user_id):
    """Turn the person's own sharing off; their stored position goes with it (CASCADE)."""
    conn.execute("DELETE FROM location_shares WHERE user_id = ?", (user_id,))


def _number(value, low, high, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not low <= value <= high:
        raise AccountError(400, "위치 값이 올바르지 않아요.", field)
    return float(value)


def update(conn, user_id, session_hash, lat, lng, accuracy, age_ms, now):
    """Store the person's latest position (overwrites), only from the login that turned sharing on.
    Returns False when it came too soon and was skipped."""
    s = _share(conn, user_id, now)
    if not s:
        raise AccountError(409, "위치 공유가 꺼져 있어요.")
    if s["session_hash"] != session_hash:
        raise AccountError(409, "다른 기기에서 위치를 공유하고 있어요.")
    lat = _number(lat, -90, 90, "lat")
    lng = _number(lng, -180, 180, "lng")
    accuracy = None if accuracy is None else _number(accuracy, 0, MAX_ACCURACY_M, "accuracy")
    age = 0.0 if age_ms is None else _number(age_ms, 0, 10 ** 9, "ageMs") / 1000
    if age > MAX_FIX_AGE_SECONDS:
        raise AccountError(400, "너무 오래된 위치예요.", "ageMs")
    if s["received_at"] is not None and now - s["received_at"] < UPLOAD_MIN_SECONDS:
        return False
    conn.execute("""INSERT INTO live_locations (user_id, lat, lng, accuracy, captured_at, received_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET lat = excluded.lat, lng = excluded.lng,
                        accuracy = excluded.accuracy, captured_at = excluded.captured_at,
                        received_at = excluded.received_at""",
                 (user_id, round(lat, 5), round(lng, 5), None if accuracy is None else round(accuracy),
                  now - age, now))
    return True


def family(conn, user_id, now):
    """Positions of the people sharing in the viewer's group, only if the viewer shares too."""
    if not _share(conn, user_id, now):
        return {"sharing": False, "people": []}
    group_id = _group(conn, user_id)
    conn.execute("""DELETE FROM live_locations WHERE received_at < ?
                    AND user_id IN (SELECT user_id FROM location_shares WHERE group_id = ?)""",
                 (now - HIDE_AFTER_SECONDS, group_id))
    rows = conn.execute("""SELECT s.user_id, u.name, l.lat, l.lng, l.accuracy, l.captured_at
                           FROM location_shares s
                           JOIN users u ON u.id = s.user_id AND u.group_id = s.group_id
                           JOIN sessions se ON se.token_hash = s.session_hash
                           LEFT JOIN live_locations l ON l.user_id = s.user_id
                           WHERE s.group_id = ? AND se.expires_at > ?
                           ORDER BY s.started_at""", (group_id, now)).fetchall()
    people = []
    for r in rows:
        has = r["lat"] is not None
        people.append({"id": r["user_id"], "name": r["name"], "me": r["user_id"] == user_id,
                       "lat": r["lat"] if has else None, "lng": r["lng"] if has else None,
                       "accuracy": r["accuracy"] if has else None,
                       "updatedAt": int(r["captured_at"] * 1000) if has else None})
    return {"sharing": True, "people": people}
