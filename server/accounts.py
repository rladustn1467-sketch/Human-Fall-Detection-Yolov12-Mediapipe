"""Accounts for the family web app (/app/next): sign-up, log-in sessions, family groups and invite codes.

Stage B. Uses the SQLite database from db.py (tables added by migration 2). Nothing here touches the
older system (events.json, residents.json, access_token.txt, Telegram); detectors, the PC dashboard
and the Android app keep using the shared access token.

Security choices
  - passwords: hashlib.scrypt with a random salt per user; the plain password is never stored or logged
  - sessions: random token in an HttpOnly cookie; only its SHA-256 hash is stored, so a copy of the
    database cannot be used to log in
  - brute force: failed log-ins are limited per phone number and per IP address; failed invite codes
    per user; sign-ups per IP address
  - groups: every group operation uses the group of the logged-in user (from the session), never a
    group id sent by the browser, so one family cannot read or change another family's group
SMS verification and password reset are not part of this stage.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time

import db

# ---- 조정 가능한 설정값 ----
SESSION_DAYS = 90                  # 로그인 유지: 마지막으로 쓴 날부터 (사용자 결정 2026-10-30)
PUSH_AFTER_EXPIRY_DAYS = 365   # 로그인이 끝난 뒤에도 낙상 푸시를 받는 기간 (낙상은 드물어 앱을 오래 안 열 수 있음, 푸시에 개인정보 없음)
SESSION_RENEW_SECONDS = 86400      # 쓰는 동안 만료일을 늦추는 것은 하루에 한 번
INVITE_HOURS = 24                  # 초대 코드 유효 시간
PASSWORD_MIN, PASSWORD_MAX = 8, 64
NAME_MIN, NAME_MAX = 2, 20
# 실패 횟수 제한: (최대 실패 횟수, 기간(초))
LOGIN_LIMIT_PER_PHONE = (5, 15 * 60)
LOGIN_LIMIT_PER_IP = (30, 15 * 60)
JOIN_LIMIT_PER_USER = (10, 15 * 60)
SIGNUP_LIMIT_PER_IP = (20, 60 * 60)
# scrypt 강도 (n=2^14, r=8 은 약 16MB 메모리를 씀)
SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_LEN = 2 ** 14, 8, 1, 32
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 헷갈리는 0/O, 1/I 제외 (젠스파크 화면과 같음)
INVITE_LENGTH = 6
# 그룹 이름은 그룹을 만들 때 '만든 사람 이름 + 이 말' 로 자동으로 정해짐 (그룹 이름을 바꾸는 기능은 없음)
GROUP_NAME_SUFFIX = "님의 가족"



class AccountError(Exception):
    """A request the user can fix (or must wait for). message is shown to the user as is."""

    def __init__(self, status, message, field=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.field = field
        self.retry_after = retry_after


# ---- 입력값 ----
def normalize_phone(value):
    digits = re.sub(r"\D", "", str(value or ""))
    return digits if re.fullmatch(r"01\d{8,9}", digits) else None


def format_phone(digits):
    if len(digits) == 11:
        return f"{digits[:3]}-{digits[3:7]}-{digits[7:]}"
    return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"


def password_problem(password):
    """'' if the password follows the rule, else the message (same rule as the sign-up screen)."""
    if not isinstance(password, str) or not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        return f"비밀번호는 {PASSWORD_MIN}~{PASSWORD_MAX}자로 입력해 주세요."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "비밀번호에 영문과 숫자를 모두 넣어 주세요."
    return ""


# ---- 비밀번호 해시 ----
def _b64(raw):
    return base64.b64encode(raw).decode("ascii")


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=SCRYPT_LEN)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password, stored):
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt),
                                n=int(n), r=int(r), p=int(p), dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# 없는 번호로 로그인할 때도 비슷한 시간이 걸리게 해서 가입 여부를 응답 시간으로 알 수 없게 함
_DUMMY_HASH = hash_password("dummy-password-1")


# ---- 실패 횟수 제한 ----
def _retry_after(conn, key, limit, now):
    """Seconds to wait if key already failed `limit` times in the window, else 0."""
    count, window = limit
    rows = conn.execute("SELECT at FROM auth_failures WHERE key = ? AND at > ? ORDER BY at",
                        (key, now - window)).fetchall()
    if len(rows) < count:
        return 0
    return max(1, int(rows[-count][0] + window - now) + 1)


def _record_failure(conn, key, now):
    conn.execute("INSERT INTO auth_failures (key, at) VALUES (?, ?)", (key, now))


def _clear_failures(conn, key):
    conn.execute("DELETE FROM auth_failures WHERE key = ?", (key,))


def _check_limit(conn, key, limit, now, message):
    wait = _retry_after(conn, key, limit, now)
    if wait:
        minutes = max(1, (wait + 59) // 60)
        raise AccountError(429, message.format(minutes=minutes), retry_after=wait)


def _new_id(prefix):
    return f"{prefix}_{secrets.token_hex(8)}"


def _transaction(conn):
    return db.transaction(conn)


# ---- 가입 · 로그인 · 로그아웃 ----
def signup(conn, name, phone, password, ip, now=None):
    """Create an account. Returns the new user id. Raises AccountError for invalid input."""
    now = time.time() if now is None else now
    name = (name or "").strip()
    if not NAME_MIN <= len(name) <= NAME_MAX:
        raise AccountError(400, "이름을 2~20자로 입력해 주세요.", "name")
    digits = normalize_phone(phone)
    if not digits:
        raise AccountError(400, "휴대전화 번호를 정확히 입력해 주세요.", "phone")
    problem = password_problem(password)
    if problem:
        raise AccountError(400, problem, "password")
    with _transaction(conn):
        _check_limit(conn, f"signup-ip:{ip}", SIGNUP_LIMIT_PER_IP, now,
                     "가입 시도가 너무 많아요. {minutes}분 뒤 다시 시도해 주세요.")
        if conn.execute("SELECT 1 FROM users WHERE phone = ?", (digits,)).fetchone():
            raise AccountError(409, "이미 가입된 휴대전화 번호예요. 로그인해 주세요.", "phone")
        user_id = _new_id("u")
        conn.execute("INSERT INTO users (id, name, phone, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                     (user_id, name, digits, hash_password(password), now))
        # 가입도 횟수에 넣어 한 곳에서 계정을 대량으로 만들지 못하게 함
        _record_failure(conn, f"signup-ip:{ip}", now)
    return user_id


def record_agreement(conn, user_id, now=None):
    """When the person agreed to the terms on the sign-up screen."""
    with _transaction(conn):
        conn.execute("UPDATE users SET agreed_at = ? WHERE id = ?", (time.time() if now is None else now, user_id))


def change_password(conn, user_id, current, new, keep_cookie, now=None):
    """Change the password after checking the current one. Other logins end; the one in use stays."""
    now = time.time() if now is None else now
    me = _user(conn, user_id)
    key = f"login-phone:{me['phone']}"
    _check_limit(conn, key, LOGIN_LIMIT_PER_PHONE, now, "비밀번호 확인 시도가 너무 많아요. {minutes}분 뒤 다시 시도해 주세요.")
    if not verify_password(current or "", me["password_hash"]):
        with _transaction(conn):
            _record_failure(conn, key, now)
        raise AccountError(401, "지금 비밀번호가 맞지 않아요.", "password")
    problem = password_problem(new)
    if problem:
        raise AccountError(400, problem, "new_password")
    keep = _token_hash(keep_cookie) if keep_cookie else ""
    with _transaction(conn):
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new), user_id))
        conn.execute("DELETE FROM auth_failures WHERE key = ?", (key,))
        conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user_id, keep))


def authenticate(conn, phone, password, ip, now=None):
    """Check phone + password. Returns the user id. Raises AccountError (401 wrong, 429 too many tries)."""
    now = time.time() if now is None else now
    digits = normalize_phone(phone) or ""
    phone_key, ip_key = f"login-phone:{digits}", f"login-ip:{ip}"
    wait_message = "로그인 시도가 너무 많아요. {minutes}분 뒤 다시 시도해 주세요."
    _check_limit(conn, phone_key, LOGIN_LIMIT_PER_PHONE, now, wait_message)
    _check_limit(conn, ip_key, LOGIN_LIMIT_PER_IP, now, wait_message)
    row = conn.execute("SELECT id, password_hash FROM users WHERE phone = ?", (digits,)).fetchone() if digits else None
    ok = verify_password(password or "", row["password_hash"] if row else _DUMMY_HASH) and row is not None
    with _transaction(conn):
        if not ok:
            _record_failure(conn, phone_key, now)
            _record_failure(conn, ip_key, now)
        else:
            _clear_failures(conn, phone_key)
    if not ok:
        raise AccountError(401, "휴대전화 번호 또는 비밀번호가 맞지 않아요.", "password")
    return row["id"]


def _token_hash(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def create_session(conn, user_id, now=None):
    """Start a log-in session. Returns the cookie value (only its hash is stored)."""
    now = time.time() if now is None else now
    token = secrets.token_urlsafe(32)
    with _transaction(conn):
        # 끝난 세션은 푸시 유지 기간이 지나야 지움: 세션을 지우면 그 휴대폰의 알림 토큰도 함께 지워짐
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now - PUSH_AFTER_EXPIRY_DAYS * 86400,))
        conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                     (_token_hash(token), user_id, now, now + SESSION_DAYS * 86400))
    return token


def touch_session(conn, token, now=None):
    """(user id, renewed) of a valid session cookie, else (None, False). A session in use is kept SESSION_DAYS
    from its last use: at most once a day its end moves to now + SESSION_DAYS (renewed = True, the caller sends the
    cookie again). A phone that detects falls with this login is therefore not logged out while it is used."""
    if not token or len(token) > 200:
        return None, False
    now = time.time() if now is None else now
    th = _token_hash(token)
    row = conn.execute("SELECT user_id, expires_at FROM sessions WHERE token_hash = ? AND expires_at > ?",
                       (th, now)).fetchone()
    if not row:
        return None, False
    new_end = now + SESSION_DAYS * 86400
    if new_end - row["expires_at"] < SESSION_RENEW_SECONDS:
        return row["user_id"], False
    conn.execute("UPDATE sessions SET expires_at = ? WHERE token_hash = ? AND expires_at < ?", (new_end, th, new_end))
    return row["user_id"], True


def session_user(conn, token, now=None):
    """User id of a valid session cookie, else None (keeps a session in use alive, see touch_session)."""
    return touch_session(conn, token, now)[0]


def end_session(conn, token):
    if token and len(token) <= 200:
        with _transaction(conn):
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


# ---- 그룹 · 초대 ----
def _user(conn, user_id):
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise AccountError(401, "다시 로그인해 주세요.")
    return row


def _new_invite_code(conn):
    while True:
        code = "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_LENGTH))
        if not conn.execute("SELECT 1 FROM invites WHERE code = ?", (code,)).fetchone():
            return code


def _issue_invite(conn, group_id, user_id, now):
    # 그룹마다 코드 1개: 새로 만들면 예전 코드는 바로 쓸 수 없게 됨
    conn.execute("DELETE FROM invites WHERE group_id = ?", (group_id,))
    conn.execute("INSERT INTO invites (group_id, code, created_by, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                 (group_id, _new_invite_code(conn), user_id, now, now + INVITE_HOURS * 3600))


def create_group(conn, user_id, now=None):
    now = time.time() if now is None else now
    with _transaction(conn):
        me = _user(conn, user_id)
        if me["group_id"]:
            raise AccountError(409, "이미 가족 그룹에 속해 있어요.")
        group_id = _new_id("g")
        conn.execute("INSERT INTO groups (id, name, created_by, created_at) VALUES (?, ?, ?, ?)",
                     (group_id, f"{me['name']}{GROUP_NAME_SUFFIX}", user_id, now))
        conn.execute("UPDATE users SET group_id = ? WHERE id = ?", (group_id, user_id))
        _issue_invite(conn, group_id, user_id, now)
    return group_id


def regenerate_invite(conn, user_id, now=None):
    now = time.time() if now is None else now
    with _transaction(conn):
        me = _user(conn, user_id)
        if not me["group_id"]:
            raise AccountError(409, "먼저 가족 그룹을 만들거나 참여해 주세요.")
        _issue_invite(conn, me["group_id"], user_id, now)


def join_group(conn, user_id, code, now=None):
    """Join the group of a valid invite code. Raises AccountError (400 bad/expired code, 429 too many tries)."""
    now = time.time() if now is None else now
    code = re.sub(r"\s+", "", str(code or "")).upper()
    key = f"join-user:{user_id}"
    _check_limit(conn, key, JOIN_LIMIT_PER_USER, now, "코드 입력 시도가 너무 많아요. {minutes}분 뒤 다시 시도해 주세요.")
    with _transaction(conn):
        me = _user(conn, user_id)
        if me["group_id"]:
            raise AccountError(409, "이미 가족 그룹에 속해 있어요. 다른 그룹에 참여하려면 먼저 그룹에서 나가 주세요.")
        invite = conn.execute("SELECT * FROM invites WHERE code = ?", (code,)).fetchone() if code else None
        if not invite or invite["expires_at"] <= now:
            _record_failure(conn, key, now)
            message = "만료된 초대 코드예요. 새 코드를 요청해 주세요." if invite else "초대 코드를 확인해 주세요."
            error = AccountError(400, message, "code")
        else:
            others = [r["id"] for r in conn.execute("SELECT id FROM users WHERE group_id = ?", (invite["group_id"],))]
            conn.execute("UPDATE users SET group_id = ?, onboarded = 0 WHERE id = ?", (invite["group_id"], user_id))
            _clear_failures(conn, key)
            # 기존 가족에게 '○○님이 그룹에 들어왔어요' (참여는 바로, 사용자 결정 2026-10-30)
            import alerts
            alerts.record_group(conn, invite["group_id"], alerts.wanting(conn, others, "member"), "member_joined",
                                user_id, int(now * 1000))
            error = None
    if error:
        raise error
    return invite["group_id"]


def _delete_group_if_empty(conn, group_id):
    # 아무도 남지 않은 그룹은 초대 코드·집과 함께 지움 (invites, homes 는 ON DELETE CASCADE)
    if group_id and not conn.execute("SELECT 1 FROM users WHERE group_id = ?", (group_id,)).fetchone():
        conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))


def leave_group(conn, user_id):
    """Leave the group. Like the Genspark design, the group-shared profile goes with it: detection-target
    flag, health information and home links. If nobody is left, the group and its homes are deleted."""
    with _transaction(conn):
        me = _user(conn, user_id)
        if me["group_id"]:
            _leave(conn, user_id, me["group_id"])


def remove_member(conn, user_id, member_id, now=None):
    """Remove another member from my group (any member may; user decision 2026-10-30). The removed person leaves
    like with leave_group, the invite code is replaced (the old one may be known to them), and the others are told."""
    now = time.time() if now is None else now
    with _transaction(conn):
        me = _user(conn, user_id)
        group_id = me["group_id"]
        if not group_id:
            raise AccountError(409, "먼저 가족 그룹을 만들거나 참여해 주세요.")
        if member_id == user_id:
            raise AccountError(400, "본인은 '그룹 나가기'로 나갈 수 있어요.")
        member = conn.execute("SELECT id FROM users WHERE id = ? AND group_id = ?", (member_id, group_id)).fetchone()
        if not member:
            raise AccountError(404, "구성원을 찾을 수 없어요.")
        _leave(conn, member_id, group_id)
        _issue_invite(conn, group_id, user_id, now)
        others = [r["id"] for r in conn.execute("SELECT id FROM users WHERE group_id = ? AND id != ?", (group_id, user_id))]
        import alerts
        alerts.record_group(conn, group_id, alerts.wanting(conn, others, "member"), "member_removed", user_id,
                            int(now * 1000))


def _drop_own_devices(conn, user_id):
    """The person's 'this phone' device goes with them, wherever they left from: its token stops working even if the
    app is closed or on another phone. A spare phone they set up stays with the home. Unused pairing codes go too."""
    conn.execute("DELETE FROM devices WHERE self_user_id = ?", (user_id,))
    conn.execute("DELETE FROM device_pairings WHERE created_by = ? AND used_at IS NULL", (user_id,))


def _leave(conn, user_id, group_id):
    """Inside a transaction: take the person out of the group (shared profile and home links go with it)."""
    _drop_own_devices(conn, user_id)
    # 위치 공유와 저장된 최신 위치도 그룹과 함께 끝남 (location.py)
    conn.execute("DELETE FROM location_shares WHERE user_id = ?", (user_id,))
    homes = [r["home_id"] for r in conn.execute("SELECT home_id FROM home_members WHERE user_id = ?", (user_id,))]
    conn.execute("DELETE FROM home_members WHERE user_id = ?", (user_id,))
    _pass_admin_on(conn, homes)
    # 이 그룹에서 받은 알림(대기 중인 문자 포함)과 사고 화면 닫음 기록도 지움 (사고 기록 자체는 그룹에 남음)
    conn.execute("DELETE FROM notifications WHERE user_id = ? AND group_id = ?", (user_id, group_id))
    conn.execute("""DELETE FROM incident_dismissals WHERE user_id = ?
                    AND incident_id IN (SELECT id FROM incidents WHERE group_id = ?)""", (user_id, group_id))
    conn.execute("""UPDATE users SET group_id = NULL, onboarded = 0, is_target = 0,
                    birth = NULL, conditions = NULL, medications = NULL WHERE id = ?""", (user_id,))
    # 약 목록·동의·사고 기록의 약 한 줄도 건강 정보와 함께 지움 (medications.py)
    import medications
    medications.forget_in_transaction(conn, user_id)
    import care   # 진료 기록 (care.py)
    care.forget_in_transaction(conn, user_id)
    import followups   # 그 사람의 진행 중인 낙상 뒤 확인을 끝냄 (5단계)
    followups.forget_in_transaction(conn, user_id)
    import manual_falls   # 직접 추가한 낙상 (7단계)
    manual_falls.forget_in_transaction(conn, user_id)
    import prevention   # 예방 탭 점검·운동 기록 (8단계)
    prevention.forget_in_transaction(conn, user_id)
    import daily_check   # 하루 첫 모습 확인: 본인 동의가 끝나면 그 집의 확인도 멈춤 (9단계)
    daily_check.forget(conn, user_id)
    _delete_group_if_empty(conn, group_id)


def _pass_admin_on(conn, home_ids):
    import people   # people 이 이 모듈을 쓰므로 함수 안에서 불러옴
    for home_id in home_ids:
        people.ensure_admin(conn, home_id)


WITHDRAWN_NAME = "탈퇴한 가족"
GROUP_WITHOUT_MAKER = "우리 가족"   # 만든 사람이 탈퇴한 그룹 이름 (실명을 남기지 않음)


def _forget_name_in_sent_texts(conn, group_id, name):
    """The SMS and Telegram sentences kept for the other members say '<name>님 댁'; replace the withdrawn person's
    name in them (audit 2026-10-29, F-3). Logs and notifications keep only user ids, never names."""
    if not group_id or not name:
        return
    conn.execute("""UPDATE notification_deliveries SET body = REPLACE(body, ?, ?)
                    WHERE notification_id IN (SELECT id FROM notifications WHERE group_id = ?)""",
                 (name, WITHDRAWN_NAME, group_id))
    conn.execute("""UPDATE telegram_deliveries SET body = REPLACE(body, ?, ?)
                    WHERE incident_id IN (SELECT id FROM incidents WHERE group_id = ?)""",
                 (name, WITHDRAWN_NAME, group_id))


def withdraw(conn, user_id, password, ip, now=None):
    """Delete the account after checking the password again. All or nothing (one transaction).

    Deleted: the user row (profile, health info, password hash), its sessions and home links (ON DELETE
    CASCADE), and failure/count records that contain the phone number or user id. If the user was the last member,
    the group, its invite and its homes are deleted too; otherwise the group, homes and other members stay.
    The new database has no incident/report records yet (stage D); events.json is not linked to accounts.
    """
    now = time.time() if now is None else now
    me = _user(conn, user_id)
    phone_key = f"login-phone:{me['phone']}"
    wait_message = "비밀번호 확인 시도가 너무 많아요. {minutes}분 뒤 다시 시도해 주세요."
    _check_limit(conn, phone_key, LOGIN_LIMIT_PER_PHONE, now, wait_message)
    if not verify_password(password or "", me["password_hash"]):
        with _transaction(conn):
            _record_failure(conn, phone_key, now)
        raise AccountError(401, "비밀번호가 맞지 않아요.", "password")
    with _transaction(conn):
        me = _user(conn, user_id)
        group_id = me["group_id"]
        conn.execute("DELETE FROM auth_failures WHERE key IN (?, ?, ?)",
                     (phone_key, f"join-user:{user_id}", f"address-user:{user_id}"))
        _forget_name_in_sent_texts(conn, group_id, me["name"])
        _drop_own_devices(conn, user_id)
        conn.execute("UPDATE groups SET name = ? WHERE id = ? AND created_by = ?", (GROUP_WITHOUT_MAKER, group_id, user_id))
        homes = [r["home_id"] for r in conn.execute("SELECT home_id FROM home_members WHERE user_id = ?", (user_id,))]
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        _pass_admin_on(conn, homes)
        _delete_group_if_empty(conn, group_id)


def set_onboarded(conn, user_id, onboarded):
    with _transaction(conn):
        _user(conn, user_id)
        conn.execute("UPDATE users SET onboarded = ? WHERE id = ?", (1 if onboarded else 0, user_id))


# ---- 화면에 보낼 상태 (젠스파크 store.js 형식) ----
DEFAULT_PREFS = {"device": True, "member": True, "home": True}


def _json_list(text):
    # NULL = 아직 입력 안 함(None), '[]' = 없음
    if text is None:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, list) else None


def _prefs(text):
    prefs = dict(DEFAULT_PREFS)
    try:
        saved = json.loads(text) if text else {}
    except ValueError:
        saved = {}
    if isinstance(saved, dict):
        prefs.update({k: bool(v) for k, v in saved.items() if k in DEFAULT_PREFS})
    return prefs


def _person(conn, row, viewer_id, home_ids=()):
    # phoneCamera(내 폰 카메라 감지)는 카메라 단계에서 저장. 지금은 항상 꺼짐
    # 약은 본인에게만 보냄 (medications.py). 다른 사람에게는 목록 없이 medicationsHidden 만
    import medications
    own = row["id"] == viewer_id
    out = {
        "id": row["id"], "name": row["name"], "phone": format_phone(row["phone"]), "email": "",
        "groupId": row["group_id"], "onboarded": bool(row["onboarded"]),
        "isTarget": bool(row["is_target"]), "birth": row["birth"],
        "conditions": _json_list(row["conditions"]),
        "medications": medications.for_owner(conn, row) if own else None, "medicationsHidden": not own,
        "homeIds": list(home_ids), "phoneCamera": False, "prefs": _prefs(row["prefs"]),
    }
    if own:
        out["medConsent"] = medications.owner_consents(conn, row["id"])
    return out


def _home(row, codes=None, access=None, admins=None):
    # centralPw/doorPw: 현관 비밀번호 '등록 여부'만 (값은 화면에 보내지 않음, door_codes.py)
    # centralAccess/doorAccess: 출입 방식 (code/key/absent, code/key/unlocked, None = 미설정)
    # adminIds: 이 집의 관리자 (현관·기기 수정은 관리자만)
    codes, access = codes or {}, access or {}
    return {"id": row["id"], "groupId": row["group_id"], "address": row["address"],
            "centralPw": bool(codes.get("central")), "doorPw": bool(codes.get("door")),
            "centralAccess": access.get("central"), "doorAccess": access.get("door"), "adminIds": list(admins or [])}


def _dev_devices():
    import devices   # devices 가 이 모듈을 쓰므로 함수 안에서 불러옴
    return devices.dev_devices()


def _location_sharing():
    import location
    return location.enabled()


def empty_state(now=None):
    now_ms = int((time.time() if now is None else now) * 1000)
    return {
        "version": 2, "live": True, "anchoredAt": now_ms,
        "clock": {"realBase": now_ms, "virtBase": now_ms, "speed": 1},
        "groups": [], "people": [], "homes": [], "devices": [],
        "incidents": [], "history": [], "notifs": [], "manualFalls": [],
        "prevention": {"entries": [], "exercise": [], "cheers": []},
        "serverNow": now_ms,   # 화면이 서버 시각 기준으로 남은 시간을 계산하도록 (store.js)
        # 개발·시험 서버에서만 켜지는 화면 항목 (devices.py: FD_DEV_DEVICES=1 → PC 감지 프로그램·홈캠/CCTV 시연 흐름)
        "features": {"devDevices": _dev_devices(), "locationSharing": _location_sharing()},
    }


def _group_name(group, members):
    """Group name to show. The stored name is the creator's name at creation + GROUP_NAME_SUFFIX and there is no
    rename feature, so while the creator is still in the group, show it with the creator's current name
    (after '내 정보' name changes, home/family tabs match the profile). The stored value is not changed."""
    creator = next((m for m in members if m["id"] == group["created_by"]), None)
    if creator and (group["name"] or "").endswith(GROUP_NAME_SUFFIX):
        return f"{creator['name']}{GROUP_NAME_SUFFIX}"
    return group["name"]


def state_for(conn, user_id, now=None):
    """Only the logged-in user's own record and, if any, their own group, its members and its homes."""
    state = empty_state(now)
    me = _user(conn, user_id)
    if not me["group_id"]:
        state["people"] = [_person(conn, me, user_id)]
        return state
    group = conn.execute("SELECT * FROM groups WHERE id = ?", (me["group_id"],)).fetchone()
    invite = conn.execute("SELECT * FROM invites WHERE group_id = ?", (me["group_id"],)).fetchone()
    members = conn.execute("SELECT * FROM users WHERE group_id = ? ORDER BY created_at", (me["group_id"],)).fetchall()
    state["groups"] = [{
        "id": group["id"], "name": _group_name(group, members),
        "invite": None if not invite else {
            "code": invite["code"], "createdAt": int(invite["created_at"] * 1000),
            "expiresAt": int(invite["expires_at"] * 1000), "createdBy": invite["created_by"],
        },
    }]
    homes = conn.execute("SELECT * FROM homes WHERE group_id = ? ORDER BY created_at", (me["group_id"],)).fetchall()
    links, admins = {}, {}
    for row in conn.execute("""SELECT hm.user_id, hm.home_id, hm.role FROM home_members hm JOIN homes h ON h.id = hm.home_id
                               WHERE h.group_id = ? ORDER BY hm.linked_at""", (me["group_id"],)):
        links.setdefault(row["user_id"], []).append(row["home_id"])
        if row["role"] == "admin":
            admins.setdefault(row["home_id"], []).append(row["user_id"])
    state["people"] = [_person(conn, m, user_id, links.get(m["id"], ())) for m in members]
    codes = {}
    if homes:
        marks = ",".join("?" * len(homes))
        for row in conn.execute(f"SELECT home_id, kind FROM home_door_codes WHERE home_id IN ({marks})",
                                [h["id"] for h in homes]):
            codes.setdefault(row["home_id"], {})[row["kind"]] = True
    access = {}
    if homes:
        for row in conn.execute(f"SELECT home_id, kind, method FROM home_entrances WHERE home_id IN ({marks})",
                                [h["id"] for h in homes]):
            access.setdefault(row["home_id"], {})[row["kind"]] = row["method"]
    state["homes"] = [_home(h, codes.get(h["id"]), access.get(h["id"]), admins.get(h["id"])) for h in homes]
    import daily_check   # 하루 첫 모습 확인: 설정과 오늘 상태 (그룹 모두 봄, 9단계)
    daily = daily_check.state_part(conn, [h["id"] for h in homes])
    for h in state["homes"]:
        h["daily"] = daily[h["id"]]
    # 낙상 사고와 내 알림 (incidents.py, alerts.py). incidents 가 이 모듈을 쓰므로 함수 안에서 불러옴
    import incidents
    state["incidents"], state["notifs"] = incidents.state_part(conn, user_id, me["group_id"])
    # 앱에서 연결한 감지 기기와 실제 상태 (devices.py, 상태는 마지막 신호 시각으로 계산)
    import devices
    state["devices"] = devices.state_part(conn, me["group_id"])
    import manual_falls   # 직접 추가한 낙상·넘어질 뻔함 (그룹 모두 봄, 7단계)
    state["manualFalls"] = manual_falls.for_group(conn, me["group_id"])
    import prevention   # 예방 탭: 점검·측정은 본인 것만, 운동 기록·응원은 그룹 (8단계)
    state["prevention"] = prevention.state_part(conn, user_id, me["group_id"])
    return state
