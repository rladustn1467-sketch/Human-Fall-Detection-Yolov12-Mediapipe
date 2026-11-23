"""Posture reports during an open incident (4단계). Only what a detector phone summarised over ~10 s is stored.

The phone sends one of lying / not_lying / not_seen / unknown and a person count with its status signal while an
incident is open in its home (the server then asks for a signal every 10 s). Measured on UR Fall with the app's own
pipeline (research_notes/낙상 후 대응 기능 설계/step4_posture.md): 'lying' is rarely wrong (1 of 86 windows of a person
not lying), but a person lying on the floor is often reported as not_lying or not_seen. So the family is only told
(사용자 결정 2026-11-16):
  - "누운 자세 확인" when the last report (at most 20 s old) says lying,
  - "카메라가 사람을 찾지 못함 (누워 있어도 그럴 수 있어요)" for not_seen,
  - otherwise "현재 상태 미확인"; not_lying is stored but never shown as such.
'Standing up' is never decided (결정 2: always "기립 상태 미확인"). The fall itself counts as a lying observation.
Lying stretches are only the confirmed ones (gaps over 20 s split them); they are never presented as the whole time
the person lay on the floor.
"""
POSTURES = ("lying", "not_lying", "not_seen", "unknown")
SOURCES = ("fall_event", "heartbeat")
REPORT_SECONDS = 10           # 사고가 열린 동안 상태 신호 간격 (결정 1)
CURRENT_MS = 20_000           # 마지막 보고가 이보다 오래되면 '현재 상태 미확인' (결정 1)


def open_incident(conn, home_id):
    row = conn.execute("""SELECT id FROM incidents WHERE home_id = ? AND status NOT IN ('closed', 'reported')
                          ORDER BY detected_at DESC LIMIT 1""", (home_id,)).fetchone()
    return row["id"] if row else None


def record_in_transaction(conn, incident_id, device_id, posture, persons, at, source="heartbeat"):
    if posture not in POSTURES or source not in SOURCES:
        return
    persons = persons if isinstance(persons, int) and not isinstance(persons, bool) and 0 <= persons <= 9 else None
    conn.execute("""INSERT INTO incident_posture (incident_id, device_id, posture, persons, observed_at, source)
                    VALUES (?, ?, ?, ?, ?, ?)""", (incident_id, device_id, posture, persons, at, source))


def clean(report):
    """The phone's summary {posture, persons} or None when it is not usable."""
    if not isinstance(report, dict) or report.get("posture") not in POSTURES:
        return None
    persons = report.get("persons")
    return {"posture": report["posture"], "persons": persons if isinstance(persons, int) and not isinstance(persons, bool) else None}


def summary(conn, inc, now):
    """For screens: {current: lying|not_seen|unknown, currentAt, multi, lastLyingAt, lyingRuns: [[from, to], ...]}."""
    rows = conn.execute("""SELECT posture, persons, observed_at FROM incident_posture WHERE incident_id = ?
                           ORDER BY observed_at, id""", (inc["id"],)).fetchall()
    runs, last_lying = [], None
    for r in rows:
        if r["posture"] != "lying":
            continue
        t = r["observed_at"]
        if runs and t - runs[-1][1] <= CURRENT_MS:
            runs[-1][1] = t
        else:
            runs.append([t, t])
        last_lying = t
    last = rows[-1] if rows else None
    ended = inc["status"] in ("closed", "reported")
    fresh = last is not None and not ended and now - last["observed_at"] <= CURRENT_MS
    current = last["posture"] if fresh and last["posture"] in ("lying", "not_seen") else "unknown"
    return {"current": current, "currentAt": last["observed_at"] if current != "unknown" else None,
            "multi": bool(fresh and (last["persons"] or 0) >= 2),
            "lastLyingAt": last_lying, "lyingRuns": runs}
