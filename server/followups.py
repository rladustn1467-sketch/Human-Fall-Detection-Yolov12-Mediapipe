"""Checks 24, 48 and 72 hours after a fall (5-1단계, 설계 5장 C). Wellness-level reference only, never a diagnosis.

- Every ended incident gets a tracking (사용자 결정 2026-11-16); "넘어지지 않았어요" (wrongly detected) stops it.
- Times count from detection; a check due between 22:00 and 08:00 (Korea time) moves to 08:00 (사용자 결정).
- Due: the person is told; no answer for 1 h: told again; 2 h: the family is told ("확인에 답이 없어요"); at the next
  check (24 h after the last one) it is left as 'missed'. Nothing ever contacts 119.
- One check asks: who fell (only when unknown), head impact (only when it was not confirmed right after the fall),
  danger signs (Korean official/hospital wording only, step5_followup_wording.md; ear/nose fluid and 'little urine'
  left out by decision), pain now, better/same/worse for every earlier pain site (24 h: against the answers right
  after the fall, later: against the previous check), daily life as usual, care received.
- Results: any danger sign -> 'now' ("지금 바로 진료가 필요해요", family told at once, also at night). Worse, a new
  pain site, a first answer 'much' without anything to compare, head impact + bleeding medicine without care, or the
  same/worse pain at 72 h without care -> 'today' ("오늘 진료를 받아 보세요", family told). Else only recorded.
- End: recovered / symptoms left / extended once when the 72 h check still had same or worse pain / unconfirmed
  (a check missed, or head impact still unknown) / the person said "다 나았어요" / wrongly detected.
- The family sees the tracking like the injury answers and may answer for the person (answered_on family_phone, who
  and when kept).
- 5-2단계: a spare detector phone in the incident's home may answer too (결정 4: a person who was out answers at home).
  Its status signal says when a check is due; it gets only the questions (no names, medicines or family), never the
  "who fell" question (left to the family's phones), and its answers are kept as detector_phone with the device id.
"""
import json
import time
from datetime import datetime, timedelta, timezone

import db
from accounts import AccountError

H = 3_600_000
PHASES = (24, 48, 72)
EXTRA = 99                       # 72시간 확인에 같음·나빠짐이 있으면 한 번만 더 (24시간 뒤)
REMIND_AFTER_MS = 1 * H
FAMILY_AFTER_MS = 2 * H
KST = timezone(timedelta(hours=9))
NIGHT_FROM, NIGHT_TO = 22, 8     # 이 사이 예정이면 아침 8시로 (사용자 결정 2026-11-16)

# 위험 신호 (질병관리청·서울아산병원·서울대병원 문구 기반, step5_followup_wording.md). 하나라도 '네'면 지금 진료
RED_FLAGS = ("headache_worse", "vomit", "nausea", "drowsy", "confused", "weak_side", "seizure", "vision", "leg", "urine")
PAIN_SITES = ("head", "neck_back", "hip_leg", "arm")
LEVELS = ("little", "much")
CMP = ("better", "same", "worse")
CARE = ("er", "clinic", "not_yet")
END_REASONS = ("recovered", "symptoms_left", "unconfirmed", "self", "not_a_fall")


def now_ms():
    return int(time.time() * 1000)


def kst_today(t):
    """Korea date (YYYY-MM-DD) of a ms time, whatever the server's own time zone."""
    return datetime.fromtimestamp(t / 1000, KST).date()


def real_date(value):
    """A real calendar date 'YYYY-MM-DD' (2026-02-31 is not), else None."""
    from datetime import date
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def daytime(t):
    """Move a time between 22:00 and 08:00 (Korea) to the next 08:00."""
    d = datetime.fromtimestamp(t / 1000, KST)
    if d.hour >= NIGHT_FROM:
        d = (d + timedelta(days=1)).replace(hour=NIGHT_TO, minute=0, second=0, microsecond=0)
    elif d.hour < NIGHT_TO:
        d = d.replace(hour=NIGHT_TO, minute=0, second=0, microsecond=0)
    else:
        return t
    return int(d.timestamp() * 1000)


# ---- 시작 ----
def _subject(conn, inc):
    """Who fell: the reported target or the home's only target, else the one person who answered right after."""
    import incidents
    targets = [r["user_id"] for r in conn.execute("SELECT user_id FROM incident_targets WHERE incident_id = ?", (inc["id"],))]
    targets = targets or incidents._victims(conn, inc["home_id"])
    if len(targets) == 1:
        return targets[0]
    who = {r["user_id"] for r in conn.execute("""SELECT user_id FROM incident_log WHERE incident_id = ? AND user_id IS NOT NULL
                                                 AND action IN ('self_ok', 'help')""", (inc["id"],))}
    who |= {r["answered_by"] for r in conn.execute("""SELECT answered_by FROM incident_answers WHERE incident_id = ? AND phase = 0
                                                      AND answered_on = 'own_phone' AND answered_by IS NOT NULL""", (inc["id"],))}
    return next(iter(who)) if len(who) == 1 else None


def start_in_transaction(conn, inc, at):
    """Called when an incident ends (closed or reported). Once per incident."""
    if conn.execute("SELECT 1 FROM incident_tracking WHERE incident_id = ?", (inc["id"],)).fetchone():
        return
    conn.execute("""INSERT INTO incident_tracking (incident_id, subject_id, state, created_at) VALUES (?, ?, 'active', ?)""",
                 (inc["id"], _subject(conn, inc), at))
    dues = [daytime(inc["detected_at"] + p * H) for p in PHASES]
    for i, p in enumerate(PHASES):
        close = dues[i + 1] if i + 1 < len(dues) else dues[i] + 24 * H
        conn.execute("""INSERT INTO incident_followups (incident_id, phase, due_at, close_at, status, created_at)
                        VALUES (?, ?, ?, ?, 'scheduled', ?)""", (inc["id"], p, max(dues[i], at), max(close, at + H), at))


# ---- 알림 ----
def _members(conn, group_id):
    return [r["id"] for r in conn.execute("SELECT id FROM users WHERE group_id = ? ORDER BY created_at", (group_id,))]


def _subject_or_targets(conn, inc, tr):
    import incidents
    if tr["subject_id"]:
        return [tr["subject_id"]]
    return incidents._victims(conn, inc["home_id"]) or _members(conn, inc["group_id"])


def _family_of(conn, inc, tr):
    me = set(_subject_or_targets(conn, inc, tr)) if tr["subject_id"] else set()
    return [u for u in _members(conn, inc["group_id"]) if u not in me]


def _tell(conn, inc, users, kind, actor, now, n):
    import alerts
    import push
    alerts.record(conn, inc["group_id"], inc["id"], users, kind, actor, now, n=n)
    push.queue(conn, inc["id"], inc["group_id"], users, kind, now, n=n)


# ---- 1분마다 (서버 백그라운드) ----
def tick(conn, now=None):
    now = now_ms() if now is None else now
    rows = conn.execute("""SELECT f.id FROM incident_followups f JOIN incident_tracking t ON t.incident_id = f.incident_id
                           WHERE t.state = 'active' AND f.status IN ('scheduled', 'due') AND f.due_at <= ?""", (now,)).fetchall()
    for r in rows:
        with db.transaction(conn):
            _tick_one(conn, r["id"], now)


def _tick_one(conn, fid, now):
    f = conn.execute("SELECT * FROM incident_followups WHERE id = ?", (fid,)).fetchone()
    tr = conn.execute("SELECT * FROM incident_tracking WHERE incident_id = ?", (f["incident_id"],)).fetchone() if f else None
    if not f or not tr or f["status"] not in ("scheduled", "due") or tr["state"] != "active":
        return
    inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (f["incident_id"],)).fetchone()
    if now >= f["close_at"]:
        conn.execute("UPDATE incident_followups SET status = 'missed' WHERE id = ?", (fid,))
        _maybe_finish(conn, inc, tr, now)
        return
    if f["status"] == "scheduled":
        conn.execute("UPDATE incident_followups SET status = 'due' WHERE id = ?", (fid,))
        _tell(conn, inc, _subject_or_targets(conn, inc, tr), "followup_due", None, now, f["phase"])
    if not f["reminded_at"] and now >= daytime(f["due_at"] + REMIND_AFTER_MS):   # 밤이면 아침 8시에 (결정 20)
        conn.execute("UPDATE incident_followups SET reminded_at = ? WHERE id = ?", (now, fid))
        _tell(conn, inc, _subject_or_targets(conn, inc, tr), "followup_reminder", None, now, f["phase"])
    if not f["family_alerted_at"] and now >= daytime(f["due_at"] + FAMILY_AFTER_MS):
        conn.execute("UPDATE incident_followups SET family_alerted_at = ? WHERE id = ?", (now, fid))
        _tell(conn, inc, _family_of(conn, inc, tr), "followup_missed", tr["subject_id"], now, f["phase"])


# ---- 답 ----
def _answers(conn, incident_id, phase):
    return {r["item"]: r["answer"] for r in conn.execute(
        "SELECT item, answer FROM incident_answers WHERE incident_id = ? AND phase = ? AND is_primary = 1 ORDER BY id",
        (incident_id, phase))}


def _pain(value):
    """'none' / 'site:level,...' -> {site: level}."""
    out = {}
    for part in str(value or "").split(","):
        site, _, level = part.partition(":")
        if site in PAIN_SITES and level in LEVELS:
            out[site] = level
    return out


def _previous(conn, inc, f):
    """The answers this check compares with: right after the fall (24 h), else the last answered check before it."""
    row = conn.execute("""SELECT phase FROM incident_followups WHERE incident_id = ? AND status = 'answered' AND due_at < ?
                          ORDER BY due_at DESC LIMIT 1""", (inc["id"], f["due_at"])).fetchone()
    return _answers(conn, inc["id"], row["phase"] if row else 0)


def _head_known(conn, inc):
    """Head impact: 'yes' / 'no' from right after the fall or a later check, else None (unconfirmed)."""
    for r in conn.execute("""SELECT answer FROM incident_answers WHERE incident_id = ? AND item = 'head' AND is_primary = 1
                             ORDER BY phase DESC, id DESC""", (inc["id"],)):
        if r["answer"] in ("yes", "no"):
            return r["answer"]
    return None


def questions(conn, inc, f, tr):
    """What this check asks (the screen shows only these)."""
    prev = _pain(_previous(conn, inc, f).get("pain"))
    cared = any(a.get("care") in ("er", "clinic") for a in (_answers(conn, inc["id"], p["phase"]) for p in conn.execute(
        "SELECT phase FROM incident_followups WHERE incident_id = ? AND status = 'answered'", (inc["id"],))))
    # 24시간 확인에서 한 번: 혼자 일어나기까지 1시간 넘게 걸렸는지 (진료용 기록의 고위험 기준, 7단계. 자세 보고와 함께 봄)
    long_lie = f["phase"] == 24 and not conn.execute(
        "SELECT 1 FROM incident_answers WHERE incident_id = ? AND item = 'long_lie'", (inc["id"],)).fetchone()
    return {"askWho": not tr["subject_id"], "askHead": _head_known(conn, inc) is None, "askLongLie": bool(long_lie),
            "redFlags": list(RED_FLAGS),
            "compare": [{"site": s, "level": lv} for s, lv in prev.items()], "compareWith": "fall" if f["phase"] == 24 else "previous",
            "cared": cared}


def _clean(raw, q, conn, inc):
    if not isinstance(raw, dict):
        raise AccountError(400, "답을 확인해 주세요.")
    out = {}
    if q["askHead"]:
        if raw.get("head") not in ("yes", "no", "unknown"):
            raise AccountError(400, "머리를 부딪혔는지 골라 주세요.", "head")
        out["head"] = raw["head"]
    if q.get("askLongLie"):
        if raw.get("longLie") not in ("yes", "no", "unknown"):
            raise AccountError(400, "혼자 일어나기까지 1시간 넘게 걸렸는지 골라 주세요.", "longLie")
        out["long_lie"] = raw["longLie"]
    flags = raw.get("redFlags")
    if not isinstance(flags, list) or any(x not in RED_FLAGS for x in flags):
        raise AccountError(400, "위험 신호 답을 확인해 주세요.", "redFlags")
    for k in RED_FLAGS:
        out["rf_" + k] = "yes" if k in flags else "no"
    pain = raw.get("pain")
    if pain != "none" and not _pain(pain):
        raise AccountError(400, "아픈 곳을 골라 주세요.", "pain")
    out["pain"] = "none" if pain == "none" else ",".join(f"{s}:{lv}" for s, lv in _pain(pain).items())
    cmp = raw.get("compare") or {}
    for c in q["compare"]:
        v = cmp.get(c["site"]) if isinstance(cmp, dict) else None
        if v not in CMP:
            raise AccountError(400, "전보다 어떤지 골라 주세요.", "compare")
        out["cmp_" + c["site"]] = v
    if raw.get("daily") not in ("yes", "no"):
        raise AccountError(400, "평소와 같은지 골라 주세요.", "daily")
    out["daily"] = raw["daily"]
    if raw.get("care") not in CARE:
        raise AccountError(400, "진료를 받았는지 골라 주세요.", "care")
    out["care"] = raw["care"]
    return out


def _result(conn, inc, f, tr, a, q):
    if any(a["rf_" + k] == "yes" for k in RED_FLAGS):
        return "now", []
    reasons = []
    now_pain = _pain(a["pain"])
    known = {c["site"] for c in q["compare"]}
    if any(a.get("cmp_" + s) == "worse" for s in known):
        reasons.append("worse")
    new = [s for s in now_pain if s not in known]
    if known and new:
        reasons.append("new_site")
    elif not known and any(now_pain[s] == "much" for s in new):
        reasons.append("much_first")
    head = a.get("head") or _head_known(conn, inc)
    subject = tr["subject_id"]
    if a["care"] == "not_yet" and head == "yes" and subject:
        import medications
        # 이 이유는 가족에게도 보이므로, 본인이 '사고 때 출혈 관련 약 알리기'에 동의했을 때만 씀 (동의 없이 약 사실을 드러내지 않음)
        if medications.consent(conn, subject, "share")["granted"] and medications.has_bleeding(conn, subject):
            reasons.append("head_bleeding_med")
    if f["phase"] in (72, EXTRA) and a["care"] == "not_yet" and any(a.get("cmp_" + s) in ("same", "worse") for s in known):
        reasons.append("not_better")
    return ("today" if reasons else "ok"), reasons


def _clean_uid(uid):
    uid = str(uid or "").strip()
    if not 8 <= len(uid) <= 64 or not uid.replace("-", "").isalnum():
        raise AccountError(400, "답 번호를 확인해 주세요.", "uid")
    return uid


def answer(conn, user_id, followup_id, raw, uid, subject_id=None, now=None):
    """One whole check, by the person or a family member for them. Returns {result, reasons, duplicate}."""
    now = now_ms() if now is None else now
    uid = _clean_uid(uid)
    with db.transaction(conn):
        me, inc, f, tr = _load(conn, user_id, followup_id)
        done = _duplicate(conn, f, uid)
        if done:
            return done
        q = _open_questions(conn, inc, f, tr)
        if q["askWho"]:
            import incidents
            if subject_id not in incidents._victims(conn, inc["home_id"]) + _members(conn, inc["group_id"]):
                raise AccountError(400, "누가 넘어졌는지 골라 주세요.", "subjectId")
            conn.execute("UPDATE incident_tracking SET subject_id = ? WHERE incident_id = ?", (subject_id, inc["id"]))
            tr = conn.execute("SELECT * FROM incident_tracking WHERE incident_id = ?", (inc["id"],)).fetchone()
        on = "own_phone" if me["id"] == tr["subject_id"] else "family_phone"
        return _save(conn, inc, f, tr, q, raw, uid, me["id"], on, None, now)


def _duplicate(conn, f, uid):
    row = conn.execute("SELECT incident_id, phase FROM incident_answers WHERE answer_uid = ?", (uid + ":daily",)).fetchone()
    if not row:
        return None
    if (row["incident_id"], row["phase"]) != (f["incident_id"], f["phase"]):
        raise AccountError(409, "이미 쓴 답 번호예요.")
    return {"result": f["result"], "reasons": json.loads(f["reasons"] or "[]"), "duplicate": True}


def _open_questions(conn, inc, f, tr):
    if tr["state"] != "active" or f["status"] != "due":
        raise AccountError(409, "지금 답할 수 있는 확인이 아니에요.")
    return questions(conn, inc, f, tr)


def _save(conn, inc, f, tr, q, raw, uid, by, on, device_id, now):
    """Store a cleaned check (inside the caller's transaction) and apply the rules."""
    a = _clean(raw, q, conn, inc)
    for item, value in a.items():
        conn.execute("""INSERT INTO incident_answers (answer_uid, incident_id, phase, item, answer, method, answered_by,
                        answered_on, device_id, at, received_at) VALUES (?, ?, ?, ?, ?, 'button', ?, ?, ?, ?, ?)""",
                     (f"{uid}:{item}", inc["id"], f["phase"], item, value, by, on, device_id, now, now))
    result, reasons = _result(conn, inc, f, tr, a, q)
    conn.execute("""UPDATE incident_followups SET status = 'answered', answered_at = ?, answered_by = ?, answered_on = ?,
                    result = ?, reasons = ? WHERE id = ?""", (now, by, on, result, json.dumps(reasons), f["id"]))
    if result != "ok":
        _tell(conn, inc, [u for u in _members(conn, inc["group_id"]) if u != by],
              "followup_now" if result == "now" else "followup_today", tr["subject_id"], now, f["phase"])
    if f["phase"] == 72 and any(a.get("cmp_" + c["site"]) in ("same", "worse") for c in q["compare"]):
        _extend(conn, inc, f, now)
    _maybe_finish(conn, inc, tr, now)
    return {"result": result, "reasons": reasons, "duplicate": False}


# ---- 감지 전용 공기계에서 답하기 (5-2단계) ----
def _device_rows(conn, device, incident_id):
    inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (str(incident_id or ""),)).fetchone()
    if not inc or inc["home_id"] != device["home_id"] or device["self_user_id"]:
        raise AccountError(404, "확인을 찾을 수 없어요.")
    tr = conn.execute("SELECT * FROM incident_tracking WHERE incident_id = ?", (inc["id"],)).fetchone()
    f = conn.execute("""SELECT * FROM incident_followups WHERE incident_id = ? AND status = 'due'
                         ORDER BY due_at LIMIT 1""", (inc["id"],)).fetchone()
    return inc, tr, f


def device_due(conn, device):
    """For the status signal of a spare detector phone: the check it may answer now {incidentId, followupId, phase}."""
    if device["self_user_id"]:
        return None   # '이 휴대폰으로 감지'는 본인 폰이라 웹앱이 물음
    r = conn.execute("""SELECT f.id, f.phase, f.incident_id FROM incident_followups f
                         JOIN incident_tracking t ON t.incident_id = f.incident_id
                         JOIN incidents i ON i.id = f.incident_id
                         WHERE i.home_id = ? AND t.state = 'active' AND t.subject_id IS NOT NULL AND f.status = 'due'
                         ORDER BY f.due_at LIMIT 1""", (device["home_id"],)).fetchone()
    return {"incidentId": r["incident_id"], "followupId": r["id"], "phase": r["phase"]} if r else None


def device_symptom(conn, device, incident_id, now=None):
    """'도와줘' on the detector phone's check screen (button or voice, 6단계): the family is told at once."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        inc, tr, _ = _device_rows(conn, device, incident_id)
        if not tr or tr["state"] != "active":
            raise AccountError(409, "이미 끝난 확인이에요.")
        n = conn.execute("SELECT COUNT(*) FROM incident_log WHERE incident_id = ? AND action = 'followup_symptom'", (inc["id"],)).fetchone()[0] + 1
        conn.execute("INSERT INTO incident_log (incident_id, at, action, user_id, n) VALUES (?, ?, 'followup_symptom', NULL, ?)",
                     (inc["id"], now, n))
        _tell(conn, inc, _members(conn, inc["group_id"]), "followup_symptom", tr["subject_id"], now, n)


def device_state(conn, device, incident_id):
    """What the detector phone's check screen shows: {ask, followupId, phase, questions, reason}. No names."""
    inc, tr, f = _device_rows(conn, device, incident_id)
    if not tr or tr["state"] != "active":
        return {"ask": False, "reason": "ended"}
    if not f:
        return {"ask": False, "reason": "none"}
    if not tr["subject_id"]:
        return {"ask": False, "reason": "who_unknown"}   # 누가 넘어졌는지는 가족 폰에서 (이름을 보여 주지 않음)
    q = questions(conn, inc, f, tr)
    return {"ask": True, "followupId": f["id"], "phase": f["phase"], "questions": {k: v for k, v in q.items() if k != "askWho"}}


def device_answer(conn, device, incident_id, followup_id, raw, uid, now=None):
    now = now_ms() if now is None else now
    uid = _clean_uid(uid)
    with db.transaction(conn):
        inc, tr, _ = _device_rows(conn, device, incident_id)
        try:
            fid = int(followup_id)
        except (TypeError, ValueError):
            fid = -1
        f = conn.execute("SELECT * FROM incident_followups WHERE id = ? AND incident_id = ?", (fid, inc["id"])).fetchone()
        if not f or not tr:
            raise AccountError(404, "확인을 찾을 수 없어요.")
        done = _duplicate(conn, f, uid)
        if done:
            return done
        q = _open_questions(conn, inc, f, tr)
        if q["askWho"]:
            raise AccountError(409, "누가 넘어졌는지 가족 휴대폰에서 먼저 정해 주세요.")
        return _save(conn, inc, f, tr, q, raw, uid, None, "detector_phone", device["id"], now)


def _extend(conn, inc, f, now):
    if conn.execute("SELECT 1 FROM incident_followups WHERE incident_id = ? AND phase = ?", (inc["id"], EXTRA)).fetchone():
        return
    due = daytime(f["due_at"] + 24 * H)
    conn.execute("""INSERT INTO incident_followups (incident_id, phase, due_at, close_at, status, created_at)
                    VALUES (?, ?, ?, ?, 'scheduled', ?)""", (inc["id"], EXTRA, due, due + 24 * H, now))


def _maybe_finish(conn, inc, tr, now):
    rows = conn.execute("SELECT * FROM incident_followups WHERE incident_id = ? ORDER BY due_at", (inc["id"],)).fetchall()
    if any(r["status"] in ("scheduled", "due") for r in rows):
        return
    last = rows[-1]
    if any(r["status"] == "missed" for r in rows) or _head_known(conn, inc) is None:
        reason = "unconfirmed"   # 끝까지 확인 안 된 것이 있으면 회복으로 끝내지 않음
    else:
        a = _answers(conn, inc["id"], last["phase"])
        cmps = [v for k, v in a.items() if k.startswith("cmp_")]
        compared = {k[4:] for k in a if k.startswith("cmp_")}
        # 아픈 곳이 없거나, 아팠던 곳이 모두 좋아졌고 새로 아픈 곳이 없을 때만 회복 (2026-11-23 점검: 비교할 곳이 없는데 아프면 회복 아님)
        pain_ok = a.get("pain") == "none" or (cmps and all(v == "better" for v in cmps) and set(_pain(a.get("pain"))) <= compared)
        recovered = pain_ok and last["result"] == "ok" and a.get("daily") == "yes"
        reason = "recovered" if recovered else "symptoms_left"
    _end(conn, inc["id"], reason, None, now)


def _end(conn, incident_id, reason, by, now):
    conn.execute("UPDATE incident_tracking SET state = 'ended', end_reason = ?, ended_by = ?, ended_at = ? WHERE incident_id = ?",
                 (reason, by, now, incident_id))
    conn.execute("UPDATE incident_followups SET status = 'cancelled' WHERE incident_id = ? AND status IN ('scheduled', 'due')",
                 (incident_id,))


def _load(conn, user_id, followup_id):
    me = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not me:
        raise AccountError(401, "로그인이 필요해요. 다시 로그인해 주세요.")
    try:
        fid = int(followup_id)
    except (TypeError, ValueError):
        fid = -1
    f = conn.execute("SELECT * FROM incident_followups WHERE id = ?", (fid,)).fetchone()
    inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (f["incident_id"],)).fetchone() if f else None
    if not inc or not me["group_id"] or inc["group_id"] != me["group_id"]:
        raise AccountError(404, "확인을 찾을 수 없어요.")
    tr = conn.execute("SELECT * FROM incident_tracking WHERE incident_id = ?", (inc["id"],)).fetchone()
    return me, inc, f, tr


def _tracking(conn, user_id, incident_id):
    me = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    inc = conn.execute("SELECT * FROM incidents WHERE id = ?", (str(incident_id or ""),)).fetchone()
    if not me or not inc or not me["group_id"] or inc["group_id"] != me["group_id"]:
        raise AccountError(404, "사고를 찾을 수 없어요.")
    tr = conn.execute("SELECT * FROM incident_tracking WHERE incident_id = ?", (inc["id"],)).fetchone()
    if not tr:
        raise AccountError(404, "추적 확인이 없어요.")
    return me, inc, tr


def forget_in_transaction(conn, user_id, now=None):
    """그룹을 나가거나 내보내질 때: 그 사람의 진행 중인 추적을 '확인 안 됨'으로 끝냄 (남은 확인 알림이 가족에게 가지 않게)."""
    now = now_ms() if now is None else now
    for r in conn.execute("SELECT incident_id FROM incident_tracking WHERE subject_id = ? AND state = 'active'", (user_id,)).fetchall():
        _end(conn, r["incident_id"], "unconfirmed", None, now)


def end(conn, user_id, incident_id, reason, now=None):
    """'self' (다 나았어요) or 'not_a_fall' (잘못 감지), by the person or a family member."""
    now = now_ms() if now is None else now
    if reason not in ("self", "not_a_fall"):
        raise AccountError(400, "끝내는 이유를 확인해 주세요.", "reason")
    with db.transaction(conn):
        me, inc, tr = _tracking(conn, user_id, incident_id)
        if tr["state"] != "active":
            raise AccountError(409, "이미 끝난 확인이에요.")
        _end(conn, inc["id"], reason, me["id"], now)


def symptom(conn, user_id, incident_id, now=None):
    """'증상이 생겼어요' during the tracking: the family is told at once (the screen shows the 'see a doctor now' page)."""
    now = now_ms() if now is None else now
    with db.transaction(conn):
        me, inc, tr = _tracking(conn, user_id, incident_id)
        if tr["state"] != "active":
            raise AccountError(409, "이미 끝난 확인이에요.")
        n = conn.execute("SELECT COUNT(*) FROM incident_log WHERE incident_id = ? AND action = 'followup_symptom'", (inc["id"],)).fetchone()[0] + 1
        conn.execute("INSERT INTO incident_log (incident_id, at, action, user_id, n) VALUES (?, ?, 'followup_symptom', ?, ?)",
                     (inc["id"], now, me["id"], n))
        _tell(conn, inc, [u for u in _members(conn, inc["group_id"]) if u != me["id"]], "followup_symptom", me["id"], now, n)


# ---- 화면 ----
def summary(conn, inc):
    tr = conn.execute("SELECT * FROM incident_tracking WHERE incident_id = ?", (inc["id"],)).fetchone()
    if not tr:
        return None
    checks = []
    for f in conn.execute("SELECT * FROM incident_followups WHERE incident_id = ? ORDER BY due_at, id", (inc["id"],)):
        c = {"id": f["id"], "phase": f["phase"], "dueAt": f["due_at"], "status": f["status"], "result": f["result"],
             "reasons": json.loads(f["reasons"] or "[]"), "answeredAt": f["answered_at"], "answeredBy": f["answered_by"],
             "answeredOn": f["answered_on"]}
        if f["status"] == "answered":
            c["answers"] = _answers(conn, inc["id"], f["phase"])
        if f["status"] == "due" and tr["state"] == "active":
            c["questions"] = questions(conn, inc, f, tr)
        checks.append(c)
    return {"state": tr["state"], "subjectId": tr["subject_id"], "endReason": tr["end_reason"], "endedAt": tr["ended_at"],
            "endedBy": tr["ended_by"], "checks": checks}
