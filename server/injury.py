"""Injury questions right after a detected fall (2-1단계: the fallen person's own phone, buttons only).

Design: humanfall/reports/2-1단계 부상 질문 구현 계획.md and 낙상 후 대응 기능 설계.md (결정 9·13·14).

- '괜찮아요' no longer closes the incident by itself: it records the answer time (the family is not alerted) and starts
  the questions. The incident closes when the questions end without a warning answer, or 10 minutes after '괜찮아요'
  (부상 확인 미완료). The 60-second family alert and the 180-second simulated report are unchanged.
- A warning answer stops the questions at once and raises the incident to 'help' (family alert), like
  '도움이 필요해요'. Silence and '모르겠어요' are never read as 'fine'.
- These are reference questions, not a diagnosis. The app never contacts 119.
- Answers: the first saved answer of an item counts. The same person may change their own answer while the questions
  are still open. A later warning answer from someone else is kept too (and counts). Each answer carries a uid from
  the phone so a retried request is saved once.
"""
import re

import db
from accounts import AccountError

# 질문 순서 (위험한 것부터). 근거·문구: 2-1단계 계획 3장
CORE = ["breath", "head", "spine", "bleed", "weak", "dizzy", "nausea", "vomit"]
AFTER = ["pain", "getup"]
ITEMS = CORE + AFTER
YES_NO = ("yes", "no", "unknown")
# 위험 답: 바로 멈추고 도움 요청으로 올림. 머리 부딪힘은 '모르겠어요'도 위험 (사용자 결정 2026-11-16)
RED = {"breath": {"yes"}, "head": {"yes", "unknown"}, "spine": {"yes"}, "bleed": {"yes"}, "weak": {"yes"},
       "vomit": {"yes"}, "getup": {"no"}}
PAIN_SITES = ("head", "neck_back", "hip_leg", "arm")
PAIN_LEVELS = ("little", "much")
CLOSE_AFTER_OK_MS = 10 * 60_000   # '괜찮아요' 뒤 질문을 끝내지 않으면 이만큼 뒤 '부상 확인 미완료'로 닫음 (결정 14)


def clean_answer(item, answer):
    if item not in ITEMS:
        raise AccountError(400, "질문을 다시 확인해 주세요.", "item")
    if item == "pain":
        # 'none' 또는 'head:little,hip_leg:much' (부위:정도)
        text = str(answer or "").strip()
        if text == "none":
            return text
        parts = text.split(",") if text else []
        seen = set()
        for p in parts:
            m = re.fullmatch(r"([a-z_]+):([a-z]+)", p)
            if not m or m.group(1) not in PAIN_SITES or m.group(2) not in PAIN_LEVELS or m.group(1) in seen:
                raise AccountError(400, "아픈 곳을 다시 골라 주세요.", "answer")
            seen.add(m.group(1))
        if not parts:
            raise AccountError(400, "아픈 곳을 다시 골라 주세요.", "answer")
        return ",".join(parts)
    if answer not in YES_NO:
        raise AccountError(400, "'네', '아니요', '모르겠어요' 중에서 골라 주세요.", "answer")
    return answer


def is_red(item, answer):
    return answer in RED.get(item, set())


def _answers(conn, incident_id):
    """기준 답 {item: row} 와 위험한 늦은 답 목록."""
    primary, conflicts = {}, []
    for r in conn.execute("SELECT * FROM incident_answers WHERE incident_id = ? AND phase = 0 ORDER BY id", (incident_id,)):
        if r["is_primary"]:
            primary[r["item"]] = r
        elif r["conflict"]:
            conflicts.append(r)
    return primary, conflicts


def next_item(primary):
    """다음에 물을 질문 (없으면 None). 일어설 수 있는지는 1~6-2가 모두 '아니요'일 때만 묻는다."""
    for item in CORE:
        if item not in primary:
            return item
    if "pain" not in primary:
        return "pain"
    if "getup" not in primary and all(primary[i]["answer"] == "no" for i in CORE):
        return "getup"
    return None


def check_of(conn, incident_id):
    return conn.execute("SELECT * FROM incident_injury_checks WHERE incident_id = ?", (incident_id,)).fetchone()


def start_in_transaction(conn, incident_id, now, started_by="own"):
    """started_by: 'own' (본인 폰 버튼 뒤) 또는 'device' (감지 폰이 낙상을 보낸 순간, 2-2단계)."""
    if not check_of(conn, incident_id):
        conn.execute("INSERT INTO incident_injury_checks (incident_id, state, started_at, started_by) VALUES (?, 'asking', ?, ?)",
                     (incident_id, now, started_by))


def _finish(conn, incident_id, state, now):
    conn.execute("UPDATE incident_injury_checks SET state = ?, ended_at = ? WHERE incident_id = ? AND state = 'asking'",
                 (state, now, incident_id))


def _clean_uid(answer_uid):
    uid = str(answer_uid or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", uid):
        raise AccountError(400, "답을 다시 보내 주세요.", "uid")
    return uid


def _save_in_transaction(conn, inc, item, value, uid, now, at, user_id, on, device_id):
    """One answer, the rules shared by the own phone and the detector phone. Returns {'red', 'done', 'duplicate'}.
    The same answerer (person on their phone, or the same detector phone) may change an answer; for anyone else the
    first answer counts, except that a later warning answer is kept (conflict) and counts (안전 쪽 우선)."""
    import incidents
    check = check_of(conn, inc["id"])
    if inc["status"] in incidents.TERMINAL or (check and check["state"] != "asking"):
        raise AccountError(409, "부상 확인이 이미 끝났어요.")
    start_in_transaction(conn, inc["id"], now, "own" if on == "own_phone" else "device")
    primary, _ = _answers(conn, inc["id"])
    old = primary.get(item)
    red = is_red(item, value)
    same = old is not None and old["answered_on"] == on and (
        (on == "own_phone" and old["answered_by"] == user_id) or (on == "detector_phone" and old["device_id"] == device_id))
    if old is None:
        conn.execute("""INSERT INTO incident_answers (answer_uid, incident_id, item, answer, method, answered_by, answered_on,
                                                      device_id, at, received_at) VALUES (?, ?, ?, ?, 'button', ?, ?, ?, ?, ?)""",
                     (uid, inc["id"], item, value, user_id, on, device_id, at, now))
    elif same:
        # 같은 사람·기기가 답을 바꿈 (되돌리기). 위험 답이 나왔으면 이미 멈췄으므로 여기 오지 않음
        conn.execute("UPDATE incident_answers SET answer = ?, answer_uid = ?, at = ?, received_at = ? WHERE id = ?",
                     (value, uid, at, now, old["id"]))
    elif red and not is_red(item, old["answer"]):
        conn.execute("""INSERT INTO incident_answers (answer_uid, incident_id, item, answer, method, answered_by, answered_on,
                                                      device_id, is_primary, conflict, at, received_at)
                        VALUES (?, ?, ?, ?, 'button', ?, ?, ?, 0, 1, ?, ?)""",
                     (uid, inc["id"], item, value, user_id, on, device_id, at, now))
    else:
        raise AccountError(409, "이 질문에는 이미 답이 있어요.")
    if red:
        _finish(conn, inc["id"], "red_flag", now)
        incidents.raise_help_in_transaction(conn, inc, user_id, now, kind="injury_red")
        return {"red": True, "done": False, "duplicate": False}
    primary, _ = _answers(conn, inc["id"])
    if next_item(primary) is None:
        _finish(conn, inc["id"], "done", now)
        incidents.close_self_in_transaction(conn, inc, user_id, now, "injury_done")
        return {"red": False, "done": True, "duplicate": False}
    return {"red": False, "done": False, "duplicate": False}


def answer(conn, user_id, incident_id, item, value, answer_uid, now=None):
    """The fallen person answers one question on their own phone. Returns {'red', 'done', 'duplicate'}."""
    import incidents   # incidents 가 이 모듈을 쓰므로 함수 안에서 불러옴
    now = incidents.now_ms() if now is None else now
    value = clean_answer(item, value)
    uid = _clean_uid(answer_uid)
    with db.transaction(conn):
        me, inc = incidents._load(conn, user_id, incident_id)
        if conn.execute("SELECT 1 FROM incident_answers WHERE answer_uid = ?", (uid,)).fetchone():
            return {"red": False, "done": False, "duplicate": True}   # 같은 답을 다시 보냄 (재전송)
        if me["id"] not in incidents._victims(conn, inc["home_id"]):
            raise AccountError(403, "이 집의 감지 대상자만 답할 수 있어요.")
        return _save_in_transaction(conn, inc, item, value, uid, now, now, me["id"], "own_phone", None)


# ---- 감지 폰 (2-2단계: 기기 토큰. 로그인 없는 공기계도) ----
OWN_PHONE_FALLBACK_MS = 30_000   # 감지 폰에 이만큼 답이 없으면 본인 폰에서도 묻기 (결정 9·15, 설정값 20~45초)


def _device_incident(conn, device, incident_id):
    inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (str(incident_id or ""),)).fetchone()
    if not inc or inc["home_id"] != device["home_id"]:
        raise AccountError(404, "사고를 찾을 수 없어요.")   # 다른 집의 사고는 없는 사고와 같게
    return inc


def device_help(conn, device, incident_id, now=None):
    """'도와줘' on the detector phone (the help button, or the word heard by voice, 6단계): like '도움이 필요해요' -
    the family is alerted and the simulated-report countdown runs. Nothing contacts 119."""
    import incidents
    now = incidents.now_ms() if now is None else now
    with db.transaction(conn):
        inc = _device_incident(conn, device, incident_id)
        if inc["status"] in incidents.TERMINAL:
            raise AccountError(409, "이미 끝난 사고예요.")
        incidents.raise_help_in_transaction(conn, inc, None, now, kind="device_help")


def device_state(conn, device, incident_id):
    """What the detector phone shows: {ask, next, stop, reason}. Stops when the person answered on their own phone
    ('괜찮아요', 결정 9), on a warning answer, when the questions ended, or when the incident ended."""
    import incidents
    inc = _device_incident(conn, device, incident_id)
    check = check_of(conn, inc["id"])
    reason = None
    if inc["status"] in incidents.TERMINAL:
        reason = "closed"
    elif not check:
        reason = "none"
    elif check["state"] == "red_flag":
        reason = "red"
    elif check["state"] != "asking":
        reason = "done"
    elif inc["self_ok_at"] is not None:
        reason = "own_phone"
    primary, _ = _answers(conn, inc["id"])
    nxt = None if reason else next_item(primary)
    return {"ask": reason is None and nxt is not None, "next": nxt, "stop": reason is not None, "reason": reason,
            "answered": len(primary)}


def device_answer(conn, device, incident_id, item, value, answer_uid, age_ms=0, now=None):
    """The detector phone answers one question (buttons on its own question screen). Answers saved later because the
    phone was offline keep the time they were given (at most 10 minutes back)."""
    import incidents
    now = incidents.now_ms() if now is None else now
    value = clean_answer(item, value)
    uid = _clean_uid(answer_uid)
    age = age_ms if isinstance(age_ms, int) and not isinstance(age_ms, bool) and 0 < age_ms <= 600_000 else 0
    with db.transaction(conn):
        inc = _device_incident(conn, device, incident_id)
        if conn.execute("SELECT 1 FROM incident_answers WHERE answer_uid = ?", (uid,)).fetchone():
            return {"red": False, "done": False, "duplicate": True}
        # 본인 폰 '괜찮아요' 뒤에 감지 폰에서 한 답은 받지 않음 (결정 9). 그 전에 답했는데 인터넷이 끊겨 늦게 온 답은 받음
        if inc["self_ok_at"] is not None and now - age >= inc["self_ok_at"] and inc["status"] not in incidents.TERMINAL:
            raise AccountError(409, "본인 폰에서 응답했어요. 감지 폰 질문은 끝났어요.")
        return _save_in_transaction(conn, inc, item, value, uid, now, now - age, None, "detector_phone", device["id"])


def expire_in_transaction(conn, inc, now):
    """10 minutes after '괜찮아요' without finishing (and without a warning answer): close as 부상 확인 미완료."""
    import incidents
    _finish(conn, inc["id"], "incomplete", now)
    incidents.close_self_in_transaction(conn, inc, None, now, "injury_incomplete")


def summary(conn, incident_id):
    """State part: {state, answers: {item: {answer, at, on, by}}, next, unconfirmed, red} or None (질문 없음)."""
    check = check_of(conn, incident_id)
    if not check:
        return None
    primary, conflicts = _answers(conn, incident_id)
    answers = {i: {"answer": r["answer"], "at": r["at"], "on": r["answered_on"], "by": r["answered_by"]} for i, r in primary.items()}
    red = [i for i, r in primary.items() if is_red(i, r["answer"])] + [r["item"] for r in conflicts]
    unconfirmed = [i for i in CORE if i not in primary or primary[i]["answer"] == "unknown"]
    from_device = (check["started_by"] or "own") == "device"
    detector_answered = any(r["answered_on"] == "detector_phone" for r in primary.values())
    return {"state": check["state"], "answers": answers, "next": next_item(primary) if check["state"] == "asking" else None,
            "startedBy": check["started_by"] or "own", "startedAt": check["started_at"],
            # 본인 폰에서도 질문을 보여 줄 시각: 감지 폰으로 시작했는데 감지 폰에 답이 없을 때 30초 뒤 (결정 9·15)
            "ownPhoneAt": check["started_at"] + OWN_PHONE_FALLBACK_MS if from_device and not detector_answered else None,
            "unconfirmed": unconfirmed, "red": sorted(set(red), key=ITEMS.index),
            "conflicts": [{"item": r["item"], "answer": r["answer"], "at": r["at"], "on": r["answered_on"]} for r in conflicts]}
