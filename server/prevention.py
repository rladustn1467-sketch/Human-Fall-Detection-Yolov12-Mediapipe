"""The prevention tab (8단계, 설계 9장): self-checks, simple measurements, exercise log and family cheering.

Decisions (사용자 결정 2026-11-23):
- Only material with clear terms: the CDC STEADI "Stay Independent" 12 questions (translated by this app, not an
  official Korean version; CDC credited; scored as published: items 1-2 two points, the rest one, 4 or more = talk to a
  doctor), the KDCA home checklist (공공누리 1유형, 21 items, credited). No fear-of-falling scale (FES-I: terms for
  apps unclear). Exercise videos are links to the KDCA pages (no third-party uploads in the app).
- Measurements: the app times them, a family member enters the result (CDC 30-second chair stand with age/sex
  norms, CDC 4-stage balance). No camera counting.
- Self-checks and measurements are seen by the person only; exercise days are seen by the group, who can cheer once
  a week. No ranking. Wellness-level reference only, never a diagnosis.
"""
import json
import re
import time
from datetime import date

import db
from accounts import AccountError

KINDS = ("stay_independent", "home_check", "chair_stand", "balance", "one_leg")
SI_POINTS = (2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1)        # CDC STEADI Stay Independent (2023판)
HOME_ITEMS = 21                                          # 질병관리청 실내 환경 점검표 (가정용)
PROGRAMS = ("basic", "general", "other")
# CDC STEADI 30초 의자 일어서기: 이보다 적으면 '평균보다 낮음' (나이 하한, 남, 여)
CHAIR_BELOW = ((60, 14, 12), (65, 12, 11), (70, 12, 10), (75, 11, 10), (80, 10, 9), (85, 8, 8), (90, 7, 4))
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def now_ms():
    return int(time.time() * 1000)


def _me(conn, user_id):
    me = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not me or not me["group_id"]:
        raise AccountError(404, "그룹이 없어요.")
    return me


def _age(birth, today):
    try:
        y, m, d = (int(x) for x in str(birth).split("-"))
    except (TypeError, ValueError):
        return None
    return today.year - y - ((today.month, today.day) < (m, d))


def chair_below(count, age, sex):
    """True = below the CDC average for the age and sex, None = no norm (under 60 or unknown)."""
    if age is None or sex not in ("m", "f") or age < 60:
        return None
    row = [r for r in CHAIR_BELOW if age >= r[0]][-1]
    return count < (row[1] if sex == "m" else row[2])


def _score(kind, answers, me, now):
    """(cleaned data, score, flag). flag: the result that should send the person to a doctor first."""
    if kind == "stay_independent":
        if not isinstance(answers, list) or len(answers) != 12 or any(not isinstance(a, bool) for a in answers):
            raise AccountError(400, "12문항에 모두 답해 주세요.", "answers")
        score = sum(p for p, a in zip(SI_POINTS, answers) if a)
        return {"answers": answers}, score, score >= 4
    if kind == "home_check":
        if not isinstance(answers, list) or len(answers) != HOME_ITEMS or any(not isinstance(a, bool) for a in answers):
            raise AccountError(400, "21문항에 모두 답해 주세요.", "answers")
        todo = sum(1 for a in answers if not a)
        return {"answers": answers}, todo, False
    if kind == "chair_stand":
        a = answers if isinstance(answers, dict) else {}
        count, sex = a.get("count"), a.get("sex")
        if not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= 40:
            raise AccountError(400, "횟수를 확인해 주세요 (0~40).", "count")
        if sex not in ("m", "f", None):
            raise AccountError(400, "성별을 확인해 주세요.", "sex")
        import followups
        age = _age(me["birth"], followups.kst_today(now))
        below = chair_below(count, age, sex)
        return {"count": count, "sex": sex, "age": age, "below": below}, count, bool(below)
    if kind == "balance":
        # CDC 4단계 균형 검사: 단계마다 버틴 시간(초). 10초를 버티면 다음 단계, 못 버티면 거기서 멈춤 (CDC: "If not, STOP")
        a = answers if isinstance(answers, dict) else {}
        times = a.get("times")
        if not isinstance(times, list) or not 1 <= len(times) <= 4 or any(
                not isinstance(t, (int, float)) or isinstance(t, bool) or not 0 <= t <= 10 for t in times):
            raise AccountError(400, "단계별 시간을 확인해 주세요.", "times")
        times = [round(float(t), 1) for t in times]
        if any(t < 10 for t in times[:-1]) or (len(times) < 4 and times[-1] >= 10):
            raise AccountError(400, "못 버틴 단계 뒤에는 검사를 멈춰요.", "times")   # 앞 단계를 다 버텨야 다음 단계
        stage = sum(1 for t in times if t >= 10)   # 10초를 버틴 마지막 단계 (0~4)
        return {"stage": stage, "times": times}, stage, stage < 3     # 일렬로 10초를 못 버티면 넘어질 위험이 큼 (CDC)
    if kind == "one_leg":
        # 질병관리청 운동 전 체력 점검 '한 발 서기': 양발 2번씩, 평균. 30초 이상 낮음, 10~30초 주의, 10초 미만 높음
        a = answers if isinstance(answers, dict) else {}
        right, left = a.get("right"), a.get("left")
        ok = lambda v: isinstance(v, list) and len(v) == 2 and all(isinstance(t, (int, float)) and not isinstance(t, bool) and 0 <= t <= 60 for t in v)
        if not ok(right) or not ok(left):
            raise AccountError(400, "양발 2번씩 시간을 확인해 주세요.", "trials")
        right, left = [round(float(t), 1) for t in right], [round(float(t), 1) for t in left]
        avg = round(sum(right + left) / 4, 1)
        level = "low" if avg >= 30 else "caution" if avg >= 10 else "high"
        return {"right": right, "left": left, "avg": avg, "level": level}, int(avg), level == "high"
    raise AccountError(400, "점검 종류를 확인해 주세요.", "kind")


def add_entry(conn, user_id, kind, answers, now=None):
    now = now_ms() if now is None else now
    with db.transaction(conn):
        me = _me(conn, user_id)
        data, score, flag = _score(kind, answers, me, now)
        conn.execute("INSERT INTO prevent_entries (user_id, kind, data, score, flag, at) VALUES (?, ?, ?, ?, ?, ?)",
                     (me["id"], kind, json.dumps(data, ensure_ascii=False), score, int(flag), now))


def log_exercise(conn, user_id, day, program, now=None):
    """'오늘 운동했어요': one row per day and program (pressing again changes nothing)."""
    now = now_ms() if now is None else now
    import followups
    if not _DATE.match(str(day or "")) or followups.real_date(day) is None:
        raise AccountError(400, "날짜를 확인해 주세요.", "day")
    if program not in PROGRAMS:
        raise AccountError(400, "운동 종류를 확인해 주세요.", "program")
    today = followups.kst_today(now).isoformat()   # 한국 날짜 기준
    if day > today or (date.fromisoformat(today) - date.fromisoformat(day)).days > 7:
        raise AccountError(400, "오늘이나 지난 7일 안의 날짜만 기록할 수 있어요.", "day")
    with db.transaction(conn):
        me = _me(conn, user_id)
        conn.execute("INSERT OR IGNORE INTO exercise_logs (user_id, day, program, at) VALUES (?, ?, ?, ?)", (me["id"], day, program, now))


def delete_exercise(conn, user_id, log_id):
    with db.transaction(conn):
        me = _me(conn, user_id)
        try:
            lid = int(log_id)
        except (TypeError, ValueError):
            lid = -1
        cur = conn.execute("DELETE FROM exercise_logs WHERE id = ? AND user_id = ?", (lid, me["id"]))
        if not cur.rowcount:
            raise AccountError(404, "기록을 찾을 수 없어요.")


def cheer(conn, user_id, to_id, week, now=None):
    """A family member cheers someone's exercise week, once per week (no ranking)."""
    now = now_ms() if now is None else now
    if not isinstance(week, str) or not re.match(r"^\d{4}-W\d{2}$", week):
        raise AccountError(400, "주를 확인해 주세요.", "week")
    with db.transaction(conn):
        me = _me(conn, user_id)
        to = conn.execute("SELECT id FROM users WHERE id = ? AND group_id = ?", (str(to_id or ""), me["group_id"])).fetchone()
        if not to or to["id"] == me["id"]:
            raise AccountError(400, "응원할 가족을 골라 주세요.", "to")
        conn.execute("INSERT OR IGNORE INTO exercise_cheers (to_user, from_user, week, at) VALUES (?, ?, ?, ?)", (to["id"], me["id"], week, now))


def state_part(conn, user_id, group_id, now=None):
    """{entries: mine only, exercise: the group's last 120 days, cheers: the group's}."""
    now = now_ms() if now is None else now
    import followups
    since = date.fromordinal(followups.kst_today(now).toordinal() - 120).isoformat()
    entries = [{"id": r["id"], "kind": r["kind"], "data": json.loads(r["data"]), "score": r["score"], "flag": bool(r["flag"]), "at": r["at"]}
               for r in conn.execute("SELECT * FROM prevent_entries WHERE user_id = ? ORDER BY at DESC, id DESC LIMIT 60", (user_id,))]
    exercise = [{"id": r["id"], "userId": r["user_id"], "day": r["day"], "program": r["program"]}
                for r in conn.execute("""SELECT e.* FROM exercise_logs e JOIN users u ON u.id = e.user_id
                                         WHERE u.group_id = ? AND e.day >= ? ORDER BY e.day DESC, e.id DESC""", (group_id, since))]
    cheers = [{"to": r["to_user"], "from": r["from_user"], "week": r["week"]}
              for r in conn.execute("""SELECT c.* FROM exercise_cheers c JOIN users u ON u.id = c.to_user
                                       WHERE u.group_id = ? ORDER BY c.at DESC LIMIT 200""", (group_id,))]
    return {"entries": entries, "exercise": exercise, "cheers": cheers}


def forget_in_transaction(conn, user_id):
    conn.execute("DELETE FROM prevent_entries WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM exercise_logs WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM exercise_cheers WHERE to_user = ? OR from_user = ?", (user_id, user_id))
