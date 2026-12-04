"""SQLite storage for the family web app (/app/next).

Stage A only prepares the database: connection settings and schema versioning.
Existing data is NOT stored here yet and is not touched by this module:
events.json, residents.json, access_token.txt, telegram_state.json, .env.
Later stages add their tables as new migrations (B: users/sessions/groups, C: people/homes, ...).
events.json and residents.json are still not moved here (stage C leaves residents.json as it is).

The database file defaults to server/fall.db; set FALL_DB_PATH to use another file
(test copies of the server use their own file, so test data never mixes with real data).
"""
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

# 스키마 변경 목록: (버전, 설명, [SQL 문장, ...]).
# 한 번 배포한 항목은 고치지 말고, 바꿀 일이 있으면 새 버전을 뒤에 추가합니다.
MIGRATIONS = [
    (1, "기본 정보 테이블", [
        """CREATE TABLE app_meta (
               key   TEXT PRIMARY KEY,
               value TEXT NOT NULL
           )""",
        "INSERT INTO app_meta (key, value) VALUES ('created_at', strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime'))",
    ]),
    (2, "계정·로그인·그룹·초대 (accounts.py)", [
        """CREATE TABLE groups (
               id          TEXT PRIMARY KEY,
               name        TEXT NOT NULL,
               created_by  TEXT,
               created_at  REAL NOT NULL
           )""",
        """CREATE TABLE users (
               id            TEXT PRIMARY KEY,
               name          TEXT NOT NULL,
               phone         TEXT NOT NULL UNIQUE,      -- 숫자만 (01012345678)
               password_hash TEXT NOT NULL,             -- scrypt$n$r$p$salt$hash (원문 없음)
               group_id      TEXT REFERENCES groups(id) ON DELETE SET NULL,
               onboarded     INTEGER NOT NULL DEFAULT 0,
               created_at    REAL NOT NULL
           )""",
        "CREATE INDEX users_group ON users(group_id)",
        """CREATE TABLE invites (
               group_id    TEXT PRIMARY KEY REFERENCES groups(id) ON DELETE CASCADE,  -- 그룹마다 유효한 코드 1개
               code        TEXT NOT NULL UNIQUE,
               created_by  TEXT,
               created_at  REAL NOT NULL,
               expires_at  REAL NOT NULL
           )""",
        """CREATE TABLE sessions (
               token_hash  TEXT PRIMARY KEY,            -- 쿠키 값의 SHA-256 (쿠키 값 자체는 저장 안 함)
               user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               created_at  REAL NOT NULL,
               expires_at  REAL NOT NULL
           )""",
        "CREATE INDEX sessions_user ON sessions(user_id)",
        """CREATE TABLE auth_failures (
               id   INTEGER PRIMARY KEY,
               key  TEXT NOT NULL,                      -- 예: login-phone:01012345678, login-ip:1.2.3.4
               at   REAL NOT NULL
           )""",
        "CREATE INDEX auth_failures_key ON auth_failures(key, at)",
    ]),
    (3, "가족 구성원 정보·집 (people.py)", [
        # 감지 대상자와 건강 정보 (그룹 가족에게만 보임). 목록은 JSON 문자열, NULL = 아직 입력 안 함, '[]' = 없음
        "ALTER TABLE users ADD COLUMN is_target INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE users ADD COLUMN birth TEXT",
        "ALTER TABLE users ADD COLUMN conditions TEXT",
        "ALTER TABLE users ADD COLUMN medications TEXT",
        # 알림 받기 설정 {"device": true, "member": true, "home": true} (실제 알림은 G단계)
        "ALTER TABLE users ADD COLUMN prefs TEXT",
        # 현관 비밀번호는 H단계 (암호화 설계 후). 여기에는 저장하지 않음
        """CREATE TABLE homes (
               id          TEXT PRIMARY KEY,
               group_id    TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               address     TEXT NOT NULL DEFAULT '',
               created_by  TEXT,
               created_at  REAL NOT NULL,
               updated_at  REAL NOT NULL
           )""",
        "CREATE INDEX homes_group ON homes(group_id)",
        """CREATE TABLE home_members (
               home_id     TEXT NOT NULL REFERENCES homes(id) ON DELETE CASCADE,
               user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               linked_at   REAL NOT NULL,
               PRIMARY KEY (home_id, user_id)
           )""",
        "CREATE INDEX home_members_user ON home_members(user_id)",
    ]),
    (4, "현관 비밀번호 암호화 저장·작업 기록 (door_codes.py)", [
        # 값은 AES-256-GCM 암호문만 저장 (키는 server/.env 의 DOOR_CODE_KEY, DB 와 분리). 평문 칸 없음
        """CREATE TABLE home_door_codes (
               home_id     TEXT NOT NULL REFERENCES homes(id) ON DELETE CASCADE,
               kind        TEXT NOT NULL CHECK (kind IN ('central', 'door')),   -- 중앙(공동) 현관 / 집 현관
               ciphertext  BLOB NOT NULL,
               nonce       BLOB NOT NULL,
               key_id      TEXT NOT NULL,          -- 어떤 키로 암호화했는지 (키의 해시 앞부분, 키 자체 아님)
               updated_by  TEXT,
               updated_at  REAL NOT NULL,
               PRIMARY KEY (home_id, kind)
           )""",
        # 집 정보 작업 기록: 누가 언제 무엇을 했는지만 (비밀번호 값은 남기지 않음)
        """CREATE TABLE home_events (
               id        INTEGER PRIMARY KEY,
               home_id   TEXT NOT NULL REFERENCES homes(id) ON DELETE CASCADE,
               actor_id  TEXT,
               action    TEXT NOT NULL,             -- door_code_set / door_code_changed / door_code_deleted
               kind      TEXT,
               at        REAL NOT NULL
           )""",
        "CREATE INDEX home_events_home ON home_events(home_id, at)",
    ]),
    (5, "현관 출입 방식 (door_codes.py)", [
        # 집·현관마다 출입 방식 하나. 줄이 없으면 '미설정'.
        # '없음'은 현관마다 다른 값으로 저장해 섞이지 않게 함: 중앙현관 없음 = absent, 집 현관 잠금장치 없음 = unlocked
        """CREATE TABLE home_entrances (
               home_id     TEXT NOT NULL REFERENCES homes(id) ON DELETE CASCADE,
               kind        TEXT NOT NULL CHECK (kind IN ('central', 'door')),
               method      TEXT NOT NULL,
               updated_by  TEXT,
               updated_at  REAL NOT NULL,
               PRIMARY KEY (home_id, kind),
               CHECK ((kind = 'central' AND method IN ('code', 'key', 'absent'))
                   OR (kind = 'door' AND method IN ('code', 'key', 'unlocked')))
           )""",
        # 기존 데이터 보존: 이미 등록된 비밀번호는 '비밀번호' 방식으로 (비밀번호는 그대로 둠)
        """INSERT INTO home_entrances (home_id, kind, method, updated_by, updated_at)
           SELECT home_id, kind, 'code', updated_by, updated_at FROM home_door_codes""",
        # 안전장치: 출입 방식이 비밀번호가 아닌 현관에는 비밀번호를 저장할 수 없음 (프로그램 실수가 있어도 DB 가 막음)
        """CREATE TRIGGER home_door_codes_need_code_insert BEFORE INSERT ON home_door_codes
           WHEN EXISTS (SELECT 1 FROM home_entrances WHERE home_id = NEW.home_id AND kind = NEW.kind AND method != 'code')
           BEGIN SELECT RAISE(ABORT, 'entrance method is not code'); END""",
        """CREATE TRIGGER home_door_codes_need_code_update BEFORE UPDATE ON home_door_codes
           WHEN EXISTS (SELECT 1 FROM home_entrances WHERE home_id = NEW.home_id AND kind = NEW.kind AND method != 'code')
           BEGIN SELECT RAISE(ABORT, 'entrance method is not code'); END""",
    ]),
    (6, "낙상 사고·진행 기록·알림·문자 발송 기록·옛 감지 기기 연결 (incidents.py, alerts.py, legacy_devices.py)", [
        # 시각은 웹앱 화면과 같은 밀리초 정수(ms). 사람 이름·건강 정보는 저장하지 않고 사용자 id 만 (문장은 화면에 보낼 때 만듦)
        # 상태: detected → no_response | help → checking → closed | reported (store.js 의 사고 모델과 같음)
        """CREATE TABLE incidents (
               id                 TEXT PRIMARY KEY,
               group_id           TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               home_id            TEXT NOT NULL REFERENCES homes(id) ON DELETE CASCADE,
               source             TEXT NOT NULL CHECK (source IN ('device', 'legacy', 'dev')),
               source_ref         TEXT,
               dedupe_key         TEXT UNIQUE,
               location           TEXT NOT NULL,
               detected_at        INTEGER NOT NULL,
               status             TEXT NOT NULL CHECK (status IN ('detected', 'no_response', 'help', 'checking', 'closed', 'reported')),
               response           TEXT CHECK (response IN ('within60', 'after60', 'none')),
               family_notified_at INTEGER,
               auto_report_at     INTEGER,
               checked_by         TEXT,
               checked_at         INTEGER,
               closed_at          INTEGER,
               closed_by          TEXT,
               result             TEXT CHECK (result IN ('self', 'family', 'reported', 'auto_reported')),
               reported_by        TEXT,
               reported_at        INTEGER,
               report_kind        TEXT CHECK (report_kind IS NULL OR report_kind = 'simulation'),
               recognized_id      TEXT,
               updated_at         INTEGER NOT NULL,
               CHECK ((status IN ('closed', 'reported')) = (closed_at IS NOT NULL)),
               CHECK ((status = 'reported') = (COALESCE(report_kind, '') = 'simulation'))
           )""",
        "CREATE INDEX incidents_group_time ON incidents (group_id, detected_at)",
        # 한 집에 진행 중인 사고는 하나만 (같은 집에서 다시 감지되면 기존 사고에 기록만 더함)
        "CREATE UNIQUE INDEX incidents_one_open_per_home ON incidents (home_id) WHERE status NOT IN ('closed', 'reported')",
        """CREATE TABLE incident_help (
               incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               at          INTEGER NOT NULL,
               user_id     TEXT
           )""",
        # 진행 기록: 동작 종류와 사람 id 만 (문장은 화면에 보낼 때 만듦 → 탈퇴한 사람 이름이 남지 않음)
        """CREATE TABLE incident_log (
               id          INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               at          INTEGER NOT NULL,
               action      TEXT NOT NULL,
               user_id     TEXT,
               n           INTEGER,
               late        INTEGER NOT NULL DEFAULT 0
           )""",
        """CREATE TABLE incident_targets (
               incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               PRIMARY KEY (incident_id, user_id)
           )""",
        """CREATE TABLE incident_dismissals (
               incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               at          INTEGER NOT NULL,
               PRIMARY KEY (incident_id, user_id)
           )""",
        # 알림 기록 (앱 알림센터). 실제 전달 여부는 아래 notification_deliveries 에 따로 기록
        """CREATE TABLE notifications (
               id          TEXT PRIMARY KEY,
               group_id    TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               incident_id TEXT REFERENCES incidents(id) ON DELETE CASCADE,
               kind        TEXT NOT NULL,
               actor_id    TEXT,
               n           INTEGER NOT NULL DEFAULT 0,
               created_at  INTEGER NOT NULL,
               read_at     INTEGER,
               UNIQUE (incident_id, user_id, kind, n)
           )""",
        "CREATE INDEX notifications_user ON notifications (user_id, created_at)",
        # 채널별 전달 시도 (지금은 문자 'sms' 만, 모의 발송). simulated = 실제로 보내지 않음
        """CREATE TABLE notification_deliveries (
               id              INTEGER PRIMARY KEY AUTOINCREMENT,
               notification_id TEXT NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
               channel         TEXT NOT NULL CHECK (channel IN ('sms')),
               status          TEXT NOT NULL CHECK (status IN ('pending', 'retry', 'simulated', 'sent', 'failed')),
               provider        TEXT,
               body            TEXT NOT NULL,
               attempts        INTEGER NOT NULL DEFAULT 0,
               next_attempt_at INTEGER,
               last_error      TEXT,
               provider_ref    TEXT,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               UNIQUE (notification_id, channel)
           )""",
        "CREATE INDEX notification_deliveries_due ON notification_deliveries (status, next_attempt_at)",
        # 옛 감지 프로그램(/api/events 의 device_id)을 집에 연결: 관리자가 legacy_devices.py 로 등록한 것만
        """CREATE TABLE legacy_device_homes (
               device_id  TEXT PRIMARY KEY,
               home_id    TEXT NOT NULL REFERENCES homes(id) ON DELETE CASCADE,
               location   TEXT NOT NULL,
               created_at REAL NOT NULL
           )""",
    ]),
    (7, "옛 감지 기기 처리 방식·텔레그램을 새 사고의 알림 수단으로 (legacy_devices.py, alerts.py)", [
        # incident = 새 사고만 (옛 타이머·텔레그램 버튼 알림·옛 모의 신고는 시작하지 않음), both = 두 흐름 모두.
        # 이미 등록된 줄은 지금 동작(두 흐름)을 그대로 두도록 both, 새 등록의 기본값은 legacy_devices.py 가 incident 로 정함
        """ALTER TABLE legacy_device_homes ADD COLUMN mode TEXT NOT NULL DEFAULT 'both'
           CHECK (mode IN ('incident', 'both'))""",
        # 어느 그룹의 사고 알림을 어느 텔레그램 대화방에 보낼지 (관리자가 legacy_devices.py 로 등록)
        """CREATE TABLE telegram_routes (
               group_id   TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               chat_id    TEXT NOT NULL,
               created_at REAL NOT NULL,
               PRIMARY KEY (group_id, chat_id)
           )""",
        # 사고 알림의 텔레그램 전달 (사고·대화방·종류·회차마다 한 번). simulated = 가짜 발송기 (실제로 보내지 않음)
        """CREATE TABLE telegram_deliveries (
               id              INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id     TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               chat_id         TEXT NOT NULL,
               kind            TEXT NOT NULL,
               n               INTEGER NOT NULL DEFAULT 0,
               status          TEXT NOT NULL CHECK (status IN ('pending', 'retry', 'simulated', 'sent', 'failed')),
               body            TEXT NOT NULL,
               attempts        INTEGER NOT NULL DEFAULT 0,
               next_attempt_at INTEGER,
               last_error      TEXT,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               UNIQUE (incident_id, chat_id, kind, n)
           )""",
        "CREATE INDEX telegram_deliveries_due ON telegram_deliveries (status, next_attempt_at)",
    ]),
    (8, "감지 기기가 보낸 실루엣 사진을 사고에 연결 (incidents.py, main.py)", [
        # 사진 파일은 지금처럼 images/{photo_id}.jpg (photo_id = /api/events 의 event_id), 여기에는 연결만 저장.
        # 한 사고에 여러 장 (진행 중 같은 집에서 다시 감지된 사진). 원본은 서버에 오지 않음 (가공은 감지 기기에서만)
        """CREATE TABLE incident_photos (
               photo_id    TEXT PRIMARY KEY,
               incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               at          INTEGER NOT NULL
           )""",
        "CREATE INDEX incident_photos_incident ON incident_photos (incident_id, at)",
    ]),
    (9, "감지 기기 등록·인증: 앱에서 만든 연결 코드로 기기마다 토큰 발급, 상태 신호 (devices.py)", [
        # 기기 토큰은 해시만 저장 (세션과 같은 방식). 시각은 ms. 상태(정상/연결 끊김/꺼짐)는 저장하지 않고 화면에 보낼 때 계산
        """CREATE TABLE devices (
               id                TEXT PRIMARY KEY,
               group_id          TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               home_id           TEXT NOT NULL REFERENCES homes(id) ON DELETE CASCADE,
               type              TEXT NOT NULL CHECK (type IN ('pc', 'phone')),
               location          TEXT NOT NULL,
               enabled           INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
               enabled_at        INTEGER NOT NULL,
               token_hash        TEXT NOT NULL UNIQUE,
               created_by        TEXT,
               created_at        INTEGER NOT NULL,
               last_seen_at      INTEGER,
               camera_ok         INTEGER CHECK (camera_ok IS NULL OR camera_ok IN (0, 1)),
               camera_changed_at INTEGER,
               last_test_at      INTEGER,
               app_version       TEXT
           )""",
        "CREATE INDEX devices_group ON devices (group_id)",
        # 연결 코드: 10분, 한 번만. 기기가 코드를 보내면 그 집에 기기를 만들고 토큰을 줌
        """CREATE TABLE device_pairings (
               code       TEXT PRIMARY KEY,
               home_id    TEXT NOT NULL REFERENCES homes(id) ON DELETE CASCADE,
               type       TEXT NOT NULL CHECK (type IN ('pc', 'phone')),
               location   TEXT NOT NULL,
               created_by TEXT,
               created_at INTEGER NOT NULL,
               expires_at INTEGER NOT NULL,
               used_at    INTEGER,
               device_id  TEXT
           )""",
    ]),
    (10, "가족 휴대폰 푸시 알림: 휴대폰별 알림 토큰, 사고별 푸시 전달 (push.py)", [
        # 알림 토큰은 로그인 세션에 묶음: 로그아웃·탈퇴(세션 삭제)하면 함께 지워지고, 세션이 만료되면 보내지 않음
        """CREATE TABLE push_tokens (
               token        TEXT PRIMARY KEY,                -- FCM 등록 토큰 (휴대폰 앱 하나에 하나)
               user_id      TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               session_hash TEXT NOT NULL REFERENCES sessions(token_hash) ON DELETE CASCADE,
               platform     TEXT NOT NULL CHECK (platform IN ('android')),
               created_at   INTEGER NOT NULL,
               updated_at   INTEGER NOT NULL
           )""",
        "CREATE INDEX push_tokens_user ON push_tokens (user_id)",
        # 사고 하나에 사람마다 한 번 (UNIQUE): 같은 사고에 다시 감지돼도 다시 보내지 않음
        """CREATE TABLE push_deliveries (
               id              INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id     TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               group_id        TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               status          TEXT NOT NULL CHECK (status IN ('pending', 'retry', 'sent', 'simulated', 'no_token',
                                                               'skipped', 'failed')),
               provider        TEXT,
               attempts        INTEGER NOT NULL DEFAULT 0,
               next_attempt_at INTEGER,
               sent_count      INTEGER NOT NULL DEFAULT 0,
               last_error      TEXT,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               UNIQUE (incident_id, user_id)
           )""",
        "CREATE INDEX push_deliveries_due ON push_deliveries (status, next_attempt_at)",
    ]),
    (11, "단계별 푸시 (처음 감지·무응답·도움 요청·확인 중 재감지·확인 중 알림), 다시 감지한 이벤트 기록 (push.py, incidents.py)", [
        # 사고·사람·종류·번호마다 한 번. 예전 줄은 처음 감지 푸시(detected)로 옮김
        "ALTER TABLE push_deliveries RENAME TO push_deliveries_v10",
        """CREATE TABLE push_deliveries (
               id              INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id     TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               group_id        TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind            TEXT NOT NULL DEFAULT 'detected'
                               CHECK (kind IN ('detected', 'family_alert', 'help', 'redetected', 'checking_reminder')),
               n               INTEGER NOT NULL DEFAULT 0,
               status          TEXT NOT NULL CHECK (status IN ('pending', 'retry', 'sent', 'simulated', 'no_token',
                                                               'skipped', 'failed')),
               provider        TEXT,
               attempts        INTEGER NOT NULL DEFAULT 0,
               next_attempt_at INTEGER,
               sent_count      INTEGER NOT NULL DEFAULT 0,
               last_error      TEXT,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               UNIQUE (incident_id, user_id, kind, n)
           )""",
        """INSERT INTO push_deliveries (id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                                       next_attempt_at, sent_count, last_error, created_at, updated_at)
           SELECT id, incident_id, group_id, user_id, 'detected', 0, status, provider, attempts,
                  next_attempt_at, sent_count, last_error, created_at, updated_at FROM push_deliveries_v10""",
        "DROP TABLE push_deliveries_v10",
        "CREATE INDEX push_deliveries_due ON push_deliveries (status, next_attempt_at)",
        # 진행 중인 사고에 다시 감지된 이벤트 (같은 이벤트를 기기가 다시 보내도 한 번만 기록·알림)
        """CREATE TABLE incident_redetections (
               dedupe_key  TEXT PRIMARY KEY,
               incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               at          INTEGER NOT NULL
           )""",
    ]),
    (12, "집 관리자와 구성원: 현관·기기 수정은 관리자만 (people.py, 사용자 결정 2026-10-30)", [
        "ALTER TABLE home_members ADD COLUMN role TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member'))",
        # 처음 관리자: 집을 등록한 사람 (아직 연결돼 있으면), 아니면 가장 먼저 연결된 사람
        """UPDATE home_members SET role = 'admin'
           WHERE EXISTS (SELECT 1 FROM homes h WHERE h.id = home_members.home_id AND h.created_by = home_members.user_id)""",
        """UPDATE home_members SET role = 'admin'
           WHERE NOT EXISTS (SELECT 1 FROM home_members a WHERE a.home_id = home_members.home_id AND a.role = 'admin')
             AND user_id = (SELECT m.user_id FROM home_members m WHERE m.home_id = home_members.home_id
                            ORDER BY m.linked_at, m.user_id LIMIT 1)""",
    ]),
    (13, "감지 기기 문제 알림과 사고 없는 알림: 푸시는 사고 없이도, 알림에 집·내용 (devices.py, alerts.py, 감사 2026-11-04)", [
        "ALTER TABLE devices ADD COLUMN alerted_at INTEGER",     # 지금 이어지는 문제를 가족에게 알린 시각
        "ALTER TABLE notifications ADD COLUMN home_id TEXT",     # 사고 없는 알림의 집 (사고 알림은 사고에서 찾음)
        "ALTER TABLE notifications ADD COLUMN detail TEXT",      # 사고 없는 알림의 장소·바뀐 것
        "ALTER TABLE push_deliveries RENAME TO push_deliveries_v12",
        """CREATE TABLE push_deliveries (
               id              INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id     TEXT REFERENCES incidents(id) ON DELETE CASCADE,
               group_id        TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind            TEXT NOT NULL DEFAULT 'detected'
                               CHECK (kind IN ('detected', 'family_alert', 'help', 'redetected', 'checking_reminder',
                                               'device_problem', 'device_back')),
               n               INTEGER NOT NULL DEFAULT 0,
               status          TEXT NOT NULL CHECK (status IN ('pending', 'retry', 'sent', 'simulated', 'no_token',
                                                               'skipped', 'failed')),
               provider        TEXT,
               attempts        INTEGER NOT NULL DEFAULT 0,
               next_attempt_at INTEGER,
               sent_count      INTEGER NOT NULL DEFAULT 0,
               last_error      TEXT,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               UNIQUE (incident_id, user_id, kind, n)
           )""",
        """INSERT INTO push_deliveries (id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                                       next_attempt_at, sent_count, last_error, created_at, updated_at)
           SELECT id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                  next_attempt_at, sent_count, last_error, created_at, updated_at FROM push_deliveries_v12""",
        "DROP TABLE push_deliveries_v12",
        "CREATE INDEX push_deliveries_due ON push_deliveries (status, next_attempt_at)",
    ]),
    (14, "'이 휴대폰으로 감지' 기기의 주인: 그룹에서 내보내면 그 기기만 바로 지움 (accounts.py, 감사 2026-11-04 N-7)", [
        "ALTER TABLE devices ADD COLUMN self_user_id TEXT",
    ]),
    (15, "감지 기기의 배터리·충전·발열 상태, 배터리 부족 알림 (devices.py, 감사 2026-11-04 F16)", [
        "ALTER TABLE devices ADD COLUMN battery_percent INTEGER",
        "ALTER TABLE devices ADD COLUMN charging INTEGER CHECK (charging IS NULL OR charging IN (0, 1))",
        "ALTER TABLE devices ADD COLUMN hot INTEGER CHECK (hot IS NULL OR hot IN (0, 1))",
        "ALTER TABLE devices ADD COLUMN low_battery_alerted_at INTEGER",
        "ALTER TABLE push_deliveries RENAME TO push_deliveries_v14",
        """CREATE TABLE push_deliveries (
               id              INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id     TEXT REFERENCES incidents(id) ON DELETE CASCADE,
               group_id        TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind            TEXT NOT NULL DEFAULT 'detected'
                               CHECK (kind IN ('detected', 'family_alert', 'help', 'redetected', 'checking_reminder',
                                               'device_problem', 'device_back', 'device_low_battery')),
               n               INTEGER NOT NULL DEFAULT 0,
               status          TEXT NOT NULL CHECK (status IN ('pending', 'retry', 'sent', 'simulated', 'no_token',
                                                               'skipped', 'failed')),
               provider        TEXT,
               attempts        INTEGER NOT NULL DEFAULT 0,
               next_attempt_at INTEGER,
               sent_count      INTEGER NOT NULL DEFAULT 0,
               last_error      TEXT,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               UNIQUE (incident_id, user_id, kind, n)
           )""",
        """INSERT INTO push_deliveries (id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                                       next_attempt_at, sent_count, last_error, created_at, updated_at)
           SELECT id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                  next_attempt_at, sent_count, last_error, created_at, updated_at FROM push_deliveries_v14""",
        "DROP TABLE push_deliveries_v14",
        "CREATE INDEX push_deliveries_due ON push_deliveries (status, next_attempt_at)",
    ]),
    (16, "약관 동의 시각, 신고 결과 푸시, 자기 휴대폰용 연결 코드 (accounts.py, incidents.py, push.py, devices.py)", [
        "ALTER TABLE users ADD COLUMN agreed_at REAL",
        # 구성원이 자기 휴대폰용으로 받은 연결 코드: '이 휴대폰으로 감지하기' 로만 쓸 수 있음 (devices.py)
        "ALTER TABLE device_pairings ADD COLUMN own_phone INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE push_deliveries RENAME TO push_deliveries_v15",
        """CREATE TABLE push_deliveries (
               id              INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id     TEXT REFERENCES incidents(id) ON DELETE CASCADE,
               group_id        TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind            TEXT NOT NULL DEFAULT 'detected'
                               CHECK (kind IN ('detected', 'family_alert', 'help', 'redetected', 'checking_reminder',
                                               'reported', 'auto_reported',
                                               'device_problem', 'device_back', 'device_low_battery')),
               n               INTEGER NOT NULL DEFAULT 0,
               status          TEXT NOT NULL CHECK (status IN ('pending', 'retry', 'sent', 'simulated', 'no_token',
                                                               'skipped', 'failed')),
               provider        TEXT,
               attempts        INTEGER NOT NULL DEFAULT 0,
               next_attempt_at INTEGER,
               sent_count      INTEGER NOT NULL DEFAULT 0,
               last_error      TEXT,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               UNIQUE (incident_id, user_id, kind, n)
           )""",
        """INSERT INTO push_deliveries (id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                                       next_attempt_at, sent_count, last_error, created_at, updated_at)
           SELECT id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                  next_attempt_at, sent_count, last_error, created_at, updated_at FROM push_deliveries_v15""",
        "DROP TABLE push_deliveries_v15",
        "CREATE INDEX push_deliveries_due ON push_deliveries (status, next_attempt_at)",
    ]),
    (17, "가족 안심 위치 공유: 공유 중인 사람과 최신 위치 하나 (location.py, 선택 기능)", [
        # 공유 중일 때만 행이 있음. 로그인 세션·사람·그룹이 없어지면 함께 지워짐 (로그아웃 = 공유 끝)
        """CREATE TABLE location_shares (
               user_id      TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
               group_id     TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               session_hash TEXT NOT NULL REFERENCES sessions(token_hash) ON DELETE CASCADE,
               started_at   REAL NOT NULL,
               agreed_at    REAL NOT NULL
           )""",
        "CREATE INDEX location_shares_group ON location_shares(group_id)",
        "CREATE INDEX location_shares_session ON location_shares(session_hash)",
        # 사람마다 최신 위치 하나만 (덮어씀). 이동 경로·과거 위치는 저장하지 않음
        """CREATE TABLE live_locations (
               user_id     TEXT PRIMARY KEY REFERENCES location_shares(user_id) ON DELETE CASCADE,
               lat         REAL NOT NULL,
               lng         REAL NOT NULL,
               accuracy    REAL,
               captured_at REAL NOT NULL,
               received_at REAL NOT NULL
           )""",
    ]),
    (18, "약 정보: 사람별 약, 건강 정보 동의 기록, 사고 때 약 한 줄 스냅숏 (medications.py)", [
        # 약 목록을 한 번이라도 저장한 시각 (NULL = 미입력, 행이 없으면 '없음')
        "ALTER TABLE users ADD COLUMN meds_entered_at REAL",
        # 본인만 봄. ingredients: 고정 성분표의 키 목록(JSON). 맞는 성분이 없으면 [] (입력한 글만)
        """CREATE TABLE user_medications (
               id           INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id      TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               pos          INTEGER NOT NULL,
               text         TEXT NOT NULL,
               ingredients  TEXT NOT NULL DEFAULT '[]',
               aspirin_dose TEXT CHECK (aspirin_dose IS NULL OR aspirin_dose IN ('low', 'pain')),
               created_at   REAL NOT NULL
           )""",
        "CREATE INDEX user_medications_user ON user_medications (user_id, pos)",
        # 동의 기록 (지우지 않고 쌓음): store = 약 정보 저장, share = 사고 때 가족에게 출혈 관련 약 여부
        """CREATE TABLE health_consents (
               id       INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind     TEXT NOT NULL CHECK (kind IN ('store', 'share')),
               granted  INTEGER NOT NULL CHECK (granted IN (0, 1)),
               version  TEXT NOT NULL,
               at       REAL NOT NULL
           )""",
        "CREATE INDEX health_consents_user ON health_consents (user_id, kind, id)",
        # 사고가 생길 때 감지 대상자마다 출혈 관련 약 여부와 그때의 공유 동의 (나중에 약을 바꿔도 사고 기록은 그대로)
        """CREATE TABLE incident_med_snapshots (
               incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               bleeding    INTEGER NOT NULL CHECK (bleeding IN (0, 1)),
               shared      INTEGER NOT NULL CHECK (shared IN (0, 1)),
               PRIMARY KEY (incident_id, user_id)
           )""",
        # 예전 자유 입력 약을 새 표로 옮김 (입력한 글 그대로, 동의 기록이 없으므로 본인만 봄).
        # 옛 칸 users.medications 는 지우지 않고 더 이상 읽지 않음 (사용자 결정 2026-11-16)
        """INSERT INTO user_medications (user_id, pos, text, ingredients, created_at)
           SELECT u.id, CAST(j.key AS INTEGER), TRIM(j.value), '[]', CAST(strftime('%s', 'now') AS REAL)
           FROM users u, json_each(u.medications) j
           WHERE u.medications IS NOT NULL AND json_valid(u.medications) AND json_type(u.medications) = 'array'
             AND j.type = 'text' AND LENGTH(TRIM(j.value)) > 0""",
        """UPDATE users SET meds_entered_at = CAST(strftime('%s', 'now') AS REAL)
           WHERE medications IS NOT NULL AND json_valid(medications) AND json_type(medications) = 'array'""",
    ]),
    (19, "약 종류: 이름을 몰라도 종류(혈압약·당뇨약·피를 묽게 하는 약·골다공증약)로 저장 (medications.py)", [
        "ALTER TABLE user_medications ADD COLUMN category TEXT CHECK (category IS NULL OR category IN ('bp', 'diabetes', 'thinner', 'osteo'))",
    ]),
    (20, "낙상 직후 부상 확인: '괜찮아요' 시각, 부상 확인 상태, 답 기록 (injury.py)", [
        # '괜찮아요'를 누른 시각. 있으면 60초 가족 알림을 건너뛰고, 질문이 끝나거나 10분 뒤 사고를 닫음 (사고를 바로 닫지 않음)
        "ALTER TABLE incidents ADD COLUMN self_ok_at INTEGER",
        # 사고당 하나: asking(묻는 중) / done(위험 없이 끝남) / red_flag(위험 답) / incomplete(끝내지 않고 종료)
        """CREATE TABLE incident_injury_checks (
               incident_id TEXT PRIMARY KEY REFERENCES incidents(id) ON DELETE CASCADE,
               state       TEXT NOT NULL CHECK (state IN ('asking', 'done', 'red_flag', 'incomplete')),
               started_at  INTEGER NOT NULL,
               ended_at    INTEGER
           )""",
        # 답마다 한 줄. 같은 항목은 먼저 저장된 답(is_primary=1)이 기준. 다른 사람·기기의 늦은 위험 답은 conflict=1 로 함께 저장
        """CREATE TABLE incident_answers (
               id          INTEGER PRIMARY KEY AUTOINCREMENT,
               answer_uid  TEXT NOT NULL UNIQUE,
               incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               phase       INTEGER NOT NULL DEFAULT 0,
               item        TEXT NOT NULL,
               answer      TEXT NOT NULL,
               method      TEXT NOT NULL CHECK (method IN ('button', 'voice')),
               answered_by TEXT REFERENCES users(id) ON DELETE SET NULL,
               answered_on TEXT NOT NULL CHECK (answered_on IN ('own_phone', 'detector_phone', 'family_phone')),
               is_primary  INTEGER NOT NULL DEFAULT 1,
               conflict    INTEGER NOT NULL DEFAULT 0,
               at          INTEGER NOT NULL,
               received_at INTEGER NOT NULL
           )""",
        "CREATE INDEX incident_answers_incident ON incident_answers (incident_id, phase, item)",
    ]),
    (21, "감지 폰 부상 질문: 답한 감지 기기, 질문을 시작한 곳 (injury.py, 2-2단계)", [
        "ALTER TABLE incident_answers ADD COLUMN device_id TEXT",
        # own = 본인 폰 버튼 뒤 / device = 감지 폰이 낙상을 보낸 순간 (본인 폰은 30초 뒤부터 함께 물음)
        "ALTER TABLE incident_injury_checks ADD COLUMN started_by TEXT NOT NULL DEFAULT 'own' CHECK (started_by IN ('own', 'device'))",
    ]),
    (22, "사고 뒤 기록: 실제 119 통화 기록, 진료 기록, 진료 기록 가족 공유 동의 (care.py, 3단계)", [
        # 동의 종류에 care_share(진료 기록을 가족과 공유)를 더함: CHECK 를 바꾸려면 표를 다시 만듦 (기록은 그대로 옮김)
        """CREATE TABLE health_consents_new (
               id       INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind     TEXT NOT NULL CHECK (kind IN ('store', 'share', 'care_share')),
               granted  INTEGER NOT NULL CHECK (granted IN (0, 1)),
               version  TEXT NOT NULL,
               at       REAL NOT NULL
           )""",
        "INSERT INTO health_consents_new (id, user_id, kind, granted, version, at) SELECT id, user_id, kind, granted, version, at FROM health_consents",
        "DROP TABLE health_consents",
        "ALTER TABLE health_consents_new RENAME TO health_consents",
        "CREATE INDEX health_consents_user ON health_consents (user_id, kind, id)",
        # 실제 119 통화 (사용자가 입력한 것만). pressed_at 이 있으면 앱의 119 버튼을 누른 줄: 사고가 끝난 뒤 한 번 물음
        """CREATE TABLE incident_call_119 (
               id          INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               caller_id   TEXT REFERENCES users(id) ON DELETE SET NULL,
               pressed_at  INTEGER,
               prompt      TEXT CHECK (prompt IS NULL OR prompt IN ('pending', 'answered', 'skipped')),
               called      TEXT CHECK (called IS NULL OR called IN ('yes', 'no')),
               called_at   INTEGER,
               ambulance   TEXT CHECK (ambulance IS NULL OR ambulance IN ('yes', 'no', 'unknown')),
               transported TEXT CHECK (transported IS NULL OR transported IN ('yes', 'no', 'unknown')),
               hospital    TEXT,
               note        TEXT,
               entered_by  TEXT REFERENCES users(id) ON DELETE SET NULL,
               entered_at  INTEGER NOT NULL
           )""",
        "CREATE INDEX incident_call_119_incident ON incident_call_119 (incident_id, caller_id)",
        # 진료 기록: 의료진 안내는 입력한 글 그대로. 본인·입력자만 보고, 본인이 care_share 에 동의하면 그룹 가족도 봄
        """CREATE TABLE incident_care (
               id             INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id    TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               subject_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               status         TEXT NOT NULL CHECK (status IN ('done', 'planned', 'none')),
               visit_at       INTEGER,
               place          TEXT CHECK (place IS NULL OR place IN ('er', 'hospital', 'clinic', 'other')),
               tests          TEXT NOT NULL DEFAULT '[]',
               clinician_note TEXT,
               revisit_on     TEXT,
               entered_by     TEXT REFERENCES users(id) ON DELETE SET NULL,
               entered_at     INTEGER NOT NULL,
               updated_at     INTEGER NOT NULL
           )""",
        "CREATE INDEX incident_care_incident ON incident_care (incident_id)",
    ]),
    (23, "사고 중 자세 보고: 감지 폰이 10초마다 보낸 자세 요약 (posture.py, 4단계)", [
        # 사진·관절 없이 요약 값만. lying 외의 값은 가족 화면에 그대로 보이지 않음 (사용자 결정 2026-11-16)
        """CREATE TABLE incident_posture (
               id          INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               device_id   TEXT,
               posture     TEXT NOT NULL CHECK (posture IN ('lying', 'not_lying', 'not_seen', 'unknown')),
               persons     INTEGER,
               observed_at INTEGER NOT NULL,
               source      TEXT NOT NULL CHECK (source IN ('fall_event', 'heartbeat'))
           )""",
        "CREATE INDEX incident_posture_incident ON incident_posture (incident_id, observed_at)",
    ]),
    (24, "낙상 뒤 24·48·72시간 확인: 추적, 확인 예정·결과, 추적 알림 종류 (followups.py, 5-1단계)", [
        # 사고당 하나 (끝난 사고마다). subject_id: 넘어진 사람 (모르면 첫 확인에서 고름)
        """CREATE TABLE incident_tracking (
               incident_id TEXT PRIMARY KEY REFERENCES incidents(id) ON DELETE CASCADE,
               subject_id  TEXT REFERENCES users(id) ON DELETE SET NULL,
               state       TEXT NOT NULL CHECK (state IN ('active', 'ended')),
               end_reason  TEXT CHECK (end_reason IS NULL OR end_reason IN
                                       ('recovered', 'symptoms_left', 'unconfirmed', 'self', 'not_a_fall')),
               ended_by    TEXT,
               ended_at    INTEGER,
               created_at  INTEGER NOT NULL
           )""",
        # 확인마다 하나. phase: 24/48/72, 99 = 연장 확인 한 번. 답은 incident_answers (같은 phase)
        """CREATE TABLE incident_followups (
               id                INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id       TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
               phase             INTEGER NOT NULL CHECK (phase IN (24, 48, 72, 99)),
               due_at            INTEGER NOT NULL,
               close_at          INTEGER NOT NULL,
               status            TEXT NOT NULL CHECK (status IN ('scheduled', 'due', 'answered', 'missed', 'cancelled')),
               reminded_at       INTEGER,
               family_alerted_at INTEGER,
               answered_at       INTEGER,
               answered_by       TEXT,
               answered_on       TEXT CHECK (answered_on IS NULL OR answered_on IN ('own_phone', 'family_phone', 'detector_phone')),
               result            TEXT CHECK (result IS NULL OR result IN ('ok', 'today', 'now')),
               reasons           TEXT,
               created_at        INTEGER NOT NULL,
               UNIQUE (incident_id, phase)
           )""",
        "CREATE INDEX incident_followups_due ON incident_followups (status, due_at)",
        # 휴대폰 알림 종류에 추적 알림을 더함: CHECK 를 바꾸려면 표를 다시 만듦 (16번과 같은 방법, 기록은 그대로)
        "ALTER TABLE push_deliveries RENAME TO push_deliveries_v23",
        """CREATE TABLE push_deliveries (
               id              INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id     TEXT REFERENCES incidents(id) ON DELETE CASCADE,
               group_id        TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind            TEXT NOT NULL DEFAULT 'detected'
                               CHECK (kind IN ('detected', 'family_alert', 'help', 'redetected', 'checking_reminder',
                                               'reported', 'auto_reported',
                                               'device_problem', 'device_back', 'device_low_battery',
                                               'followup_due', 'followup_reminder', 'followup_missed', 'followup_now',
                                               'followup_today', 'followup_symptom')),
               n               INTEGER NOT NULL DEFAULT 0,
               status          TEXT NOT NULL CHECK (status IN ('pending', 'retry', 'sent', 'simulated', 'no_token',
                                                               'skipped', 'failed')),
               provider        TEXT,
               attempts        INTEGER NOT NULL DEFAULT 0,
               next_attempt_at INTEGER,
               sent_count      INTEGER NOT NULL DEFAULT 0,
               last_error      TEXT,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               UNIQUE (incident_id, user_id, kind, n)
           )""",
        """INSERT INTO push_deliveries (id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                                       next_attempt_at, sent_count, last_error, created_at, updated_at)
           SELECT id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                  next_attempt_at, sent_count, last_error, created_at, updated_at FROM push_deliveries_v23""",
        "DROP TABLE push_deliveries_v23",
        "CREATE INDEX push_deliveries_due ON push_deliveries (status, next_attempt_at)",
    ]),
    (25, "진료용 기록: 카메라가 놓친 낙상·넘어질 뻔함을 직접 추가 (manual_falls.py, 7단계)", [
        # 그룹 모두가 봄 (사용자 결정 2026-11-20). 날짜·장소·종류만, 증상과 진료는 진료 기록에
        """CREATE TABLE manual_falls (
               id          INTEGER PRIMARY KEY AUTOINCREMENT,
               group_id    TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               subject_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind        TEXT NOT NULL CHECK (kind IN ('fall', 'near_miss')),
               occurred_on TEXT NOT NULL,
               place       TEXT,
               note        TEXT,
               entered_by  TEXT REFERENCES users(id) ON DELETE SET NULL,
               entered_at  INTEGER NOT NULL
           )""",
        "CREATE INDEX manual_falls_group ON manual_falls (group_id, occurred_on)",
    ]),
    (26, "예방 탭: 자가 점검·측정(본인만), 운동 기록과 가족 응원(그룹) (prevention.py, 8단계)", [
        """CREATE TABLE prevent_entries (
               id      INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind    TEXT NOT NULL CHECK (kind IN ('stay_independent', 'home_check', 'chair_stand', 'balance')),
               data    TEXT NOT NULL,
               score   INTEGER NOT NULL,
               flag    INTEGER NOT NULL DEFAULT 0,
               at      INTEGER NOT NULL
           )""",
        "CREATE INDEX prevent_entries_user ON prevent_entries (user_id, at)",
        """CREATE TABLE exercise_logs (
               id      INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               day     TEXT NOT NULL,
               program TEXT NOT NULL CHECK (program IN ('basic', 'general', 'other')),
               at      INTEGER NOT NULL,
               UNIQUE (user_id, day, program)
           )""",
        """CREATE TABLE exercise_cheers (
               id        INTEGER PRIMARY KEY AUTOINCREMENT,
               to_user   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               from_user TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               week      TEXT NOT NULL,
               at        INTEGER NOT NULL,
               UNIQUE (to_user, from_user, week)
           )""",
    ]),
    (27, "예방 탭: 질병관리청 '한 발 서기'(양발 2번씩) 기록 종류 추가 (prevention.py)", [
        # 종류 CHECK 를 바꾸려면 표를 다시 만듦 (기록은 그대로 옮김)
        """CREATE TABLE prevent_entries_new (
               id      INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind    TEXT NOT NULL CHECK (kind IN ('stay_independent', 'home_check', 'chair_stand', 'balance', 'one_leg')),
               data    TEXT NOT NULL,
               score   INTEGER NOT NULL,
               flag    INTEGER NOT NULL DEFAULT 0,
               at      INTEGER NOT NULL
           )""",
        "INSERT INTO prevent_entries_new (id, user_id, kind, data, score, flag, at) SELECT id, user_id, kind, data, score, flag, at FROM prevent_entries",
        "DROP TABLE prevent_entries",
        "ALTER TABLE prevent_entries_new RENAME TO prevent_entries",
        "CREATE INDEX prevent_entries_user ON prevent_entries (user_id, at)",
    ]),
    (28, "하루 첫 모습 확인: 집 설정(켜기·확인 시각·외출·본인 동의), 날마다 첫 모습과 확인 단계, 알림 종류 (daily_check.py, 9단계)", [
        """CREATE TABLE home_daily_check (
               home_id     TEXT PRIMARY KEY REFERENCES homes(id) ON DELETE CASCADE,
               enabled     INTEGER NOT NULL DEFAULT 0,
               deadline    INTEGER NOT NULL DEFAULT 600,          -- 분 (600 = 오전 10시)
               away_until  TEXT,                                  -- 외출·입원 끝나는 날 (그날까지 쉼)
               consent_by  TEXT REFERENCES users(id) ON DELETE SET NULL,   -- 동의한 본인 (없으면 시작 안 함)
               consent_at  INTEGER,
               enabled_at  INTEGER,
               updated_by  TEXT,
               updated_at  INTEGER NOT NULL
           )""",
        # 집·날짜(한국)마다 하나. 첫 모습 시각만 (영상 없음)
        """CREATE TABLE daily_sightings (
               home_id             TEXT NOT NULL REFERENCES homes(id) ON DELETE CASCADE,
               day                 TEXT NOT NULL,
               first_seen_at       INTEGER,
               seen_device         TEXT,
               state               TEXT NOT NULL CHECK (state IN ('asking', 'alerted', 'ok', 'skipped')),
               skip_reason         TEXT CHECK (skip_reason IS NULL OR skip_reason IN ('away', 'device', 'late_start')),
               ask_at              INTEGER,
               alerted_at          INTEGER,
               answered_at         INTEGER,
               answered_by         TEXT,
               answered_on         TEXT CHECK (answered_on IS NULL OR answered_on IN ('detector_phone', 'own_phone', 'family_phone')),
               seen_after_alert_at INTEGER,
               PRIMARY KEY (home_id, day)
           )""",
        # 휴대폰 알림 종류에 하루 확인 알림을 더함 (24번과 같은 방법으로 표를 다시 만듦, 기록은 그대로)
        "ALTER TABLE push_deliveries RENAME TO push_deliveries_v27",
        """CREATE TABLE push_deliveries (
               id              INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id     TEXT REFERENCES incidents(id) ON DELETE CASCADE,
               group_id        TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind            TEXT NOT NULL DEFAULT 'detected'
                               CHECK (kind IN ('detected', 'family_alert', 'help', 'redetected', 'checking_reminder',
                                               'reported', 'auto_reported',
                                               'device_problem', 'device_back', 'device_low_battery',
                                               'followup_due', 'followup_reminder', 'followup_missed', 'followup_now',
                                               'followup_today', 'followup_symptom',
                                               'daily_ask', 'daily_missed', 'daily_seen')),
               n               INTEGER NOT NULL DEFAULT 0,
               status          TEXT NOT NULL CHECK (status IN ('pending', 'retry', 'sent', 'simulated', 'no_token',
                                                               'skipped', 'failed')),
               provider        TEXT,
               attempts        INTEGER NOT NULL DEFAULT 0,
               next_attempt_at INTEGER,
               sent_count      INTEGER NOT NULL DEFAULT 0,
               last_error      TEXT,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               UNIQUE (incident_id, user_id, kind, n)
           )""",
        """INSERT INTO push_deliveries (id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                                       next_attempt_at, sent_count, last_error, created_at, updated_at)
           SELECT id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                  next_attempt_at, sent_count, last_error, created_at, updated_at FROM push_deliveries_v27""",
        "DROP TABLE push_deliveries_v27",
        "CREATE INDEX push_deliveries_due ON push_deliveries (status, next_attempt_at)",
    ]),
    (29, "낙상 알림 안전장치: 잘못 감지 기록, 조용히 끝난 낙상 요약·오래 끝나지 않은 확인·잘못 감지 알림 종류 (UX 점검 2026-12-04)", [
        "ALTER TABLE incidents ADD COLUMN false_alarm_by TEXT",
        "ALTER TABLE incidents ADD COLUMN false_alarm_at INTEGER",
        "ALTER TABLE push_deliveries RENAME TO push_deliveries_v28",
        """CREATE TABLE push_deliveries (
               id              INTEGER PRIMARY KEY AUTOINCREMENT,
               incident_id     TEXT REFERENCES incidents(id) ON DELETE CASCADE,
               group_id        TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
               user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
               kind            TEXT NOT NULL DEFAULT 'detected'
                               CHECK (kind IN ('detected', 'family_alert', 'help', 'redetected', 'checking_reminder',
                                               'reported', 'auto_reported',
                                               'device_problem', 'device_back', 'device_low_battery',
                                               'followup_due', 'followup_reminder', 'followup_missed', 'followup_now',
                                               'followup_today', 'followup_symptom',
                                               'daily_ask', 'daily_missed', 'daily_seen',
                                               'fall_summary', 'checking_stale', 'false_alarm')),
               n               INTEGER NOT NULL DEFAULT 0,
               status          TEXT NOT NULL CHECK (status IN ('pending', 'retry', 'sent', 'simulated', 'no_token',
                                                               'skipped', 'failed')),
               provider        TEXT,
               attempts        INTEGER NOT NULL DEFAULT 0,
               next_attempt_at INTEGER,
               sent_count      INTEGER NOT NULL DEFAULT 0,
               last_error      TEXT,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               UNIQUE (incident_id, user_id, kind, n)
           )""",
        """INSERT INTO push_deliveries (id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                                       next_attempt_at, sent_count, last_error, created_at, updated_at)
           SELECT id, incident_id, group_id, user_id, kind, n, status, provider, attempts,
                  next_attempt_at, sent_count, last_error, created_at, updated_at FROM push_deliveries_v28""",
        "DROP TABLE push_deliveries_v28",
        "CREATE INDEX push_deliveries_due ON push_deliveries (status, next_attempt_at)",
    ]),
]

BUSY_TIMEOUT_MS = 10_000  # 다른 스레드가 쓰는 중이면 이 시간까지 기다림


def connect(path):
    """Open a connection: foreign keys on, rows as dict-like objects, explicit transactions (autocommit mode)."""
    conn = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return conn


@contextmanager
def session(path):
    """One connection per request or task (sqlite3 connections are not shared between threads)."""
    conn = connect(path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(conn):
    """BEGIN IMMEDIATE ... COMMIT, or ROLLBACK on any error."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def schema_version(conn):
    row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    return row[0] or 0


def _use_wal(conn):
    """Switch to WAL once. The switch needs the whole database for a moment and SQLite does not wait for it
    (busy_timeout does not apply), so when another server process is starting at the same time, retry briefly."""
    deadline = time.monotonic() + BUSY_TIMEOUT_MS / 1000
    while True:
        try:
            if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def init(path, migrations=None):
    """Create the database file if needed and apply pending migrations in order.

    Safe to call on every server start. Each migration runs in its own transaction, so a
    failed migration leaves the database at the previous version. Returns the schema version.
    """
    migrations = MIGRATIONS if migrations is None else migrations
    versions = [m[0] for m in migrations]
    if versions != sorted(set(versions)):
        raise ValueError("migration versions must be unique and increasing")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with session(path) as conn:
        # 여러 스레드가 읽고 쓰는 서버에 맞는 저장 방식 (파일 옆에 -wal, -shm 파일이 생김)
        _use_wal(conn)
        conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                            version     INTEGER PRIMARY KEY,
                            description TEXT NOT NULL,
                            applied_at  TEXT NOT NULL
                        )""")
        done = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
        for version, description, statements in migrations:
            if version in done:
                continue
            with transaction(conn):
                # 위에서 목록을 읽은 뒤 다른 서버 프로세스가 먼저 적용했을 수 있으므로,
                # 쓰기 잠금(BEGIN IMMEDIATE)을 잡은 뒤 다시 확인하고 아직일 때만 적용
                if conn.execute("SELECT 1 FROM schema_migrations WHERE version = ?", (version,)).fetchone():
                    continue
                for sql in statements:
                    conn.execute(sql)
                conn.execute("INSERT INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
                             (version, description, time.strftime("%Y-%m-%d %H:%M:%S")))
        return schema_version(conn)


def health(path):
    """Quick check for the health API: the database opens and answers. Returns (ok, schema_version)."""
    try:
        with session(path) as conn:
            return True, schema_version(conn)
    except sqlite3.Error:
        return False, None
