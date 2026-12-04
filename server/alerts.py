"""Notifications for the new web app: the in-app notification center and the SMS delivery queue (D stage).

Two different things are recorded separately:
  notifications            what the family should know (the app's notification center). A row means
                           "recorded for this person", not "delivered to the phone".
  notification_deliveries  each attempt to deliver it through a channel. Only SMS for now, and only through
                           MockSmsSender: status 'simulated' means nothing was sent. 'sent' is reserved for a real
                           SMS company, which is connected later (G stage) by implementing SmsSender.
  telegram_deliveries      the incident's alerts for the group's registered Telegram chats (legacy_devices.py
                           'telegram add'), text only, once per incident/chat/kind/number. Sent with the existing
                           guardian bot (TelegramChannel); tests use FakeTelegramSender ('simulated').

No real SMS, call or 119 request is made anywhere in this module.
"""
import secrets

import db

MAX_ATTEMPTS = 3
RETRY_BACKOFF_MS = (30_000, 120_000)   # 실패 후 다시 시도까지 (1번째 실패, 2번째 실패)
LEASE_MS = 60_000                      # 보내는 중 서버가 멈추면 이 시간 뒤 다시 시도
BATCH = 20

# 알림센터 문장 ({home}: 받는 사람 기준 집 이름)
NOTIF_TEXT = {
    "family_alert": "{home} · {loc}: 낙상 후 60초 동안 응답이 없어요",
    "help": "{home} · {loc}: {name}님이 도움을 요청했어요 ({n}번째)",
    "self_ok": "{home} · {loc}: {name}님이 괜찮다고 응답했어요. 부상 확인을 하고 있어요",
    "injury_red": "{home} · {loc}: {name}님이 부상 확인에서 위험한 답을 했어요. 확인해 주세요",
    "injury_done": "{home} · {loc}: {name}님이 부상 확인을 마쳐 사고가 종료됐어요",
    "injury_incomplete": "{home} · {loc}: 부상 질문에 끝까지 답하지 않았어요. 괜찮은지 직접 연락해 보세요",   # UX 점검 3-2
    # 가족 알림 전에 '괜찮아요'로 끝난 낙상도 가족이 알게 (UX 점검 필4, 2026-12-04)
    "quiet_closed": "{home} · {loc}: 낙상이 감지됐지만 {name}님이 괜찮다고 답했어요. 안부를 여쭤 보세요",
    "quiet_incomplete": "{home} · {loc}: 낙상이 감지됐고 {name}님이 괜찮다고 했지만 부상 질문에 끝까지 답하지 않았어요. 직접 연락해 보세요",
    "checking_stale": "{home} · {loc}: {name}님이 확인을 맡은 지 15분이 지났어요. 아직 끝나지 않았으면 대신 확인해 주세요",
    "retaken": "{home} · {loc}: {name}님이 대신 확인을 맡았어요",
    "false_alarm": "{home} · {loc}: {name}님이 잘못 감지된 낙상 알림이라고 끝냈어요",
    "checked": "{home} · {loc}: {name}님이 확인하고 있어요",
    "closed": "{home} · {loc}: {name}님이 괜찮은 것을 확인하고 종료했어요",
    "reported": "{home} · {loc}: {name}님이 모의 119에 신고했어요",
    "auto_reported": "{home} · {loc}: 아무도 확인하지 않아 모의 119에 자동으로 신고했어요",
    "redetected": "{home} · {loc}: 확인 중인 사고에서 다시 넘어짐이 감지됐어요",
    "checking_reminder": "{home} · {loc}: 아직 확인 중인 사고예요. 확인을 마치면 종료해 주세요",
    "checker_left": "{home} · {loc}: 확인하던 가족이 그룹을 떠났어요. 다른 가족이 확인해 주세요",
    # 사고와 관계없는 그룹 알림 (사용자 결정 2026-10-30)
    "member_joined": "{name}님이 그룹에 들어왔어요",
    "member_removed": "{name}님이 가족 한 명을 그룹에서 내보냈어요",
    # 감지 기기·집 알림 (사고 없음, 알림 설정을 따름). {loc} = notifications.detail
    "device_problem": "{home} · {loc}: 감지 기기가 멈췄어요. 기기를 확인해 주세요",
    "device_back": "{home} · {loc}: 감지 기기가 다시 연결됐어요",
    "device_low_battery": "{home} · {loc}: 감지 기기의 배터리가 얼마 남지 않았어요. 충전기를 꽂아 주세요",
    "device_help": "{home} · {loc}: 감지 폰에서 도움을 요청했어요. 확인해 주세요",
    # 낙상 뒤 확인 (followups.py)
    "followup_due": "{home}: 낙상 뒤 확인 시간이에요. 몇 가지만 답해 주세요",
    "followup_reminder": "{home}: 낙상 뒤 확인에 아직 답하지 않았어요. 답해 주세요",
    "followup_missed": "{home}: 낙상 뒤 확인에 2시간째 답이 없어요. 연락해 보세요",
    "followup_now": "{home}: 낙상 뒤 확인에서 위험 신호가 있었어요. 지금 바로 진료가 필요해요",
    "followup_today": "{home}: 낙상 뒤 확인에서 오늘 진료를 권하는 답이 있었어요",
    "followup_symptom": "{home}: {name}님이 낙상 뒤 '증상이 생겼어요'를 눌렀어요. 바로 확인해 주세요",
    "home_changed": "{home}: {name}님이 {loc}",
    # 하루 첫 모습 확인 (daily_check.py)
    "daily_consent": "{home}: {name}님이 '하루 첫 모습 확인'을 켜려고 해요. 동의해 주시면 시작돼요",
    "daily_missed": "{home}: 아직 오늘 모습이 확인되지 않았어요. 전화로 안부를 여쭤 보세요",
    "daily_seen": "{home}: {loc}",
}
# 문자 문장 (이름·건강 정보·주소는 넣지 않음)
SMS_TEXT = {
    "family_alert": "[지킴이] {home} {loc}에서 낙상이 감지됐는데 응답이 없어요. 앱에서 확인해 주세요.",
    "help": "[지킴이] {home} {loc}에서 낙상 후 도움을 요청했어요. 앱에서 확인해 주세요.",
    "injury_red": "[지킴이] {home} {loc}에서 낙상 후 부상이 의심돼요. 앱에서 확인해 주세요.",
    "checker_left": "[지킴이] {home} {loc} 낙상을 확인하던 가족이 그룹을 떠났어요. 앱에서 확인해 주세요.",
    "reported": "[지킴이] {home} {loc} 낙상: 모의 119 신고가 기록됐어요(실제 119에는 연락되지 않았어요). 앱에서 확인해 주세요.",
    "auto_reported": "[지킴이] {home} {loc} 낙상: 아무도 확인하지 않아 모의 119 자동 신고가 기록됐어요(실제 119에는 연락되지 않았어요). 앱에서 확인해 주세요.",
}


# ---- 문자 발송 모듈 ----
class SmsError(Exception):
    def __init__(self, message, retryable=True):
        super().__init__(message)
        self.retryable = retryable


class SmsSender:
    """Interface for an SMS company. send() returns the company's message id or raises SmsError.
    simulated=True means the sender never contacts anyone (its successes are recorded as 'simulated')."""
    name = "base"
    simulated = True

    def send(self, phone, body):
        raise NotImplementedError


class MockSmsSender(SmsSender):
    """Records what would have been sent. Never uses the network. For tests: fail_plan is a list of SmsError
    (or None for success) used in order for the next sends."""
    name = "mock"
    simulated = True

    def __init__(self, fail_plan=None, keep=100):
        self.sent = []
        self.fail_plan = list(fail_plan or [])
        self.keep = keep

    def send(self, phone, body):
        if self.fail_plan:
            error = self.fail_plan.pop(0)
            if error is not None:
                raise error
        ref = f"mock_{secrets.token_hex(6)}"
        self.sent.append({"phone": phone, "body": body, "ref": ref})
        del self.sent[:-self.keep]
        return ref


def build_sender(env):
    """Only the mock sender exists. A real company is added in G stage (SMS_PROVIDER, API key, sender number)."""
    provider = (env.get("SMS_PROVIDER") or "mock").strip().lower()
    if provider != "mock":
        print(f"[sms] SMS_PROVIDER={provider!r} 는 아직 연결되지 않았어요 → 모의 발송만 합니다 (실제 문자 없음)")
    return MockSmsSender()


# ---- 기록 ----
def _home_name(conn, home_id, viewer_id, names):
    """Same rule as Sel.homeName: my home = '우리 집', otherwise the targets' (or linked people's) names."""
    linked = conn.execute("""SELECT u.id, u.is_target FROM users u JOIN home_members hm ON hm.user_id = u.id
                             WHERE hm.home_id = ? ORDER BY hm.linked_at""", (home_id,)).fetchall()
    if any(r["id"] == viewer_id for r in linked):
        return "우리 집"
    people = [r["id"] for r in linked if r["is_target"]] or [r["id"] for r in linked]
    shown = [names[p] for p in people if p in names]
    return "·".join(shown) + "님 댁" if shown else "등록된 집"


def record(conn, group_id, incident_id, user_ids, kind, actor_id, now, n=0, sms=False):
    """Record a notification for each person (once per incident/person/kind/n) and, if sms, queue an SMS.
    Called inside the incident's transaction, so it is saved together with the change it describes."""
    if not user_ids:
        return
    inc = conn.execute("SELECT home_id, location FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM users WHERE group_id = ?", (group_id,))}
    for uid in dict.fromkeys(user_ids):
        nid = f"n_{secrets.token_hex(8)}"
        cur = conn.execute("""INSERT OR IGNORE INTO notifications (id, group_id, user_id, incident_id, kind, actor_id, n,
                                                                  created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                           (nid, group_id, uid, incident_id, kind, actor_id, n, now))
        if cur.rowcount and sms and kind in SMS_TEXT:
            body = SMS_TEXT[kind].format(home=_home_name(conn, inc["home_id"], uid, names), loc=inc["location"])
            conn.execute("""INSERT INTO notification_deliveries (notification_id, channel, status, body, next_attempt_at,
                                                                 created_at, updated_at)
                            VALUES (?, 'sms', 'pending', ?, ?, ?, ?)""", (nid, body, now, now, now))


def record_group(conn, group_id, user_ids, kind, actor_id, now):
    """A notification about the group itself (no incident): once per person. now in ms."""
    for uid in dict.fromkeys(user_ids):
        conn.execute("""INSERT INTO notifications (id, group_id, user_id, incident_id, kind, actor_id, n, created_at)
                        VALUES (?, ?, ?, NULL, ?, ?, 0, ?)""", (f"n_{secrets.token_hex(8)}", group_id, uid, kind, actor_id, now))


def wanting(conn, user_ids, pref):
    """The people whose notification setting (accounts.DEFAULT_PREFS) is on."""
    import accounts   # accounts 가 이 모듈을 함수 안에서 쓰므로 여기서도 함수 안에서 불러옴
    out = []
    for uid in dict.fromkeys(user_ids):
        row = conn.execute("SELECT prefs FROM users WHERE id = ?", (uid,)).fetchone()
        if row and accounts._prefs(row["prefs"]).get(pref, True):
            out.append(uid)
    return out


def record_place(conn, group_id, user_ids, kind, home_id, detail, actor_id, now):
    """A notification about a home (no incident). now in ms."""
    for uid in dict.fromkeys(user_ids):
        conn.execute("""INSERT INTO notifications (id, group_id, user_id, incident_id, kind, actor_id, n, created_at,
                                                   home_id, detail)
                        VALUES (?, ?, ?, NULL, ?, ?, 0, ?, ?, ?)""",
                     (f"n_{secrets.token_hex(8)}", group_id, uid, kind, actor_id, now, home_id, detail))


def tell_home(conn, home_id, actor_id, what, now):
    """Inside the change's transaction: tell the others linked to the home what was changed (setting 'home'). The
    value itself is never in the text. now in ms."""
    home = conn.execute("SELECT group_id FROM homes WHERE id = ?", (home_id,)).fetchone()
    others = [r["user_id"] for r in conn.execute("SELECT user_id FROM home_members WHERE home_id = ?", (home_id,))
              if r["user_id"] != actor_id]
    record_place(conn, home["group_id"], wanting(conn, others, "home"), "home_changed", home_id, what, actor_id, now)


def for_user(conn, user_id, group_id, names, limit):
    rows = conn.execute("""SELECT n.*, i.home_id AS incident_home, i.location FROM notifications n
                           LEFT JOIN incidents i ON i.id = n.incident_id
                           WHERE n.user_id = ? AND n.group_id = ? ORDER BY n.created_at DESC LIMIT ?""",
                        (user_id, group_id, limit)).fetchall()
    out = []
    for r in reversed(rows):
        home_id = r["incident_home"] or r["home_id"]
        home = _home_name(conn, home_id, user_id, names) if home_id else "집"
        text = NOTIF_TEXT.get(r["kind"], r["kind"]).format(home=home, loc=r["location"] or r["detail"] or "",
                                                            name=names.get(r["actor_id"], "가족"), n=r["n"] or 1)
        out.append({"id": r["id"], "groupId": r["group_id"], "to": [user_id], "text": text, "at": r["created_at"],
                    "kind": r["kind"], "incidentId": r["incident_id"], "read": r["read_at"] is not None,
                    "homeId": home_id})   # 사고 없는 알림도 눌러서 그 집으로 (UX 점검 2026-12-03 권12)
    return out


def mark_read(conn, user_id, now):
    with db.transaction(conn):
        conn.execute("UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL", (now, user_id))


# ---- 문자 발송 처리 (서버 감시 작업이 1초마다 부름) ----
def process_due(conn, sender, now):
    """Send the SMS deliveries that are due. Returns the number processed.

    Claims rows first (attempts + 1, next try after LEASE_MS) in a transaction, then sends outside it, so a
    crash while sending only delays a retry and the same delivery is never sent by two workers at once."""
    with db.transaction(conn):
        rows = conn.execute("""SELECT d.*, u.phone FROM notification_deliveries d
                               JOIN notifications n ON n.id = d.notification_id JOIN users u ON u.id = n.user_id
                               WHERE d.status IN ('pending', 'retry') AND d.next_attempt_at <= ?
                               ORDER BY d.id LIMIT ?""", (now, BATCH)).fetchall()
        for r in rows:
            conn.execute("UPDATE notification_deliveries SET attempts = attempts + 1, next_attempt_at = ?, updated_at = ? "
                         "WHERE id = ?", (now + LEASE_MS, now, r["id"]))
    for r in rows:
        attempts = r["attempts"] + 1
        try:
            ref = sender.send(r["phone"], r["body"])
            status, error, next_at = ("simulated" if sender.simulated else "sent"), None, None
        except SmsError as e:
            ref, error = None, str(e)[:200]
            if e.retryable and attempts < MAX_ATTEMPTS:
                status, next_at = "retry", now + RETRY_BACKOFF_MS[min(attempts, len(RETRY_BACKOFF_MS)) - 1]
            else:
                status, next_at = "failed", None
        except Exception as e:   # 발송 모듈의 예상하지 못한 오류도 다시 시도
            ref, error = None, f"{type(e).__name__}: {e}"[:200]
            status, next_at = ("retry", now + RETRY_BACKOFF_MS[0]) if attempts < MAX_ATTEMPTS else ("failed", None)
        with db.transaction(conn):
            conn.execute("""UPDATE notification_deliveries SET status = ?, provider = ?, provider_ref = ?, last_error = ?,
                            next_attempt_at = ?, updated_at = ? WHERE id = ?""",
                         (status, sender.name, ref, error, next_at, now, r["id"]))
    return len(rows)


# ---- 텔레그램: 새 사고의 알림 수단 (기존 보호자 대화방, 글자만, 버튼 없음) ----
# 그룹 단위로 사고·대화방·종류·회차마다 한 번. 응답·확인·종료는 새 웹앱에서 (텔레그램 버튼 연동은 나중 단계)
TELEGRAM_TEXT = {
    "family_alert": "[지킴이] {home} {loc}에서 낙상이 감지됐는데 60초 동안 응답이 없어요. 앱에서 확인해 주세요.",
    "help": "[지킴이] {home} {loc}: 낙상 후 {name}님이 도움을 요청했어요 ({n}번째). 앱에서 확인해 주세요.",
    "self_ok": "[지킴이] {home} {loc}: {name}님이 괜찮다고 응답했어요.",
    "injury_red": "[지킴이] {home} {loc}: {name}님이 낙상 후 부상 확인에서 위험한 답을 했어요. 앱에서 확인해 주세요.",
    "checked": "[지킴이] {home} {loc}: {name}님이 확인하고 있어요. 자동 신고는 멈췄어요.",
    "checker_left": "[지킴이] {home} {loc}: 확인하던 가족이 그룹을 떠났어요. 다른 가족이 앱에서 확인해 주세요.",
    "closed": "[지킴이] {home} {loc}: {name}님이 괜찮은 것을 확인하고 종료했어요.",
    "reported": "[지킴이] {home} {loc}: {name}님이 모의 119 신고를 기록했어요 (실제 119에는 연락되지 않았어요).",
    "auto_reported": "[지킴이] {home} {loc}: 아무도 확인하지 않아 모의 119 자동 신고가 기록됐어요 (실제 119에는 연락되지 않았어요).",
}


class TelegramChannel:
    """Sends text through the existing TelegramNotifier (notifiers.py). Real messages: successes are 'sent'."""
    name = "telegram"
    simulated = False

    def __init__(self, token):
        self._token = token

    def send(self, chat_id, text):
        from notifiers import Notification, NotifyError, TelegramNotifier
        try:
            TelegramNotifier(self._token, chat_id).send(Notification(kind="incident", event_id="incident", text=text))
        except NotifyError as e:
            raise SmsError(str(e), retryable=e.retryable)
        return None


class FakeTelegramSender:
    """For tests: records messages, never uses the network. Successes are recorded as 'simulated'."""
    name = "fake-telegram"
    simulated = True

    def __init__(self, fail_plan=None):
        self.sent = []
        self.fail_plan = list(fail_plan or [])

    def send(self, chat_id, text):
        if self.fail_plan:
            error = self.fail_plan.pop(0)
            if error is not None:
                raise error
        self.sent.append({"chat_id": chat_id, "text": text})
        return None


def build_telegram(env):
    """The Telegram channel when TELEGRAM_BOT_TOKEN is set (the same bot as the old guardian alerts), else None."""
    token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    return TelegramChannel(token) if token else None


def _group_home_name(conn, home_id, names):
    """Home name for a group chat (no '우리 집'): the detection targets' names, else the linked people's."""
    linked = conn.execute("""SELECT u.id, u.is_target FROM users u JOIN home_members hm ON hm.user_id = u.id
                             WHERE hm.home_id = ? ORDER BY hm.linked_at""", (home_id,)).fetchall()
    people = [r["id"] for r in linked if r["is_target"]] or [r["id"] for r in linked]
    shown = [names[p] for p in people if p in names]
    return "·".join(shown) + "님 댁" if shown else "등록된 집"


def queue_telegram(conn, group_id, incident_id, kind, actor_id, now, n=0):
    """Queue one text message per registered chat of the group (inside the incident's transaction)."""
    if kind not in TELEGRAM_TEXT:
        return
    chats = [r["chat_id"] for r in conn.execute("SELECT chat_id FROM telegram_routes WHERE group_id = ?", (group_id,))]
    if not chats:
        return
    inc = conn.execute("SELECT home_id, location, source FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM users WHERE group_id = ?", (group_id,))}
    body = TELEGRAM_TEXT[kind].format(home=_group_home_name(conn, inc["home_id"], names), loc=inc["location"],
                                      name=names.get(actor_id, "가족"), n=n or 1)
    if inc["source"] == "dev":
        body = "[개발 시험] " + body
    for chat_id in chats:
        conn.execute("""INSERT OR IGNORE INTO telegram_deliveries (incident_id, chat_id, kind, n, status, body,
                                                                   next_attempt_at, created_at, updated_at)
                        VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)""",
                     (incident_id, chat_id, kind, n, body, now, now, now))


def process_telegram_due(conn, sender, now):
    """Send the Telegram messages that are due (same claim / retry rules as SMS). Without a Telegram channel
    (no TELEGRAM_BOT_TOKEN) due messages are marked failed so they do not pile up."""
    with db.transaction(conn):
        rows = conn.execute("""SELECT * FROM telegram_deliveries WHERE status IN ('pending', 'retry') AND next_attempt_at <= ?
                               ORDER BY id LIMIT ?""", (now, BATCH)).fetchall()
        for r in rows:
            conn.execute("UPDATE telegram_deliveries SET attempts = attempts + 1, next_attempt_at = ?, updated_at = ? "
                         "WHERE id = ?", (now + LEASE_MS, now, r["id"]))
    for r in rows:
        attempts = r["attempts"] + 1
        if sender is None:
            status, error, next_at = "failed", "텔레그램 설정 없음 (TELEGRAM_BOT_TOKEN)", None
        else:
            try:
                sender.send(r["chat_id"], r["body"])
                status, error, next_at = ("simulated" if sender.simulated else "sent"), None, None
            except SmsError as e:
                error = str(e)[:200]
                if e.retryable and attempts < MAX_ATTEMPTS:
                    status, next_at = "retry", now + RETRY_BACKOFF_MS[min(attempts, len(RETRY_BACKOFF_MS)) - 1]
                else:
                    status, next_at = "failed", None
            except Exception as e:
                error = f"{type(e).__name__}: {e}"[:200]
                status, next_at = ("retry", now + RETRY_BACKOFF_MS[0]) if attempts < MAX_ATTEMPTS else ("failed", None)
        with db.transaction(conn):
            conn.execute("""UPDATE telegram_deliveries SET status = ?, last_error = ?, next_attempt_at = ?, updated_at = ?
                            WHERE id = ?""", (status, error, next_at, now, r["id"]))
    return len(rows)
