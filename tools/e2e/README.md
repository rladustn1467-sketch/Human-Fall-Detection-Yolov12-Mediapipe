# 끝까지 도는 시험 (복사본 서버 전용)

모든 시험은 임시 폴더의 **서버 복사본**에서 돌아요. 시험 포트(에뮬레이터 시험은 8012)를 데모 서버 같은 다른 서버가 쓰고 있으면 시험을 시작하지 않아요. 운영 서버와 운영 DB는 건드리지 않고, `.env`도 복사하지 않아요. 119 전화 버튼은 링크만 검사하고 누르지 않아요.

| 시험 | 필요한 것 | 무엇을 확인 |
|---|---|---|
| `server/tests/test_full_flow.py` | 서버 venv | 등록부터 기기 삭제까지 10단계. 서버 시험 전체를 돌릴 때 함께 실행 |
| `run_browser.py` | 서버 venv, Node, Chrome | 화면 자동 갱신, 사고 인계, 모의 신고 뒤 119 링크, 관리자 화면 |
| `run_onboarding.py` | 서버 venv, Node, Chrome | 처음 설정에서 뒤로 돌아가 수정, 다른 집 고르기, 새로고침 |
| `run_emulator.py` | 서버 venv, 켜진 에뮬레이터, debug APK | 실제 앱으로 연결, 낙상, 복구, 로그아웃 |
| `run_phone_setup.py` | 서버 venv, 켜진 에뮬레이터, debug APK | '이 휴대폰으로 감지하기'의 연결 전 테스트: 배터리 안내, 사람이 잘 보이면 연결 후 가입 마무리, 뒤로·나중에, 홈에서 마저 연결, 감지 화면의 '돌아가기' |
| `run_meds.py` | 서버 venv, Node, Chrome | 복용약: 검색·표시(이름 먼저, 분류 다음), 아스피린 용도, 저장·공유 동의, 가족에게 보이는 한 줄(구성원 화면·사고 화면·119 확인), 철회, 처음 설정에서 동의 거부 (가짜 시험 계정의 가짜 약만) |
| `run_injury.py` | 서버 venv, Node, Chrome | 낙상 직후 부상 질문: '괜찮아요' → 질문 → 종료(가족 알림 없음), 이전 질문, '도움이 필요해요' → 위험 답 → 멈춤, 가족 화면 요약·미확인 문구, 119 확인 화면, 사고 기록, 감지 폰이 먼저 묻는 사고에서 30초 뒤 본인 폰 질문 (개발용 시험 낙상만) |
| `run_records.py` | 서버 venv, Node, Chrome | 사고 뒤 기록: '119에 말할 내용'의 소방청 순서와 '확인 안 됨', 다른 사람 약 숨김, 119 버튼 누름 기록(이 시험은 전화 앱을 열지 않음), 사고가 끝난 뒤 누른 사람에게만 '통화하셨나요?' 한 번, 통화 기록은 그룹 모두, 진료 기록은 본인·입력자만 → 공유 동의 시 가족, 철회 시 다시 숨김 (개발용 시험 낙상만) |
| `run_followup.py` | 서버 venv, Node, Chrome | 낙상 뒤 24·48·72시간 확인 (복사본 DB 에서 예정 시각만 앞당김): 홈 카드, 단계별 질문(위험 신호·아픈 곳·당시와 비교·평소 생활·진료), 새로 아픈 곳 → 오늘 진료 권유와 가족 알림, 가족 대리 답·위험 신호 → 지금 진료 화면(119 링크는 누르지 않음), 사고 기록, 증상이 생겼어요, 다 나았어요 |
| `run_followup_emulator.py` | 서버 venv, 켜진 에뮬레이터, debug APK | 감지 전용 공기계에서 낙상 뒤 확인에 답하기: 상태 신호로 알림·감지 화면 버튼, 이름 없는 질문 화면, 단계별 답 → '감지 폰'으로 저장, 위험 신호 → 지금 진료 화면과 가족·본인 알림 (복사본 DB 에서 예정 시각만 앞당김) |
| `run_voice_emulator.py` | 서버 venv, 켜진 에뮬레이터, debug APK, UR Fall 누운 사진(저장소 밖) | 감지 폰 질문 화면의 음성: 질문 읽어 주기(한국어 음성이 있을 때), 들은 말 '아니요' → 답 저장, 못 알아들으면 한 번 더 → 버튼, '도와줘' → 도움 요청·가족 알림, 낙상 뒤 확인에서 '네', '도와 주세요' 버튼, 마이크 허용 버튼. 에뮬레이터에는 사람 목소리가 없어 debug 전용 신호가 인식기가 들은 글을 대신함 (실제 목소리 인식은 실제 폰에서) |
| `run_record.py` | 서버 venv, Node, Chrome | 진료용 기록: 12개월 넘어짐 수(감지 + 직접 추가)와 넘어질 뻔함, 세계 낙상 지침 고위험 기준(예/확인 안 됨/앱에서 묻지 않음, 보는 사람에게 보이는 정보만), 사고마다 자세 기록과 '1시간 넘게 못 일어남'의 근거, 의사에게 물어볼 것, 진단이 아니라는 맺음, 직접 추가·지우기 (인쇄 버튼은 누르지 않음) |
| `run_prevent.py` | 서버 venv, Node, Chrome | 예방 탭: 나의 점검(CDC 12문항, 1·2번 2점, 4점 이상 → 의사와 이야기, 항목별 안내), 30초 의자 일어서기 타이머와 나이·성별 기준, 4단계 균형 검사, 위험 신호 → 운동 전 의사 상담·기초군 권유, 질병관리청 운동 연결, 주 3회 운동 기록, 가족은 운동한 날만 보고 응원(점검 결과는 못 봄), 집 안 점검 21문항 |
| `run_daily.py` | 서버 venv, Node, Chrome | 하루 첫 모습 확인: 가족이 켜면 본인 동의 카드 → 동의, 첫 모습 시각이 집 카드에, 모습이 없으면 본인 홈에 '잘 지내세요?', 30분 뒤 가족에게 '아직 오늘 모습이 확인되지 않았어요'와 '안부를 확인했어요', 확인 시각·외출 변경과 누가 바꿨는지 알림, 동의 철회 |
| `run_daily_emulator.py` | 서버 venv, 켜진 에뮬레이터, debug APK, UR Fall 사진 | 하루 첫 모습 확인 감지 폰: 잠금 위 '잘 지내세요?' 화면(이름 없음), 음성 '네'로 답함, 묻는 중에 사람이 보이면 첫 모습을 바로 보내고 화면이 저절로 닫힘 (시험용 PIN 1234를 걸었다가 지움) |
| `run_print_emulator.py` | 서버 venv, 켜진 에뮬레이터, debug APK | 앱의 'PDF로 저장·인쇄'가 안드로이드 인쇄 화면을 엶 (저장·인쇄는 하지 않고 돌아옴) |
| `run_posture.py` | 서버 venv, Node, Chrome | 사고 중 자세 (가짜 감지 폰은 HTTP 로만): '누운 자세 확인', '낙상 자세 아님'은 보이지 않고 '현재 상태 미확인 · 마지막 누운 자세 확인', 사람을 못 찾음, 여러 사람, '기립 상태 미확인', 사고 기록의 누운 자세 확인 때 |
| `run_posture_emulator.py` | 서버 venv, 켜진 에뮬레이터, debug APK, UR Fall 누운 사진(저장소 밖) | 실제 앱의 자세 보고: 낙상 전에는 안 보냄, 낙상 직후 10초 간격 시작, 누운 자세 보고, 앱이 멈추면 20초 뒤 미확인, 사고가 끝나면 보고를 멈춤 (상태 신호 간격을 시험용으로 바꾸지 않음) |
| `run_detector_questions.py` | 서버 venv, 켜진 에뮬레이터, debug APK, UR Fall 낙상 영상(저장소 밖) | 감지 전용 공기계의 낙상 직후 부상 질문: 화면 꺼짐·PIN 잠금에서 잠금 위 질문 화면, 감지 폰 답 저장, 본인 폰 '괜찮아요'면 감지 폰 질문 종료, 전체 화면 알림 권한이 꺼진 폰은 알림 버튼으로 답(잠금 유지)·감지 화면 안내·30초 뒤 본인 폰 질문, '화면 켜 두기', 위험 답 → 도움 요청 (시험용 PIN 1234 를 잠시 설정했다가 지움) |
| `run_location.py` | 서버 venv, Node, Chrome | 가족 위치 공유: 동의, 권한 거부, 지도, 오래된 위치, 끄기·로그아웃·그룹 나가기 (화면에 가짜 위치를 넣음) |
| `run_location_emulator.py` | 서버 venv, 켜진 에뮬레이터, debug APK | 가족 위치 공유: 실제 앱의 위치 권한 창, 가상 GPS(`adb emu geo fix`), 백그라운드 멈춤, GPS 꺼짐, 권한 철회 |

## 실행

프로젝트 폴더에서 서버 venv 의 Python 으로 실행해요.

```powershell
python tools\e2e\run_browser.py
python tools\e2e\run_onboarding.py
python tools\e2e\run_emulator.py --frames <녹화 프레임 폴더>
python tools\e2e\run_phone_setup.py [--person <사람이 전신으로 보이는 사진 폴더>]
python tools\e2e\run_meds.py
python tools\e2e\run_injury.py
python tools\e2e\run_detector_questions.py
python tools\e2e\run_records.py
python tools\e2e\run_posture.py
python tools\e2e\run_followup.py
python tools\e2e\run_followup_emulator.py
python tools\e2e\run_voice_emulator.py
python tools\e2e\run_record.py
python tools\e2e\run_print_emulator.py
python tools\e2e\run_daily.py
python tools\e2e\run_daily_emulator.py
python tools\e2e\run_prevent.py
python tools\e2e\run_posture_emulator.py
python tools\e2e\run_location.py
python tools\e2e\run_location_emulator.py
```

위치 시험은 서버 복사본을 `FD_LOCATION_SHARING=1` 로 켜고, 실제 사람의 위치가 아닌 정해 둔 가짜 좌표만 써요.

- `run_emulator.py` 는 APK 안의 서버 주소가 `http://localhost:8012/app/next/` 여야 해요.
- `--frames` 폴더 이름의 낙상 영상 프레임은 저장소에 없어요 (데이터셋). 없으면 낙상 단계를 건너뛰고 그렇게 표시해요.
- `run_phone_setup.py` 의 '사람이 잘 보이는 경우'는 기본으로 저장소 밖 UR Fall 사진(`humanfall/datasets/urfall/rgb/adl-01-cam0-rgb` 36~45번)을 카메라 대신 써요. 없으면 그 부분을 SKIP 으로 표시해요. 에뮬레이터 카메라에는 사람이 없어서 '안 보이는 경우'에 그대로 써요.
- 시험을 돌리면 에뮬레이터 앱 데이터가 지워져요.

## 결과를 읽는 법

가상 시험 통과는 서버와 앱 코드가 그 흐름대로 동작한다는 뜻이에요. **실제 휴대폰의 카메라, 절전, 발열, 통신을 보증하지 않아요.** 실제 기기에서만 볼 수 있는 항목은 `docs/DEVICE_HTTPS_READINESS.md` 의 C 단계에 있어요.

debug 빌드의 시험 옵션(`test_block_frames_seconds`, `test_fail_analysis_seconds`, `mock_frames_dir`, 앱 내부 저장소의 `files/setup_test_frames`)은 배포용 빌드에서 동작하지 않아요.
