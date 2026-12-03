"""하루 첫 모습 확인 (9단계, 설계: reports/9단계 하루 첫 모습 확인 계획.md, 근거: research_notes/.../daily_first_sighting.md).

The detection phone sends only the time it first saw a person each (Korea) day (heartbeat firstSeenAt). No video.
If by the home's deadline (default 10:00) nobody was seen:
  1. asking    the detection phones of that home ask on screen and by voice "잘 지내세요?" (heartbeat dailyAsk), and the
               people being watched (targets of the home) get a gentle push on their own phone ('daily_ask').
  2. alerted   after GRACE_MS without an answer or a sighting, the rest of the family gets a normal-priority push
               ('daily_missed': "아직 오늘 모습이 확인되지 않았어요. 전화로 안부를 여쭤 보세요.").
  3. ok        a sighting, "괜찮아요" on the detection phone or own phone, or a family member's "안부를 확인했어요".
               After an alert the family is told it is resolved ('daily_seen').
Once a day. Never contacts 119 (no call, SMS or report of any kind).

Not 'no person seen' (state skipped, nobody alerted):
  away        the home is marked away/in hospital until a date (the person or the family)
  device      no detection device of the home is working at the deadline (devices.py already tells the family)
  late_start  turned on or agreed after today's deadline (starts tomorrow)

Who (user decisions 2026-11-23): the person being watched (a target linked to the home) must agree before it
starts; the person and the family (members of the home's group) can change the deadline and the away mark; every
change is told to the others (alerts.tell_home). Seen times are visible to the whole group.
"""
import time
from datetime import date, datetime, timedelta

import alerts
import db
import followups
from accounts import AccountError

DEFAULT_DEADLINE = 10 * 60                 # 분 (오전 10시)
DEADLINE_MIN, DEADLINE_MAX = 6 * 60, 14 * 60
DEADLINE_STEP = 10
GRACE_MS = 30 * 60 * 1000                  # 묻기 시작 뒤 가족에게 알리기까지 (다른 방에 계실 수 있어 30분, 조사 메모 권고)
AWAY_MAX_DAYS = 60
SEEN_PAST_MS = 36 * 3600 * 1000            # 기기가 보낸 첫 모습 시각: 이보다 오래된 값은 받지 않음
SEEN_FUTURE_MS = 5 * 60 * 1000             # 기기 시계가 조금 빠른 것은 허용
STATES = ("asking", "alerted", "ok", "skipped")


def now_ms():
    return int(time.time() * 1000)


def _day_start(day):
    return int(datetime(day.year, day.month, day.day, tzinfo=followups.KST).timestamp() * 1000)


def deadline_at(day, minutes):
    return _day_start(day) + minutes * 60_000


def _hhmm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _parse_deadline(value):
    if isinstance(value, str) and len(value) == 5 and value[2] == ":" and value[:2].isdigit() and value[3:].isdigit():
        minutes = int(value[:2]) * 60 + int(value[3:])
        if DEADLINE_MIN <= minutes <= DEADLINE_MAX and minutes % DEADLINE_STEP == 0:
            return minutes
    raise AccountError(400, "확인 시각은 오전 6시부터 오후 2시 사이로 골라 주세요.", "deadline")


def _home(conn, home_id):
    row = conn.execute("SELECT * FROM homes WHERE id = ?", (home_id,)).fetchone()
    if not row:
        raise AccountError(404, "집을 찾을 수 없어요.")
    return row


def _member(conn, user_id, home):
    """The person must be in the home's group (the person or the family)."""
    me = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not me or me["group_id"] != home["group_id"]:
        raise AccountError(404, "집을 찾을 수 없어요.")
    return me


def targets(conn, home_id):
    """The people being watched: targets linked to the home."""
    return [r["id"] for r in conn.execute("""SELECT u.id FROM home_members hm JOIN users u ON u.id = hm.user_id
                                             WHERE hm.home_id = ? AND u.is_target = 1 ORDER BY u.created_at""", (home_id,))]


def _family(conn, home):
    """Everyone in the group except the people being watched in that home."""
    watched = set(targets(conn, home["id"]))
    return [r["id"] for r in conn.execute("SELECT id FROM users WHERE group_id = ? ORDER BY created_at", (home["group_id"],))
            if r["id"] not in watched]


def _tell(conn, home, actor_id, what, now):
    """Tell the rest of the group who changed what (setting 'home'). The whole group, not only people linked to the
    home: the family receives the alerts of this check."""
    others = [r["id"] for r in conn.execute("SELECT id FROM users WHERE group_id = ?", (home["group_id"],)) if r["id"] != actor_id]
    alerts.record_place(conn, home["group_id"], alerts.wanting(conn, others, "home"), "home_changed", home["id"], what, actor_id, now)


def _settings(conn, home_id):
    return conn.execute("SELECT * FROM home_daily_check WHERE home_id = ?", (home_id,)).fetchone()


def _today_row(conn, home_id, day):
    return conn.execute("SELECT * FROM daily_sightings WHERE home_id = ? AND day = ?", (home_id, day.isoformat())).fetchone()


def _ensure(conn, home_id, user_id, now):
    conn.execute("""INSERT OR IGNORE INTO home_daily_check (home_id, enabled, deadline, updated_by, updated_at)
                    VALUES (?, 0, ?, ?, ?)""", (home_id, DEFAULT_DEADLINE, user_id, now))
    return _settings(conn, home_id)


# ---- 설정 (본인·가족) ----
def set_settings(conn, user_id, home_id, enabled, deadline=None, now=None):
    """Turn on/off and set the deadline. Turning on asks the people being watched to agree (it starts only then)."""
    now = now_ms() if now is None else now
    if not isinstance(enabled, bool):
        raise AccountError(400, "켜기/끄기 값을 확인해 주세요.", "enabled")
    minutes = None if deadline is None else _parse_deadline(deadline)
    with db.transaction(conn):
        home = _home(conn, home_id)
        me = _member(conn, user_id, home)
        watched = targets(conn, home_id)
        if enabled and not watched:
            raise AccountError(400, "이 집에 지켜볼 분(감지 대상)이 없어요.", "enabled")
        old = _ensure(conn, home_id, user_id, now)
        minutes = old["deadline"] if minutes is None else minutes
        consent_by = old["consent_by"]
        if enabled and user_id in watched and not consent_by:
            consent_by = user_id                       # 본인이 직접 켜면 그것이 동의
        conn.execute("""UPDATE home_daily_check SET enabled = ?, deadline = ?, consent_by = ?,
                               consent_at = CASE WHEN ? IS NOT NULL AND consent_by IS NULL THEN ? ELSE consent_at END,
                               enabled_at = CASE WHEN ? = 1 AND enabled = 0 THEN ? ELSE enabled_at END,
                               updated_by = ?, updated_at = ? WHERE home_id = ?""",
                     (int(enabled), minutes, consent_by, consent_by, now, int(enabled), now, user_id, now, home_id))
        if enabled != bool(old["enabled"]) or minutes != old["deadline"]:
            what = (f"하루 첫 모습 확인을 켰어요 (확인 시각 {_hhmm(minutes)})" if enabled else "하루 첫 모습 확인을 껐어요")
            _tell(conn, home, user_id, what, now)
            if enabled and not consent_by:   # 지켜볼 분에게 동의를 부탁함
                alerts.record_place(conn, home["group_id"], [t for t in watched if t != user_id], "daily_consent",
                                    home_id, None, user_id, now)


def set_away(conn, user_id, home_id, until, now=None):
    """Mark the home away (외출·입원) until a date (inclusive), or clear it with None."""
    now = now_ms() if now is None else now
    today = followups.kst_today(now)
    if until is not None:
        day = followups.real_date(until)
        if day is None or day < today or day > today + timedelta(days=AWAY_MAX_DAYS):
            raise AccountError(400, f"끝나는 날짜는 오늘부터 {AWAY_MAX_DAYS}일 안에서 골라 주세요.", "until")
        until = day.isoformat()
    with db.transaction(conn):
        home = _home(conn, home_id)
        _member(conn, user_id, home)
        _ensure(conn, home_id, user_id, now)
        conn.execute("UPDATE home_daily_check SET away_until = ?, updated_by = ?, updated_at = ? WHERE home_id = ?",
                     (until, user_id, now, home_id))
        _tell(conn, home, user_id, f"외출·입원으로 {until}까지 하루 첫 모습 확인을 쉬어요" if until
                         else "외출·입원 표시를 풀었어요", now)


def consent(conn, user_id, home_id, agree, now=None):
    """The person being watched agrees (starts it) or not / withdraws (turns it off). Only targets of the home."""
    now = now_ms() if now is None else now
    if not isinstance(agree, bool):
        raise AccountError(400, "동의 여부를 확인해 주세요.", "agree")
    with db.transaction(conn):
        home = _home(conn, home_id)
        _member(conn, user_id, home)
        if user_id not in targets(conn, home_id):
            raise AccountError(403, "지켜보는 분 본인만 동의할 수 있어요.")
        _ensure(conn, home_id, user_id, now)
        if agree:
            conn.execute("""UPDATE home_daily_check SET enabled = 1, consent_by = ?, consent_at = ?,
                                   enabled_at = CASE WHEN enabled = 0 OR consent_by IS NULL THEN ? ELSE enabled_at END,
                                   updated_by = ?, updated_at = ? WHERE home_id = ?""",
                         (user_id, now, now, user_id, now, home_id))
            _tell(conn, home, user_id, "하루 첫 모습 확인에 동의했어요", now)
        else:
            conn.execute("""UPDATE home_daily_check SET enabled = 0, consent_by = NULL, consent_at = NULL,
                                   updated_by = ?, updated_at = ? WHERE home_id = ?""", (user_id, now, home_id))
            _tell(conn, home, user_id, "하루 첫 모습 확인에 동의하지 않아 꺼졌어요", now)


def forget(conn, user_id):
    """Leaving the group / withdrawing: the person's consent ends, so the check stops for that home."""
    conn.execute("UPDATE home_daily_check SET enabled = 0, consent_by = NULL, consent_at = NULL WHERE consent_by = ?",
                 (user_id,))


def _active(settings):
    return settings is not None and settings["enabled"] and settings["consent_by"]


# ---- 감지 폰 ----
def report_seen(conn, device, seen_at, now=None):
    """Heartbeat firstSeenAt: the first time today the detection phone saw a person. Keeps the earliest per day.
    Inside the heartbeat's transaction. Wrong values are ignored (a heartbeat must not fail because of them)."""
    now = now_ms() if now is None else now
    if not isinstance(seen_at, int) or isinstance(seen_at, bool) or not device["enabled"]:
        return
    if seen_at > now + SEEN_FUTURE_MS or seen_at < now - SEEN_PAST_MS:
        return
    seen_at = min(seen_at, now)
    day = followups.kst_today(seen_at).isoformat()
    row = conn.execute("SELECT * FROM daily_sightings WHERE home_id = ? AND day = ?", (device["home_id"], day)).fetchone()
    if row is None:
        conn.execute("""INSERT INTO daily_sightings (home_id, day, first_seen_at, seen_device, state)
                        VALUES (?, ?, ?, ?, 'ok')""", (device["home_id"], day, seen_at, device["id"]))
        return
    if row["first_seen_at"] is None or seen_at < row["first_seen_at"]:
        conn.execute("UPDATE daily_sightings SET first_seen_at = ?, seen_device = ? WHERE home_id = ? AND day = ?",
                     (seen_at, device["id"], device["home_id"], day))
    if row["state"] in ("asking", "alerted"):
        _resolve(conn, device["home_id"], row, now, seen=seen_at)


def device_ask(conn, device, now=None):
    """Heartbeat dailyAsk: True while today's check of the device's home waits for an answer."""
    now = now_ms() if now is None else now
    if not device["enabled"]:
        return False
    row = _today_row(conn, device["home_id"], followups.kst_today(now))
    return bool(row and row["state"] in ("asking", "alerted"))


def device_answer(conn, device, now=None):
    """"네, 괜찮아요" on the detection phone (button or voice)."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        row = _today_row(conn, device["home_id"], followups.kst_today(now))
        if row and row["state"] in ("asking", "alerted"):
            _resolve(conn, device["home_id"], row, now, by=None, on="detector_phone")
    return {"ok": True}


# ---- 앱에서 답하기 ----
def answer(conn, user_id, home_id, now=None):
    """The person being watched: "괜찮아요" on their own phone. Family: "안부를 확인했어요" (after a phone call)."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        home = _home(conn, home_id)
        _member(conn, user_id, home)
        row = _today_row(conn, home_id, followups.kst_today(now))
        if not row or row["state"] not in ("asking", "alerted"):
            raise AccountError(409, "지금은 확인할 것이 없어요.")
        on = "own_phone" if user_id in targets(conn, home_id) else "family_phone"
        _resolve(conn, home_id, row, now, by=user_id, on=on)


def _resolve(conn, home_id, row, now, seen=None, by=None, on=None):
    conn.execute("""UPDATE daily_sightings SET state = 'ok', answered_at = COALESCE(?, answered_at),
                           answered_by = COALESCE(?, answered_by), answered_on = COALESCE(?, answered_on),
                           seen_after_alert_at = CASE WHEN ? IS NOT NULL AND state = 'alerted' THEN ? ELSE seen_after_alert_at END
                    WHERE home_id = ? AND day = ?""",
                 (None if seen else now, by, on, seen, seen, home_id, row["day"]))
    if row["state"] != "alerted":
        return
    home = _home(conn, home_id)
    at = datetime.fromtimestamp((seen or now) / 1000, followups.KST).strftime("%H:%M")
    detail = (f"{at}에 모습이 확인됐어요" if seen else f"{at}에 감지 폰에서 '괜찮아요'라고 답했어요" if on == "detector_phone"
              else f"{at}에 '괜찮아요'라고 답했어요" if on == "own_phone" else f"{at}에 가족이 안부를 확인했어요")
    import push
    family = [u for u in _family(conn, home) if u != by]
    alerts.record_place(conn, home["group_id"], family, "daily_seen", home_id, detail, by, now)
    push.queue(conn, None, home["group_id"], family, "daily_seen", now, n=_n(row))


def _n(row):
    """push_deliveries is unique per (incident, user, kind, n): one number per day (YYYYMMDD)."""
    return int(row["day"].replace("-", ""))


# ---- 백그라운드 (main._timeout_watcher, 1초마다) ----
def _working_device(conn, home_id, now):
    import devices
    return conn.execute("""SELECT 1 FROM devices WHERE home_id = ? AND enabled = 1 AND camera_ok = 1
                           AND last_seen_at IS NOT NULL AND last_seen_at >= ?""",
                        (home_id, now - devices.OFFLINE_AFTER_MS)).fetchone() is not None


def tick(conn, now=None):
    now = now_ms() if now is None else now
    today = followups.kst_today(now)
    for s in conn.execute("SELECT * FROM home_daily_check WHERE enabled = 1 AND consent_by IS NOT NULL").fetchall():
        try:
            with db.transaction(conn):
                _tick_one(conn, s["home_id"], today, now)
        except Exception as e:   # 집 하나의 오류가 다른 집을 막지 않게
            print(f"[daily] 집 {s['home_id']} 하루 첫 모습 확인 오류: {type(e).__name__}: {e}")


def _tick_one(conn, home_id, today, now):
    s = _settings(conn, home_id)
    if not _active(s):
        return
    due = deadline_at(today, s["deadline"])
    if now < due:
        return
    row = _today_row(conn, home_id, today)
    away = s["away_until"] is not None and s["away_until"] >= today.isoformat()
    home = _home(conn, home_id)
    import push
    if row is None:
        start = max(s["enabled_at"] or 0, s["consent_at"] or 0)
        reason = ("late_start" if start > due else "away" if away
                  else None if _working_device(conn, home_id, now) else "device")
        if reason:
            conn.execute("INSERT INTO daily_sightings (home_id, day, state, skip_reason) VALUES (?, ?, 'skipped', ?)",
                         (home_id, today.isoformat(), reason))
            return
        conn.execute("INSERT INTO daily_sightings (home_id, day, state, ask_at) VALUES (?, ?, 'asking', ?)",
                     (home_id, today.isoformat(), now))
        watched = targets(conn, home_id)
        push.queue(conn, None, home["group_id"], watched, "daily_ask", now, n=int(today.strftime("%Y%m%d")))
        return
    if row["state"] == "asking" and now - row["ask_at"] >= GRACE_MS:
        if away:   # 묻는 사이에 외출 표시를 함
            conn.execute("UPDATE daily_sightings SET state = 'skipped', skip_reason = 'away' WHERE home_id = ? AND day = ?",
                         (home_id, row["day"]))
            return
        conn.execute("UPDATE daily_sightings SET state = 'alerted', alerted_at = ? WHERE home_id = ? AND day = ?",
                     (now, home_id, row["day"]))
        family = _family(conn, home)
        alerts.record_place(conn, home["group_id"], family, "daily_missed", home_id, None, None, now)
        push.queue(conn, None, home["group_id"], family, "daily_missed", now, n=_n(row))


# ---- 화면에 보낼 상태 (그룹 모두) ----
def state_part(conn, home_ids, now=None):
    now = now_ms() if now is None else now
    today = followups.kst_today(now).isoformat()
    out = {}
    for home_id in home_ids:
        s = _settings(conn, home_id)
        row = conn.execute("SELECT * FROM daily_sightings WHERE home_id = ? AND day = ?", (home_id, today)).fetchone()
        out[home_id] = {
            "enabled": bool(s and s["enabled"]),
            "deadline": _hhmm(s["deadline"] if s else DEFAULT_DEADLINE),
            "awayUntil": s["away_until"] if s and s["away_until"] and s["away_until"] >= today else None,
            "consentBy": s["consent_by"] if s else None,
            "consentAt": s["consent_at"] if s else None,
            "today": None if row is None else {
                "day": row["day"], "state": row["state"], "skipReason": row["skip_reason"],
                "firstSeenAt": row["first_seen_at"], "askAt": row["ask_at"], "alertedAt": row["alerted_at"],
                "answeredAt": row["answered_at"], "answeredBy": row["answered_by"], "answeredOn": row["answered_on"],
                "seenAfterAlertAt": row["seen_after_alert_at"]},
        }
    return out
