"""Fall incidents of the new web app (/app/next), handled by the server (D stage).

The model is the one store.js used in test mode (Genspark design), now kept in SQLite (db.py migration 6):
  detected     a fall was detected; only the detection targets of that home see it (60 s to answer)
  no_response  nobody answered in 60 s -> the family is alerted, automatic report 180 s later
  help         a target asked for help -> the family is alerted, automatic report 180 s after the first request
  checking     a family member took over ('확인했어요, 제가 처리할게요') -> automatic report stopped
  closed       the target said '괜찮아요' (result self) or the checking member closed it (result family)
  reported     119 report SIMULATION (result reported / auto_reported). Nothing is ever sent to 119.

Every way a fall can come in uses create(): the device API (F stage), the old /api/events bridge
(legacy_devices.py, only for devices an administrator registered) and the developer fall (copy servers only).
Times are server milliseconds; the state holds only reference times and the screen computes remaining time.
Actions run inside BEGIN IMMEDIATE and re-read the incident, so when several family members press at once
the first valid press wins and the others get 409 with the current state.
Names are not stored: logs and notifications keep user ids and the sentences are made when the state is sent.
"""
import secrets
import time

import alerts
import care
import followups
import posture as posture_mod
import db
import injury
import medications
from accounts import AccountError

SELF_WINDOW_MS = 60_000     # 낙상자 응답 대기
INJURY_CLOSE_MS = 10 * 60_000   # '괜찮아요' 뒤 부상 질문을 끝내지 않으면 이만큼 뒤 미완료로 종료 (결정 14)
AUTO_REPORT_MS = 180_000    # 가족 알림(무응답·도움 요청) 후 자동 신고(모의)까지
LATE_MS = 5_000             # 예정 시각보다 이만큼 넘게 늦게 처리되면 (서버가 꺼져 있었음 등) 기록에 표시
CHECKING_REMIND_MS = 30 * 60_000   # 확인 중이 이만큼 이어질 때마다 확인 중인 가족에게 다시 알림 (사용자 결정 2026-10-29)
CHECKING_STALE_MS = 15 * 60_000    # '제가 확인할게요' 뒤 이만큼 끝나지 않으면 다른 가족에게 알리고 대신 맡을 수 있게 (UX 점검 필5, 2026-12-04)
TERMINAL = ("closed", "reported")
OPEN_STATUSES = ("detected", "no_response", "help", "checking")
LOCATION_MAX = 20
STATE_INCIDENT_LIMIT = 200  # 화면에 보내는 사고 수 (진행 중 + 최근 것)
STATE_NOTIF_LIMIT = 60
REPORT_KIND = "simulation"  # 실제 119 신고 기능은 없음. 기록만 남기고 어디에도 연락하지 않음 (화면에는 늘 '모의 119', 사용자 결정 2026-12-03)


def now_ms():
    return int(time.time() * 1000)


def _new_id():
    return f"inc_{secrets.token_hex(8)}"


def clean_location(value):
    location = " ".join(value.split()) if isinstance(value, str) else ""
    if not location or len(location) > LOCATION_MAX:
        raise AccountError(400, f"위치 이름을 1~{LOCATION_MAX}자로 입력해 주세요.", "location")
    return location


# ---- 사람 ----
def _victims(conn, home_id):
    """Detection targets linked to the home (the people the screen calls 'victim')."""
    return [r["id"] for r in conn.execute(
        """SELECT u.id FROM users u JOIN home_members hm ON hm.user_id = u.id
           WHERE hm.home_id = ? AND u.is_target = 1 ORDER BY hm.linked_at""", (home_id,))]


def _members(conn, group_id):
    return [r["id"] for r in conn.execute("SELECT id FROM users WHERE group_id = ? ORDER BY created_at", (group_id,))]


def _log(conn, incident_id, at, action, user_id=None, n=None, late=False):
    conn.execute("INSERT INTO incident_log (incident_id, at, action, user_id, n, late) VALUES (?, ?, ?, ?, ?, ?)",
                 (incident_id, at, action, user_id, n, 1 if late else 0))


def _touch(conn, incident_id, now):
    conn.execute("UPDATE incidents SET updated_at = ? WHERE id = ?", (now, incident_id))


# ---- 사고 만들기 (모든 경로 공통) ----
def create(conn, home_id, location, source, source_ref=None, dedupe_key=None, now=None, detected_at=None):
    """Create a fall incident for a home, or return the one already open there.

    Returns (incident_id, created). The same dedupe_key (e.g. a retried event) never makes a second incident,
    and a home has at most one open incident: a new detection while one is open is logged on it, and while a
    family member is checking it the family is alerted again (in-app + push; user decision 2026-10-29).
    """
    now = now_ms() if now is None else now
    detected_at = now if detected_at is None else detected_at
    location = clean_location(location)
    with db.transaction(conn):
        home = conn.execute("SELECT id, group_id FROM homes WHERE id = ?", (home_id,)).fetchone()
        if not home:
            raise AccountError(404, "집을 찾을 수 없어요.", "home")
        if dedupe_key:
            row = conn.execute("""SELECT id FROM incidents WHERE dedupe_key = ?
                                  UNION ALL SELECT incident_id FROM incident_redetections WHERE dedupe_key = ?""",
                               (dedupe_key, dedupe_key)).fetchone()
            if row:
                return row[0], False
        open_row = conn.execute(f"SELECT * FROM incidents WHERE home_id = ? AND status IN ({_marks(OPEN_STATUSES)})",
                                (home_id, *OPEN_STATUSES)).fetchone()
        if open_row:
            if dedupe_key:
                conn.execute("INSERT INTO incident_redetections (dedupe_key, incident_id, at) VALUES (?, ?, ?)",
                             (dedupe_key, open_row["id"], now))
            _log(conn, open_row["id"], now, "redetected")
            _touch(conn, open_row["id"], now)
            if open_row["status"] == "checking":
                n = conn.execute("SELECT COUNT(*) FROM incident_log WHERE incident_id = ? AND action = 'redetected'",
                                 (open_row["id"],)).fetchone()[0]
                family = _family(conn, open_row)
                _notify(conn, open_row, family, "redetected", None, now, n=n)
                _push(conn, open_row, family, "redetected", now, n=n)
            return open_row["id"], False
        incident_id = _new_id()
        conn.execute("""INSERT INTO incidents (id, group_id, home_id, source, source_ref, dedupe_key, location,
                                               detected_at, status, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'detected', ?)""",
                     (incident_id, home["group_id"], home_id, source, source_ref, dedupe_key, location, detected_at, now))
        _log(conn, incident_id, detected_at, "detected")
        # 감지 대상자마다 그때의 출혈 관련 약 여부와 공유 동의를 남김 (가족에게 보일지는 볼 때 다시 확인, medications.py)
        medications.snapshot_in_transaction(conn, incident_id, _victims(conn, home_id))
        # 감지 폰이 보낸 낙상이면 그 폰이 바로 부상 질문을 띄움 (2-2단계). 본인 폰은 30초 뒤부터 함께
        if source == "device":
            injury.start_in_transaction(conn, incident_id, detected_at, "device")
        # 처음 감지 푸시는 그 집의 감지 대상자에게만 (가족은 60초 무응답·도움 요청 때)
        import push   # 보내기는 서버의 백그라운드 작업이 따로 (push.py)
        push.queue(conn, incident_id, home["group_id"], _victims(conn, home_id), "detected", now)
        return incident_id, True


def add_photo(conn, incident_id, photo_id, now=None):
    """Link a saved silhouette photo (images/{photo_id}.jpg) to an incident. A retried event links it only once."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        conn.execute("INSERT OR IGNORE INTO incident_photos (photo_id, incident_id, at) VALUES (?, ?, ?)",
                     (photo_id, incident_id, now))


PHOTO_KEEP_MS = 14 * 24 * 3600 * 1000   # 끝난 사고의 사진 보관 기간 (사용자 결정 2026-10-29)


def expire_photos(conn, now=None, keep_ms=PHOTO_KEEP_MS):
    """Unlink the photos of incidents that ended (closed or reported) at least keep_ms ago and return their ids,
    so the caller can delete the files. Open incidents keep their photos, also while a family member is checking
    ('checking'): only ended incidents have closed_at. The incident record itself stays."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        ids = [r["photo_id"] for r in conn.execute(
            """SELECT p.photo_id FROM incident_photos p JOIN incidents i ON i.id = p.incident_id
               WHERE i.closed_at IS NOT NULL AND i.closed_at + ? <= ? ORDER BY p.at""", (keep_ms, now))]
        conn.executemany("DELETE FROM incident_photos WHERE photo_id = ?", [(i,) for i in ids])
    return ids


def check_photo(conn, user_id, incident_id, photo_id):
    """Raise 404 unless the photo belongs to an incident of the user's own group (other groups: same as missing)."""
    _load(conn, user_id, incident_id)
    if not conn.execute("SELECT 1 FROM incident_photos WHERE photo_id = ? AND incident_id = ?",
                        (str(photo_id or ""), incident_id)).fetchone():
        raise AccountError(404, "사진을 찾을 수 없어요.")


def _marks(values):
    return ",".join("?" * len(values))


# ---- 시간 경과 (서버 감시 작업이 1초마다 부름) ----
def tick(conn, now=None):
    """Apply the time-based steps that are due: 60 s without answer, automatic report (simulation).
    Uses the stored reference times, so after a restart the steps happen with their original times."""
    now = now_ms() if now is None else now
    changed = 0
    due = conn.execute(
        """SELECT id FROM incidents
           WHERE (status = 'detected' AND self_ok_at IS NULL AND detected_at + ? <= ?)
              OR (self_ok_at IS NOT NULL AND self_ok_at + ? <= ? AND status NOT IN ('closed', 'reported')
                  AND EXISTS (SELECT 1 FROM incident_injury_checks c WHERE c.incident_id = incidents.id AND c.state = 'asking'))
              OR (status IN ('no_response', 'help') AND auto_report_at IS NOT NULL AND auto_report_at <= ?)
              OR (status = 'checking' AND checked_at + ? <= ?)
              OR (status = 'checking' AND checked_at + ? <= ?)
              OR (status = 'checking' AND NOT EXISTS (SELECT 1 FROM users u WHERE u.id = incidents.checked_by
                                                      AND u.group_id = incidents.group_id))""",
        (SELF_WINDOW_MS, now, INJURY_CLOSE_MS, now, now, CHECKING_REMIND_MS, now, CHECKING_STALE_MS, now)).fetchall()
    for row in due:
        try:   # 사고 하나의 오류가 다른 집의 시간 처리를 막지 않게 사고마다 따로 처리
            changed += _tick_one(conn, row["id"], now)
        except Exception as e:
            print(f"[incidents] 사고 {row['id']} 시간 처리 오류 (다른 사고는 계속): {type(e).__name__}: {e}")
    return changed


def _tick_one(conn, incident_id, now):
    changed = 0
    with db.transaction(conn):
        inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        if inc is None or inc["status"] in TERMINAL:
            return 0
        if inc["self_ok_at"] is not None and inc["self_ok_at"] + INJURY_CLOSE_MS <= now:
            import injury
            check = injury.check_of(conn, inc["id"])
            if check and check["state"] == "asking":   # '괜찮아요' 뒤 10분 동안 질문을 끝내지 않음 → 미완료로 종료 (결정 14)
                injury.expire_in_transaction(conn, inc, now)
                changed += 1
                # 도움 요청 중이면 닫히지 않으므로 같은 차례에 모의 신고 시간도 봄 (2026-11-23 점검)
                inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
                if inc["status"] in TERMINAL:
                    return changed
        if inc["status"] == "checking" and _checker_gone(conn, inc):
            _give_back_to_family(conn, inc, now)
            return 1
        if inc["status"] == "detected" and inc["self_ok_at"] is None and inc["detected_at"] + SELF_WINDOW_MS <= now:
            notified = inc["detected_at"] + SELF_WINDOW_MS
            conn.execute("""UPDATE incidents SET status = 'no_response', family_notified_at = ?, auto_report_at = ?,
                            updated_at = ? WHERE id = ?""", (notified, notified + AUTO_REPORT_MS, now, inc["id"]))
            _log(conn, inc["id"], notified, "no_response", late=now - notified > LATE_MS)
            _notify_family(conn, inc, "family_alert", None, now, sms=True)
            _push(conn, inc, _family(conn, inc), "family_alert", now)
            changed += 1
            inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        if inc["status"] in ("no_response", "help") and inc["auto_report_at"] and inc["auto_report_at"] <= now:
            at = inc["auto_report_at"]
            _report(conn, inc, "auto", at, _victims(conn, inc["home_id"]), "auto_reported", late=now - at > LATE_MS)
            _notify(conn, inc, _members(conn, inc["group_id"]), "auto_reported", None, now, sms=True)
            _push(conn, inc, _members(conn, inc["group_id"]), "auto_reported", now)
            changed += 1
        if inc["status"] == "checking" and _checking_reminder(conn, inc, now):
            changed += 1
        if inc["status"] == "checking" and _checking_stale(conn, inc, now):
            changed += 1
    return changed


def _checker_gone(conn, inc):
    return conn.execute("SELECT 1 FROM users WHERE id = ? AND group_id = ?",
                        (inc["checked_by"], inc["group_id"])).fetchone() is None


def _give_back_to_family(conn, inc, now):
    """The member who took over left the group or withdrew: the incident waits for the family again (no_response or
    help), with a new automatic report time, so that the others can take over (감사 2026-11-04 N-1, N-5)."""
    asked = conn.execute("SELECT 1 FROM incident_help WHERE incident_id = ? LIMIT 1", (inc["id"],)).fetchone()
    n = conn.execute("SELECT COUNT(*) FROM incident_log WHERE incident_id = ? AND action = 'checker_left'",
                     (inc["id"],)).fetchone()[0] + 1
    conn.execute("""UPDATE incidents SET status = ?, checked_by = NULL, checked_at = NULL, auto_report_at = ?,
                    updated_at = ? WHERE id = ?""", ("help" if asked else "no_response", now + AUTO_REPORT_MS, now, inc["id"]))
    _log(conn, inc["id"], now, "checker_left", None, n)
    _notify_family(conn, inc, "checker_left", None, now, n=n, sms=True)
    _push(conn, inc, _family(conn, inc), "family_alert", now, n=n)   # 푸시는 '응답 없음' 문장과 같음


def _checking_reminder(conn, inc, now):
    """Every CHECKING_REMIND_MS of checking: remind the member who is checking (in-app + push). After a long
    server stop only the latest reminder is sent (no burst of old ones). Returns True when one was sent."""
    due = (now - inc["checked_at"]) // CHECKING_REMIND_MS
    done = conn.execute("""SELECT COALESCE(MAX(n), 0) FROM incident_log
                           WHERE incident_id = ? AND action = 'checking_reminder' AND at >= ?""",
                        (inc["id"], inc["checked_at"])).fetchone()[0]   # 지금 맡은 사람이 맡은 뒤의 알림만 셈
    if due <= done:
        return False
    at = inc["checked_at"] + due * CHECKING_REMIND_MS
    _log(conn, inc["id"], at, "checking_reminder", inc["checked_by"], due, late=now - at > LATE_MS)
    _notify(conn, inc, [inc["checked_by"]], "checking_reminder", None, now, n=due)
    _push(conn, inc, [inc["checked_by"]], "checking_reminder", now, n=due)
    return True


def _checking_stale(conn, inc, now):
    """15 minutes after a member took over without ending it: tell the other members once (per take-over) that it is
    still open, so that someone else can take over (UX 점검 필5). The member checking keeps the 30-minute reminders."""
    if now - inc["checked_at"] < CHECKING_STALE_MS:
        return False
    if conn.execute("SELECT 1 FROM incident_log WHERE incident_id = ? AND action = 'checking_stale' AND at >= ?",
                    (inc["id"], inc["checked_at"])).fetchone():
        return False
    at = inc["checked_at"] + CHECKING_STALE_MS
    n = conn.execute("SELECT COUNT(*) FROM incident_log WHERE incident_id = ? AND action = 'checking_stale'",
                     (inc["id"],)).fetchone()[0] + 1
    _log(conn, inc["id"], at, "checking_stale", inc["checked_by"], n, late=now - at > LATE_MS)
    others = [u for u in _members(conn, inc["group_id"]) if u != inc["checked_by"]]
    _notify(conn, inc, others, "checking_stale", inc["checked_by"], now, n=n)
    _push(conn, inc, others, "checking_stale", now, n=n)
    return True


# ---- 사람이 누르는 동작 ----
def _load(conn, user_id, incident_id):
    me = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not me:
        raise AccountError(401, "로그인이 필요해요. 다시 로그인해 주세요.")
    inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (str(incident_id or ""),)).fetchone()
    # 다른 그룹의 사고는 없는 사고와 똑같이 답함
    if not inc or not me["group_id"] or inc["group_id"] != me["group_id"]:
        raise AccountError(404, "사고를 찾을 수 없어요.")
    return me, inc


def _ended(inc):
    if inc["status"] in TERMINAL:
        raise AccountError(409, "이미 신고되었거나 종료된 사고예요.")


def _response_for(inc, now):
    if inc["response"]:
        return inc["response"]
    return "within60" if now - inc["detected_at"] < SELF_WINDOW_MS else "after60"


def _terminate(conn, inc, status, result, by, at, response):
    # 사고가 끝나면 아직 묻는 중이던 부상 확인은 '미완료'로 (답하지 않은 항목은 정상으로 보지 않음)
    conn.execute("UPDATE incident_injury_checks SET state = 'incomplete', ended_at = ? WHERE incident_id = ? AND state = 'asking'",
                 (at, inc["id"]))
    conn.execute("""UPDATE incidents SET status = ?, result = ?, closed_at = ?, closed_by = ?, auto_report_at = NULL,
                    response = ?, report_kind = ?, updated_at = ? WHERE id = ?""",
                 (status, result, at, by, response or "none", REPORT_KIND if status == "reported" else None,
                  max(at, now_ms()), inc["id"]))
    # 끝난 사고는 모두 24·48·72시간 확인을 예약 (followups.py, 사용자 결정 2026-11-16)
    followups.start_in_transaction(conn, inc, at)


def _report(conn, inc, by, at, target_ids, result, late=False):
    conn.execute("DELETE FROM incident_targets WHERE incident_id = ?", (inc["id"],))
    conn.executemany("INSERT INTO incident_targets (incident_id, user_id) VALUES (?, ?)",
                     [(inc["id"], uid) for uid in target_ids])
    conn.execute("UPDATE incidents SET reported_by = ?, reported_at = ? WHERE id = ?", (by, at, inc["id"]))
    _terminate(conn, inc, "reported", result, by, at, inc["response"])
    _log(conn, inc["id"], at, result, None if by == "auto" else by, late=late)


def self_ok(conn, user_id, incident_id, now=None):
    """E-01 '괜찮아요' (only a detection target of that home).

    2026-11-16 (사용자 결정 9): this alone no longer closes the incident. It records the answer time - so the 60-second
    family alert does not go out - stops a running simulated-report countdown (as closing did before) and starts the
    injury questions (injury.py). The incident closes when they end without a warning answer, or 10 minutes later."""
    import injury
    now = now_ms() if now is None else now
    with db.transaction(conn):
        me, inc = _load(conn, user_id, incident_id)
        if me["id"] not in _victims(conn, inc["home_id"]):
            raise AccountError(403, "이 집의 감지 대상자만 응답할 수 있어요.")
        _ended(inc)
        if inc["self_ok_at"] is not None:
            return   # 두 번 누름
        # 도움 요청 중이면 (버튼·위험 답·감지 폰) '괜찮아요'가 모의 신고 시간을 지우지 않음: 위험 신호를 '괜찮음'으로 덮지 않기 위해
        keep = inc["status"] == "help"
        conn.execute("""UPDATE incidents SET self_ok_at = ?, response = ?, auto_report_at = CASE WHEN ? THEN auto_report_at END,
                        updated_at = ? WHERE id = ?""", (now, _response_for(inc, now), int(keep), now, inc["id"]))
        _log(conn, inc["id"], now, "self_ok", me["id"])
        injury.start_in_transaction(conn, inc["id"], now)
        if inc["family_notified_at"]:
            _notify_family(conn, inc, "self_ok", me["id"], now)


def close_self_in_transaction(conn, inc, user_id, now, action):
    """Close after the injury questions (injury_done) or 10 minutes after '괜찮아요' (injury_incomplete): result 'self'."""
    inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (inc["id"],)).fetchone()
    if inc["status"] in TERMINAL:
        return
    # 2026-11-23 점검: 도움을 요청했거나(버튼·위험 답·감지 폰 '도와줘') 가족이 확인 중이면 질문이 끝나도 닫지 않음.
    # 가족이 처리하거나 모의 신고 시간이 끝날 때까지 그대로 (질문 결과만 기록)
    if inc["status"] in ("help", "checking"):
        _log(conn, inc["id"], now, action, user_id)
        return
    by = user_id or conn.execute("SELECT user_id FROM incident_log WHERE incident_id = ? AND action = 'self_ok' ORDER BY id DESC LIMIT 1",
                                 (inc["id"],)).fetchone()
    by = by if isinstance(by, str) or by is None else by[0]
    _terminate(conn, inc, "closed", "self", by, now, inc["response"] or _response_for(inc, now))
    _log(conn, inc["id"], now, action, by)
    if inc["family_notified_at"]:
        _notify_family(conn, inc, action, by, now)
    else:
        # 2026-12-04 (UX 점검 필4): 가족에게 알리기 전에 '괜찮아요'와 질문만으로 끝나도 가족이 알게 함 (보통 알림)
        quiet = "quiet_closed" if action == "injury_done" else "quiet_incomplete"
        _notify_family(conn, inc, quiet, by, now)
        _push(conn, inc, _family(conn, inc), "fall_summary", now)


def raise_help_in_transaction(conn, inc, user_id, now, kind="injury_red"):
    """A warning answer in the injury questions: like '도움이 필요해요' - the family is alerted and the simulated report
    countdown runs (180 s). While a family member is checking, that member is told instead."""
    inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (inc["id"],)).fetchone()
    if inc["status"] in TERMINAL:
        return
    if inc["status"] == "checking":
        _log(conn, inc["id"], now, kind, user_id)
        _notify(conn, inc, [inc["checked_by"]], kind, user_id, now)
        _push(conn, inc, [inc["checked_by"]], "help", now)
        return
    first_alert = inc["status"] == "detected"
    if first_alert:
        conn.execute("""UPDATE incidents SET status = 'help', family_notified_at = ?, auto_report_at = ?, updated_at = ?
                        WHERE id = ?""", (now, now + AUTO_REPORT_MS, now, inc["id"]))
    else:
        conn.execute("""UPDATE incidents SET status = 'help', auto_report_at = COALESCE(auto_report_at, ?), updated_at = ?
                        WHERE id = ?""", (now + AUTO_REPORT_MS, now, inc["id"]))
    _log(conn, inc["id"], now, kind, user_id)
    _notify_family(conn, inc, kind, user_id, now, sms=first_alert)
    _push(conn, inc, _family(conn, inc), "help", now)   # 휴대폰 알림 종류는 '도움 요청'과 같음 (DB 규칙의 종류 목록)


def self_help(conn, user_id, incident_id, now=None):
    """E-01 '도움이 필요해요'. Pressing again keeps the first deadline (180 s from the first request)."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        me, inc = _load(conn, user_id, incident_id)
        if me["id"] not in _victims(conn, inc["home_id"]):
            raise AccountError(403, "이 집의 감지 대상자만 응답할 수 있어요.")
        _ended(inc)
        if inc["status"] == "checking":
            raise AccountError(409, "가족이 이미 확인하고 있어요.")
        conn.execute("INSERT INTO incident_help (incident_id, at, user_id) VALUES (?, ?, ?)", (inc["id"], now, me["id"]))
        n = conn.execute("SELECT COUNT(*) FROM incident_help WHERE incident_id = ?", (inc["id"],)).fetchone()[0]
        first_alert = inc["status"] == "detected"
        if first_alert:
            conn.execute("""UPDATE incidents SET status = 'help', family_notified_at = ?, auto_report_at = ?
                            WHERE id = ?""", (now, now + AUTO_REPORT_MS, inc["id"]))
        else:
            # '괜찮아요'가 시간을 지운 뒤 다시 도움 요청이면 다시 시작 (이미 있으면 처음 시각 그대로)
            conn.execute("UPDATE incidents SET status = 'help', auto_report_at = COALESCE(auto_report_at, ?) WHERE id = ?",
                         (now + AUTO_REPORT_MS, inc["id"]))
        conn.execute("UPDATE incidents SET response = ?, updated_at = ? WHERE id = ?",
                     (_response_for(inc, now), now, inc["id"]))
        _log(conn, inc["id"], now, "help", me["id"], n)
        injury.start_in_transaction(conn, inc["id"], now)   # 도움 요청 뒤에도 부상 질문을 이어서 (답은 가족에게 보임)
        # 문자는 가족에게 처음 알릴 때만 (무응답 알림을 이미 보냈으면 앱 알림만)
        _notify_family(conn, inc, "help", me["id"], now, n=n, sms=first_alert)
        if n == 1:   # 푸시는 첫 도움 요청 때 (다시 누르면 앱 알림만)
            _push(conn, inc, _family(conn, inc), "help", now)
        return n


def take_over(conn, user_id, incident_id, now=None):
    """E-02/E-03 '확인했어요, 제가 처리할게요' (a family member). Stops the automatic report."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        me, inc = _load(conn, user_id, incident_id)
        if me["id"] in _victims(conn, inc["home_id"]):
            raise AccountError(403, "낙상 대상자는 '괜찮아요' 또는 '도움이 필요해요'로 응답해 주세요.")
        _ended(inc)
        retake = False
        if inc["status"] == "checking":
            if inc["checked_by"] == me["id"]:
                return
            if now - inc["checked_at"] < CHECKING_STALE_MS:
                raise AccountError(409, "이미 다른 가족이 확인하고 있어요.")
            retake = True   # 15분 넘게 끝나지 않은 확인은 다른 가족이 대신 맡을 수 있음 (UX 점검 필5)
        if inc["status"] == "detected":
            raise AccountError(409, "아직 가족 알림 전이에요.")
        conn.execute("""UPDATE incidents SET status = 'checking', checked_by = ?, checked_at = ?, auto_report_at = NULL,
                        updated_at = ? WHERE id = ?""", (me["id"], now, now, inc["id"]))
        _log(conn, inc["id"], now, "retaken" if retake else "checked", me["id"])
        _notify(conn, inc, [u for u in _members(conn, inc["group_id"]) if u != me["id"]], "retaken" if retake else "checked",
                me["id"], now)


def close_checked(conn, user_id, incident_id, now=None):
    """E-06 '괜찮은 걸 확인했어요 (종료)' (only the member who is checking)."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        me, inc = _load(conn, user_id, incident_id)
        _ended(inc)
        if inc["status"] != "checking" or inc["checked_by"] != me["id"]:
            raise AccountError(409, "확인 중인 가족만 종료할 수 있어요.")
        _terminate(conn, inc, "closed", "family", me["id"], now, inc["response"])
        _log(conn, inc["id"], now, "closed", me["id"])
        _notify(conn, inc, [u for u in _members(conn, inc["group_id"]) if u != me["id"]], "closed", me["id"], now)


def false_alarm(conn, user_id, incident_id, now=None):
    """'잘못 감지됐어요' during an incident (UX 점검 권1, 2026-12-04): the person of that home, or a family member (while a
    member is checking: only that member, or anyone after CHECKING_STALE_MS). Ends the incident as closed with the false
    alarm recorded (result stays 'self'/'family' by who pressed; the DB result list is not changed). No follow-up checks.
    The others are told; those who already got the family alert also get a normal push."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        me, inc = _load(conn, user_id, incident_id)
        _ended(inc)
        victim = me["id"] in _victims(conn, inc["home_id"])
        if inc["status"] == "checking" and inc["checked_by"] != me["id"] and now - inc["checked_at"] < CHECKING_STALE_MS:
            raise AccountError(409, "다른 가족이 확인하고 있어요. 그 가족이 끝낼 수 있어요.")
        conn.execute("UPDATE incidents SET false_alarm_by = ?, false_alarm_at = ? WHERE id = ?", (me["id"], now, inc["id"]))
        conn.execute("UPDATE incident_injury_checks SET state = 'incomplete', ended_at = ? WHERE incident_id = ? AND state = 'asking'",
                     (now, inc["id"]))
        conn.execute("""UPDATE incidents SET status = 'closed', result = ?, closed_at = ?, closed_by = ?, auto_report_at = NULL,
                        response = ?, updated_at = ? WHERE id = ?""",
                     ("self" if victim else "family", now, me["id"], _response_for(inc, now) if victim else (inc["response"] or "none"),
                      now, inc["id"]))
        _log(conn, inc["id"], now, "false_alarm", me["id"])
        others = [u for u in _members(conn, inc["group_id"]) if u != me["id"]]
        _notify(conn, inc, others, "false_alarm", me["id"], now)
        if inc["family_notified_at"]:
            _push(conn, inc, [u for u in _family(conn, inc) if u != me["id"]], "false_alarm", now)


def report(conn, user_id, incident_id, target_ids=None, now=None):
    """E-05 '전송': record a 119 report SIMULATION. target_ids: detection targets of that home (empty = all)."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        me, inc = _load(conn, user_id, incident_id)
        _ended(inc)
        victims = _victims(conn, inc["home_id"])
        chosen = [str(t) for t in (target_ids or [])] if isinstance(target_ids, (list, tuple)) else []
        if any(t not in victims for t in chosen):
            raise AccountError(400, "낙상 대상자를 다시 선택해 주세요.", "targets")
        targets = list(dict.fromkeys(chosen)) or victims
        _report(conn, inc, me["id"], now, targets, "reported")
        others = [u for u in _members(conn, inc["group_id"]) if u != me["id"]]
        _notify(conn, inc, others, "reported", me["id"], now, sms=True)
        _push(conn, inc, others, "reported", now)


def dismiss(conn, user_id, incident_id, now=None):
    """E-07 '확인': hide an ended incident from my emergency screen."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        me, inc = _load(conn, user_id, incident_id)
        conn.execute("INSERT OR IGNORE INTO incident_dismissals (incident_id, user_id, at) VALUES (?, ?, ?)",
                     (inc["id"], me["id"], now))


# ---- 알림 ----
def _notify(conn, inc, user_ids, kind, actor_id, now, n=0, sms=False):
    alerts.record(conn, inc["group_id"], inc["id"], user_ids, kind, actor_id, now, n=n, sms=sms)
    # 그룹에 연결된 텔레그램 대화방에도 같은 알림을 한 번 (글자만, 버튼 없음)
    alerts.queue_telegram(conn, inc["group_id"], inc["id"], kind, actor_id, now, n=n)


def _family(conn, inc):
    """Group members who are not detection targets of that home (they see the emergency screen as 'family')."""
    victims = set(_victims(conn, inc["home_id"]))
    return [u for u in _members(conn, inc["group_id"]) if u not in victims]


def _notify_family(conn, inc, kind, actor_id, now, n=0, sms=False):
    _notify(conn, inc, _family(conn, inc), kind, actor_id, now, n=n, sms=sms)


def _push(conn, inc, user_ids, kind, now, n=0):
    import push   # 보내기는 서버의 백그라운드 작업이 따로 (push.py)
    push.queue(conn, inc["id"], inc["group_id"], user_ids, kind, now, n=n)


# ---- 화면에 보낼 상태 (store.js 의 incident / notif 형식) ----
LOG_TEXT = {
    "detected": "낙상이 감지됐어요",
    "redetected": "같은 집에서 다시 감지됐어요",
    "checking_reminder": "30분 넘게 확인 중이라 {name}님께 다시 알렸어요",
    "checker_left": "확인하던 가족이 그룹을 떠나 다른 가족의 확인을 기다려요",
    "no_response": "60초 동안 응답이 없어 가족에게 알렸어요",
    "self_ok": "{name}님이 괜찮다고 응답했어요",
    "injury_red": "{name}님이 부상 확인에서 위험한 답을 해 가족에게 알렸어요",
    "injury_done": "{name}님이 부상 확인을 마쳐 사고가 종료됐어요",
    "injury_incomplete": "부상 질문에 끝까지 답하지 않아 10분 뒤 알림을 끝냈어요",   # UX 점검 3-2
    "help": "{name}님이 도움이 필요하다고 응답했어요 ({n}번째)",
    "checked": "{name}님이 확인했어요",
    "closed": "{name}님이 괜찮은 것을 확인하고 종료했어요",
    "reported": "{name}님이 모의 119에 신고했어요",
    "auto_reported": "아무도 확인하지 않아 모의 119에 자동으로 신고했어요",
    "call119_pressed": "{name}님이 모의 119 전화 버튼을 눌렀어요 (실제로 전화가 걸리지 않아요)",
    "followup_symptom": "{name}님이 낙상 뒤 '증상이 생겼어요'를 눌렀어요",
    "device_help": "감지 폰에서 도움을 요청해 가족에게 알렸어요",
    "checking_stale": "{name}님이 확인을 맡은 지 15분이 지나 다른 가족에게도 알렸어요",
    "retaken": "{name}님이 대신 확인을 맡았어요",
    "false_alarm": "{name}님이 잘못 감지된 알림이라고 끝냈어요",
}
LATE_SUFFIX = " (알림이 늦게 처리됐어요)"   # UX 점검 3-4: '서버' 같은 내부 표현을 쓰지 않음


def _names(conn, group_id):
    return {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM users WHERE group_id = ?", (group_id,))}


def log_text(action, name, n=None, late=False):
    return LOG_TEXT.get(action, action).format(name=name or "가족", n=n or 1) + (LATE_SUFFIX if late else "")


def _incident_dict(conn, inc, names, viewer_id=None):
    helps = [r["at"] for r in conn.execute("SELECT at FROM incident_help WHERE incident_id = ? ORDER BY at", (inc["id"],))]
    targets = [r["user_id"] for r in conn.execute("SELECT user_id FROM incident_targets WHERE incident_id = ?", (inc["id"],))]
    dismissed = {r["user_id"]: True for r in conn.execute("SELECT user_id FROM incident_dismissals WHERE incident_id = ?",
                                                          (inc["id"],))}
    log = [{"at": r["at"], "text": log_text(r["action"], names.get(r["user_id"]), r["n"], r["late"])}
           for r in conn.execute("SELECT * FROM incident_log WHERE incident_id = ? ORDER BY at, id", (inc["id"],))]
    photos = [{"id": r["photo_id"], "at": r["at"]} for r in conn.execute(
        "SELECT photo_id, at FROM incident_photos WHERE incident_id = ? ORDER BY at, photo_id", (inc["id"],))]
    redetections = conn.execute("SELECT COUNT(*) FROM incident_log WHERE incident_id = ? AND action = 'redetected'",
                                (inc["id"],)).fetchone()[0]
    return {
        "id": inc["id"], "groupId": inc["group_id"], "homeId": inc["home_id"], "location": inc["location"],
        "redetections": redetections,
        "detectedAt": inc["detected_at"], "status": inc["status"], "response": inc["response"],
        "familyNotifiedAt": inc["family_notified_at"], "helpTimes": helps, "autoReportAt": inc["auto_report_at"],
        "checkedBy": inc["checked_by"], "checkedAt": inc["checked_at"],
        "closedAt": inc["closed_at"], "closedBy": inc["closed_by"], "result": inc["result"],
        "falseAlarm": bool(inc["false_alarm_at"]), "falseAlarmBy": inc["false_alarm_by"],
        "staleAfter": CHECKING_STALE_MS,
        "reportedBy": inc["reported_by"], "reportedAt": inc["reported_at"], "reportedTargetIds": targets,
        "reportKind": inc["report_kind"], "recognizedId": inc["recognized_id"],
        "source": inc["source"], "dismissed": dismissed, "log": log, "photos": photos,
        "selfOkAt": inc["self_ok_at"],
        # 낙상 직후 부상 확인 (injury.py). 질문을 시작하지 않은 사고는 None
        "injury": injury.summary(conn, inc["id"]),
        # 사고 중 자세 (posture.py): 누운 자세 확인·사람 못 찾음·미확인만. 기립은 항상 미확인
        "posture": posture_mod.summary(conn, inc, now_ms()),
        # 낙상 뒤 24·48·72시간 확인 (followups.py). 끝나지 않은 사고는 None
        "tracking": followups.summary(conn, inc),
        # 출혈 관련 약 한 줄 ('yes'/'no'): 본인 것, 그리고 미리 공유에 동의한 대상자 것만 (없으면 보이지 않음)
        "medShare": medications.shared_lines(conn, inc["id"], viewer_id) if viewer_id else {},
        # 사고 뒤 기록 (care.py): 실제 119 통화 기록(그룹 모두), 진료 기록(본인·입력자, 공유 동의 시 가족), 통화 여부 한 번 묻기
        **(care.for_incident(conn, inc, viewer_id) if viewer_id else {"calls119": [], "care": [], "call119Prompt": False}),
    }


def state_part(conn, user_id, group_id):
    """(incidents, notifs) for the logged-in user's own group only."""
    if not group_id:
        return [], []
    names = _names(conn, group_id)
    rows = conn.execute("""SELECT * FROM incidents WHERE group_id = ?
                           ORDER BY (status IN ('closed', 'reported')), detected_at DESC LIMIT ?""",
                        (group_id, STATE_INCIDENT_LIMIT)).fetchall()
    incidents = [_incident_dict(conn, r, names, user_id) for r in rows]
    notifs = alerts.for_user(conn, user_id, group_id, names, STATE_NOTIF_LIMIT)
    return incidents, notifs
