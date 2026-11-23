"""Medications of a person, the two consents that go with them, and the one line the family may see in a fall.

Design: humanfall/reports/낙상 후 대응 기능 설계.md (6장, 결정 6·10·16) and 1단계 약 정보 구현 계획.md.

- Classification is a FIXED ingredient table below (no AI, no outside API). Each row names its source.
  Only the blood-thinning groups (항응고제, 항혈소판제) are in it for now; fall-risk drugs (STOPPFall) come with
  the prevention tab. Text that matches nothing is kept as typed, without any mark (so it never looks 'safe').
- Health information is 민감정보: storing it needs its own consent (kind 'store'), and showing anything to the
  family needs another one (kind 'share'). Both are kept as a history (who, what, when, which text version).
- Medications are visible only to their owner. During a fall, and only if the person agreed to 'share' BEFORE
  the fall, family members see one line: 출혈 관련 약 복용 중 / 등록 안 됨. Withdrawing the consent hides that
  line again, also in past incidents.
- Display: exact name first, then the class: "와파린 (Warfarin) — 항응고제 · 피를 묽게 하는 약".
"""
import json
import re
import time

import db
from accounts import AccountError

SRC_AC = "https://common.health.kr/shared/healthkr/pharmreview/항응고제.pdf"
SRC_AP = "https://common.health.kr/shared/healthkr/pharmreview/항혈소판제.pdf"
SRC_BP = "https://common.health.kr/shared/healthkr/pharmreview/고혈압 치료제.pdf"
SRC_DM = "https://common.health.kr/shared/healthkr/pharmreview/당뇨병 치료제.pdf"
ANTICOAGULANT, ANTIPLATELET = "항응고제", "항혈소판제"
BP, DM = "혈압약", "당뇨약"
PLAIN = {ANTICOAGULANT: "피를 묽게 하는 약", ANTIPLATELET: "혈소판이 뭉치지 않게 하는 약"}

# 성분: 한국어 이름, 영문 이름, WHO ATC 코드, 분류, 세부 분류, 출처 (약학정보원 이름·분류, WHO ATC 색인)
INGREDIENTS = {
    "warfarin": ("와파린", "Warfarin", "B01AA03", ANTICOAGULANT, "비타민 K 길항제", SRC_AC),
    "dabigatran": ("다비가트란", "Dabigatran", "B01AE07", ANTICOAGULANT, "직접 트롬빈 억제제", SRC_AC),
    "rivaroxaban": ("리바록사반", "Rivaroxaban", "B01AF01", ANTICOAGULANT, "Xa 인자 억제제", SRC_AC),
    "apixaban": ("아픽사반", "Apixaban", "B01AF02", ANTICOAGULANT, "Xa 인자 억제제", SRC_AC),
    "edoxaban": ("에독사반", "Edoxaban", "B01AF03", ANTICOAGULANT, "Xa 인자 억제제", SRC_AC),
    "clopidogrel": ("클로피도그렐", "Clopidogrel", "B01AC04", ANTIPLATELET, "ADP 수용체 길항제", SRC_AP),
    "prasugrel": ("프라수그렐", "Prasugrel", "B01AC22", ANTIPLATELET, "ADP 수용체 길항제", SRC_AP),
    "ticagrelor": ("티카그렐러", "Ticagrelor", "B01AC24", ANTIPLATELET, "ADP 수용체 길항제", SRC_AP),
    "cilostazol": ("실로스타졸", "Cilostazol", "B01AC23", ANTIPLATELET, "PDE 억제제", SRC_AP),
    "aspirin": ("아스피린", "Aspirin", "B01AC06", ANTIPLATELET, "COX 억제제", SRC_AP),
    # 혈압약 (약학정보원 '고혈압 치료제' 표, ATC 는 WHO 색인에서 확인. 2026-11-16 조사:
    # research_notes/낙상 후 대응 기능 설계/bp_dm_drugs_and_terms.md)
    "amlodipine": ("암로디핀", "Amlodipine", "C08CA01", BP, "칼슘채널차단제", SRC_BP),
    "nifedipine": ("니페디핀", "Nifedipine", "C08CA05", BP, "칼슘채널차단제", SRC_BP),
    "lercanidipine": ("레르카니디핀", "Lercanidipine", "C08CA13", BP, "칼슘채널차단제", SRC_BP),
    "felodipine": ("펠로디핀", "Felodipine", "C08CA02", BP, "칼슘채널차단제", SRC_BP),
    "telmisartan": ("텔미사르탄", "Telmisartan", "C09CA07", BP, "안지오텐신Ⅱ수용체차단제(ARB)", SRC_BP),
    "valsartan": ("발사르탄", "Valsartan", "C09CA03", BP, "안지오텐신Ⅱ수용체차단제(ARB)", SRC_BP),
    "losartan": ("로사르탄", "Losartan", "C09CA01", BP, "안지오텐신Ⅱ수용체차단제(ARB)", SRC_BP),
    "olmesartan": ("올메사르탄", "Olmesartan", "C09CA08", BP, "안지오텐신Ⅱ수용체차단제(ARB)", SRC_BP),
    "candesartan": ("칸데사르탄", "Candesartan", "C09CA06", BP, "안지오텐신Ⅱ수용체차단제(ARB)", SRC_BP),
    "fimasartan": ("피마사르탄", "Fimasartan", "C09CA10", BP, "안지오텐신Ⅱ수용체차단제(ARB)", SRC_BP),
    "irbesartan": ("이르베사르탄", "Irbesartan", "C09CA04", BP, "안지오텐신Ⅱ수용체차단제(ARB)", SRC_BP),
    "ramipril": ("라미프릴", "Ramipril", "C09AA05", BP, "안지오텐신전환효소억제제(ACE억제제)", SRC_BP),
    "perindopril": ("페린도프릴", "Perindopril", "C09AA04", BP, "안지오텐신전환효소억제제(ACE억제제)", SRC_BP),
    "hydrochlorothiazide": ("히드로클로로티아지드", "Hydrochlorothiazide", "C03AA03", BP, "이뇨제(티아지드계)", SRC_BP),
    "indapamide": ("인다파미드", "Indapamide", "C03BA11", BP, "이뇨제(티아지드 유사)", SRC_BP),
    "chlortalidone": ("클로르탈리돈", "Chlortalidone", "C03BA04", BP, "이뇨제(티아지드 유사)", SRC_BP),
    "bisoprolol": ("비소프롤롤", "Bisoprolol", "C07AB07", BP, "베타차단제", SRC_BP),
    "atenolol": ("아테놀롤", "Atenolol", "C07AB03", BP, "베타차단제", SRC_BP),
    "nebivolol": ("네비볼롤", "Nebivolol", "C07AB12", BP, "베타차단제", SRC_BP),
    "carvedilol": ("카르베딜롤", "Carvedilol", "C07AG02", BP, "베타차단제(알파·베타)", SRC_BP),
    # 당뇨약 (약학정보원 '당뇨병 치료제' 표, ATC 는 WHO 색인. 둘라글루티드 ATC 는 확인하지 못해 비워 둠)
    "metformin": ("메트포르민", "Metformin", "A10BA02", DM, "비구아니드", SRC_DM),
    "glimepiride": ("글리메피리드", "Glimepiride", "A10BB12", DM, "설포닐우레아", SRC_DM),
    "gliclazide": ("글리클라지드", "Gliclazide", "A10BB09", DM, "설포닐우레아", SRC_DM),
    "sitagliptin": ("시타글립틴", "Sitagliptin", "A10BH01", DM, "DPP-4 억제제", SRC_DM),
    "linagliptin": ("리나글립틴", "Linagliptin", "A10BH05", DM, "DPP-4 억제제", SRC_DM),
    "vildagliptin": ("빌다글립틴", "Vildagliptin", "A10BH02", DM, "DPP-4 억제제", SRC_DM),
    "saxagliptin": ("삭사글립틴", "Saxagliptin", "A10BH03", DM, "DPP-4 억제제", SRC_DM),
    "gemigliptin": ("제미글립틴", "Gemigliptin", "A10BH06", DM, "DPP-4 억제제", SRC_DM),
    "evogliptin": ("에보글립틴", "Evogliptin", "A10BH07", DM, "DPP-4 억제제", SRC_DM),
    "teneligliptin": ("테네리글립틴", "Teneligliptin", "A10BH08", DM, "DPP-4 억제제", SRC_DM),
    "empagliflozin": ("엠파글리플로진", "Empagliflozin", "A10BK03", DM, "SGLT-2 억제제", SRC_DM),
    "dapagliflozin": ("다파글리플로진", "Dapagliflozin", "A10BK01", DM, "SGLT-2 억제제", SRC_DM),
    "ipragliflozin": ("이프라글리플로진", "Ipragliflozin", "A10BK05", DM, "SGLT-2 억제제", SRC_DM),
    "enavogliflozin": ("이나보글리플로진", "Enavogliflozin", "A10BK09", DM, "SGLT-2 억제제", SRC_DM),
    "pioglitazone": ("피오글리타존", "Pioglitazone", "A10BG03", DM, "티아졸리딘디온", SRC_DM),
    "lobeglitazone": ("로베글리타존", "Lobeglitazone", "A10BG04", DM, "티아졸리딘디온", SRC_DM),
    "repaglinide": ("레파글리니드", "Repaglinide", "A10BX02", DM, "메글리티나이드", SRC_DM),
    "insulin_glargine": ("인슐린 글라진", "Insulin glargine", "A10AE04", DM, "인슐린(지속형)", SRC_DM),
    "insulin_degludec": ("인슐린 데글루덱", "Insulin degludec", "A10AE06", DM, "인슐린(지속형)", SRC_DM),
    "insulin_aspart": ("인슐린 아스파트", "Insulin aspart", "A10AB05", DM, "인슐린(초속효성)", SRC_DM),
    "insulin_lispro": ("인슐린 리스프로", "Insulin lispro", "A10AB04", DM, "인슐린(초속효성)", SRC_DM),
    "tirzepatide": ("터제파타이드", "Tirzepatide", "A10BX16", DM, "GIP/GLP-1 주사제", SRC_DM),
    "dulaglutide": ("둘라글루티드", "Dulaglutide", None, DM, "GLP-1 주사제", SRC_DM),
}
# 분류 → 약 종류 (종류 칩과 같은 키)
CLASS_CATEGORY = {ANTICOAGULANT: "thinner", ANTIPLATELET: "thinner", BP: "bp", DM: "diabetes"}

# 검색용 이름 → 성분 (복합제는 성분 여러 개). 제품명은 약학정보원·언론 자료로 확인한 것만. 분류는 언제나 성분으로 함.
# '쿠마딘'은 국내 제품명으로 확인되지 않아 넣지 않음 (약학정보원에서는 분류 이름 '쿠마딘 유도체')
ALIASES = [
    ("프라닥사", ["dabigatran"]), ("자렐토", ["rivaroxaban"]), ("엘리퀴스", ["apixaban"]), ("릭시아나", ["edoxaban"]),
    ("플라빅스", ["clopidogrel"]), ("에피언트", ["prasugrel"]), ("브릴린타", ["ticagrelor"]),
    ("프레탈", ["cilostazol"]), ("실로스탄", ["cilostazol"]),
    ("아스피린프로텍트", ["aspirin"]), ("아스트릭스", ["aspirin"]), ("아스피린장용", ["aspirin"]),
    # 클로피도그렐 + 아스피린 복합제 (현재 허가 상태는 의약품안전나라에서 확인하지 못함, 검색 보조로만)
    ("플라빅스에이", ["clopidogrel", "aspirin"]), ("클로스원", ["clopidogrel", "aspirin"]),
    ("피도글에이", ["clopidogrel", "aspirin"]),
    # 혈압약 제품명 (약학정보원 표·언론으로 확인한 짝만. 아프로벨·아서틸은 확인하지 못해 뺌)
    ("노바스크", ["amlodipine"]), ("아달라트", ["nifedipine"]), ("자니딥", ["lercanidipine"]), ("무노발", ["felodipine"]),
    ("미카르디스", ["telmisartan"]), ("디오반", ["valsartan"]), ("코자", ["losartan"]), ("올메텍", ["olmesartan"]),
    ("아타칸", ["candesartan"]), ("카나브", ["fimasartan"]), ("트리테이스", ["ramipril"]), ("다이크로짇", ["hydrochlorothiazide"]),
    ("후루덱스", ["indapamide"]), ("콩코르", ["bisoprolol"]), ("테놀민", ["atenolol"]), ("딜라트렌", ["carvedilol"]),
    ("트윈스타", ["telmisartan", "amlodipine"]), ("아모잘탄", ["losartan", "amlodipine"]),
    ("엑스포지", ["valsartan", "amlodipine"]), ("세비카", ["olmesartan", "amlodipine"]), ("듀카브", ["fimasartan", "amlodipine"]),
    # 당뇨약 제품명 (포시가는 국내 판매 종료로 뺌. 테넬리아·직듀오 등 성분 짝을 확인하지 못한 것도 뺌)
    ("다이아벡스", ["metformin"]), ("글루코파지", ["metformin"]), ("아마릴", ["glimepiride"]), ("디아미크롱", ["gliclazide"]),
    ("자누비아", ["sitagliptin"]), ("트라젠타", ["linagliptin"]), ("가브스", ["vildagliptin"]), ("온글라이자", ["saxagliptin"]),
    ("제미글로", ["gemigliptin"]), ("슈가논", ["evogliptin"]), ("자디앙", ["empagliflozin"]), ("슈글렛", ["ipragliflozin"]),
    ("엔블로", ["enavogliflozin"]), ("액토스", ["pioglitazone"]), ("듀비에", ["lobeglitazone"]), ("노보넘", ["repaglinide"]),
    ("란투스", ["insulin_glargine"]), ("트레시바", ["insulin_degludec"]), ("노보래피드", ["insulin_aspart"]),
    ("휴마로그", ["insulin_lispro"]), ("트루리시티", ["dulaglutide"]),
    ("트라젠타듀오", ["linagliptin", "metformin"]), ("자디앙듀오", ["empagliflozin", "metformin"]),
    # 성분 짝을 처방 통계 기사로 부분 확인한 복합제 (제미메트 = 2025년 당뇨약 처방 1위)
    ("제미메트", ["gemigliptin", "metformin"]), ("자누메트", ["sitagliptin", "metformin"]),
]
ASPIRIN_DOSES = ("low", "pain")   # low: 심장·혈관 예방용 저용량(항혈소판제), pain: 진통·해열 용량. None = 확인 안 됨

# 약 종류 (사용자 결정 2026-11-16): 이름을 몰라도 종류만 고를 수 있음. 'thinner'는 이름을 몰라도 출혈 관련 약으로 봄
CATEGORIES = {"bp": "혈압약", "diabetes": "당뇨약", "thinner": "피를 묽게 하는 약", "osteo": "골다공증약"}
# 종류를 고르면 보여 주는 대표 약 (확인된 성분표가 있는 종류만). 혈압약·당뇨약 예시는 확인된 목록을 만든 뒤에
CATEGORY_EXAMPLES = {
    "thinner": ["와파린", "자렐토", "엘리퀴스", "릭시아나", "프라닥사", "플라빅스", "브릴린타", "아스피린"],
    # 국내 처방이 많은 것부터 (2022 ARB+CCB 복합제 처방액, 2026 상반기 성분별 처방액)
    "bp": ["트윈스타", "아모잘탄", "엑스포지", "세비카", "듀카브", "노바스크", "미카르디스", "카나브", "코자", "디오반", "올메텍"],
    # 2025 당뇨약 처방액 순위 기사 + 약학정보원 대표 제품
    "diabetes": ["제미메트", "자디앙", "트라젠타", "다이아벡스", "아마릴", "자누비아", "제미글로", "트레시바", "란투스", "트루리시티", "액토스"],
}

MAX_ITEMS = 30
TEXT_MAX = 40
CONSENT_KINDS = ("store", "share", "care_share")   # care_share: 진료 기록을 가족과 공유 (care.py)
CONSENT_VERSION = "2026-11-16"   # 동의문을 바꾸면 올림 (다시 동의를 받아야 함)


def _norm(text):
    return re.sub(r"\s+", "", str(text or "")).lower()


def _names():
    """(검색 이름, 성분 목록) 전부: 성분 한국어·영문 이름 + 제품명."""
    out = [(ko, [key]) for key, (ko, *_rest) in INGREDIENTS.items()]
    out += [(en, [key]) for key, (_ko, en, *_rest) in INGREDIENTS.items()]
    return out + ALIASES


def _ingredient_label(key, aspirin_dose=None):
    ko, en, _atc, cls, sub, _src = INGREDIENTS[key]
    if key == "aspirin" and aspirin_dose == "pain":
        return f"{ko} ({en}) — 진통·해열 용량"
    tail = " · 용량 확인 필요" if key == "aspirin" and aspirin_dose is None else ""
    return f"{ko} ({en}) — {cls} · {PLAIN.get(cls, sub)}{tail}"   # 혈압약·당뇨약은 계열 ("혈압약 · 칼슘채널차단제")


def label(ingredients, text, aspirin_dose=None, category=None):
    """화면 표시. 성분이 없으면 종류와 함께 ("당뇨약 (이름 모름)", "메트포르민 (당뇨약 · 직접 입력)") 또는 글 그대로."""
    if not ingredients:
        if category in CATEGORIES:
            name = CATEGORIES[category]
            return f"{name} (이름 모름)" if _norm(text) == _norm(name) else f"{text} ({name} · 직접 입력)"
        return text
    if len(ingredients) == 1:
        return _ingredient_label(ingredients[0], aspirin_dose)
    kos = " + ".join(INGREDIENTS[k][0] for k in ingredients)
    ens = " + ".join(INGREDIENTS[k][1] for k in ingredients)
    classes = sorted({INGREDIENTS[k][3] for k in ingredients}, key=[ANTICOAGULANT, ANTIPLATELET, BP, DM].index)
    return f"{kos} ({ens}) — " + ", ".join(f"{c} · {PLAIN[c]}" if c in PLAIN else c for c in classes) + " · 복합제"


def is_bleeding(ingredients, aspirin_dose=None, category=None):
    """출혈 관련 약 (항응고제·항혈소판제). 진통·해열 용량 아스피린 '단독'만 빠짐. 저용량 아스피린 단독은 포함
    (사용자 결정 2026-11-16: 가족에게는 '복용 중'으로 보수적으로. NICE 머리 부상 기준의 예외는 부상 질문 단계에서 따로 씀)."""
    keys = [k for k in ingredients if k in INGREDIENTS]
    if keys == ["aspirin"] and aspirin_dose == "pain":
        return False
    if category == "thinner":   # 이름을 몰라도 '피를 묽게 하는 약'을 골랐으면 출혈 관련 약
        return True
    return any(INGREDIENTS[k][3] in (ANTICOAGULANT, ANTIPLATELET) for k in keys)


def search(query, limit=8):
    """고정 표에서 이름 찾기 (앞부분 일치 먼저, 그다음 포함). [{name, ingredients, label, askAspirinDose}]"""
    q = _norm(query)
    if not q:
        return []
    starts, contains, seen = [], [], set()
    for name, keys in _names():
        n = _norm(name)
        if q not in n:
            continue
        sig = (name, tuple(keys))
        if sig in seen:
            continue
        seen.add(sig)
        (starts if n.startswith(q) else contains).append((name, keys))
    out = []
    for name, keys in (starts + contains)[:limit]:
        out.append({"name": name, "ingredients": list(keys), "label": label(keys, name),
                    "askAspirinDose": keys == ["aspirin"]})
    return out


def examples(category):
    """종류를 고르면 보여 줄 대표 약 (search 와 같은 모양). 예시가 없는 종류는 []."""
    out = []
    for name in CATEGORY_EXAMPLES.get(category, []):
        keys = _resolve(name)
        out.append({"name": name, "ingredients": keys, "label": label(keys, name), "askAspirinDose": keys == ["aspirin"]})
    return out


def _category_of(text):
    """글이 종류 이름 그대로면 그 종류 ('혈압약' → bp). 예전 칩·직접 입력도 종류로 봄."""
    n = _norm(text)
    return next((k for k, v in CATEGORIES.items() if _norm(v) == n), None)


def _resolve(text):
    """입력한 글이 표의 이름과 정확히 같으면 그 성분 (예: '자렐토' → rivaroxaban)."""
    n = _norm(text)
    for name, keys in _names():
        if _norm(name) == n:
            return list(keys)
    return []


def clean_items(value):
    """None (안 건드림 / 미입력), [] (없음), 또는 [{text, ingredients, aspirinDose}] 로 정리.
    항목은 글(str) 또는 {text, ingredients?, aspirinDose?}. 성분이 없으면 이름으로 한 번 찾아 봄."""
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise AccountError(400, f"약은 {MAX_ITEMS}개까지 입력할 수 있어요.", "medications")
    items, seen = [], set()
    for raw in value:
        if isinstance(raw, str):
            raw = {"text": raw}
        if not isinstance(raw, dict):
            raise AccountError(400, "약 정보를 다시 입력해 주세요.", "medications")
        text = re.sub(r"\s+", " ", str(raw.get("text") or "")).strip()
        if not 1 <= len(text) <= TEXT_MAX:
            raise AccountError(400, f"약 이름은 1~{TEXT_MAX}자로 입력해 주세요.", "medications")
        keys = raw.get("ingredients")
        if keys is None:
            keys = _resolve(text)
        if not isinstance(keys, list) or not all(isinstance(k, str) and k in INGREDIENTS for k in keys) or len(set(keys)) != len(keys):
            raise AccountError(400, "약 성분을 다시 골라 주세요.", "medications")
        dose = raw.get("aspirinDose")
        if dose is not None and (dose not in ASPIRIN_DOSES or "aspirin" not in keys):
            raise AccountError(400, "아스피린 용량을 다시 골라 주세요.", "medications")
        if "aspirin" in keys and len(keys) > 1:
            dose = "low"   # 복합제의 아스피린은 저용량
        category = raw.get("category")
        if category is not None and category not in CATEGORIES:
            raise AccountError(400, "약 종류를 다시 골라 주세요.", "medications")
        if category is None:
            category = _category_of(text)
        sig = (_norm(text), tuple(keys), category)
        if sig in seen:
            continue
        seen.add(sig)
        items.append({"text": text, "ingredients": keys, "aspirinDose": dose, "category": category})
    return items


# ---- 동의 ----
def consent(conn, user_id, kind):
    """지금 유효한 동의: {'granted': bool, 'at': ms 또는 None, 'version'}. 기록이 없으면 동의 안 함."""
    row = conn.execute("""SELECT granted, at, version FROM health_consents WHERE user_id = ? AND kind = ?
                          ORDER BY id DESC LIMIT 1""", (user_id, kind)).fetchone()
    if not row:
        return {"granted": False, "at": None, "version": None}
    return {"granted": bool(row["granted"]), "at": int(row["at"] * 1000), "version": row["version"]}


def _record(conn, user_id, kind, granted, now):
    conn.execute("INSERT INTO health_consents (user_id, kind, granted, version, at) VALUES (?, ?, ?, ?, ?)",
                 (user_id, kind, int(granted), CONSENT_VERSION, now))


def set_consent(conn, user_id, kind, granted, now=None):
    """동의하거나 철회. 저장 동의를 철회하면 약 목록을 지우고 공유 동의도 함께 끝남 (개인정보 보호법 제37조).
    공유 동의는 저장 동의가 있어야 할 수 있음."""
    if kind not in CONSENT_KINDS or not isinstance(granted, bool):
        raise AccountError(400, "동의 항목을 확인해 주세요.")
    now = time.time() if now is None else now
    with db.transaction(conn):
        if kind == "share" and granted and not consent(conn, user_id, "store")["granted"]:
            raise AccountError(409, "약 정보 저장에 먼저 동의해 주세요.")
        if consent(conn, user_id, kind)["granted"] != granted:
            _record(conn, user_id, kind, granted, now)
        if kind == "store" and not granted:
            conn.execute("DELETE FROM user_medications WHERE user_id = ?", (user_id,))
            conn.execute("UPDATE users SET meds_entered_at = NULL WHERE id = ?", (user_id,))
            if consent(conn, user_id, "share")["granted"]:
                _record(conn, user_id, "share", False, now)


# ---- 저장·읽기 ----
def save_in_transaction(conn, user_id, items, now):
    """이미 열린 트랜잭션 안에서 내 약 목록을 통째로 바꿈. 약이 하나라도 있으면 저장 동의가 있어야 함.
    items: clean_items() 결과. None 은 '안 건드림'."""
    if items is None:
        return
    if items and not consent(conn, user_id, "store")["granted"]:
        raise AccountError(409, "약 정보를 저장하려면 먼저 동의해 주세요.", "medications")
    conn.execute("DELETE FROM user_medications WHERE user_id = ?", (user_id,))
    for i, it in enumerate(items):
        conn.execute("""INSERT INTO user_medications (user_id, pos, text, ingredients, aspirin_dose, category, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)""",
                     (user_id, i, it["text"], json.dumps(it["ingredients"]), it["aspirinDose"], it.get("category"), now))
    conn.execute("UPDATE users SET meds_entered_at = ? WHERE id = ?", (now, user_id))


def _rows(conn, user_id):
    return conn.execute("SELECT * FROM user_medications WHERE user_id = ? ORDER BY pos", (user_id,)).fetchall()


def _item(row):
    keys = [k for k in json.loads(row["ingredients"] or "[]") if k in INGREDIENTS]
    if not keys:
        keys = _resolve(row["text"])   # 예전에 옮겨 온 글('아스피린' 등)도 표의 이름과 같으면 분류
    dose = row["aspirin_dose"]
    category = row["category"] or _category_of(row["text"])   # 예전에 옮겨 온 '혈압약' 같은 글도 종류로
    return {"text": row["text"], "ingredients": keys, "aspirinDose": dose, "category": category,
            "label": label(keys, row["text"], dose, category), "bleeding": is_bleeding(keys, dose, category)}


def for_owner(conn, user):
    """본인에게만 보내는 약 목록. None = 아직 입력 안 함, [] = 없음."""
    if user["meds_entered_at"] is None:
        return None
    return [_item(r) for r in _rows(conn, user["id"])]


def has_bleeding(conn, user_id):
    return any(_item(r)["bleeding"] for r in _rows(conn, user_id))


def owner_consents(conn, user_id):
    return {k: consent(conn, user_id, k) for k in CONSENT_KINDS}


# ---- 사고 ----
def snapshot_in_transaction(conn, incident_id, user_ids):
    """새 사고가 생길 때 감지 대상자마다: 그때의 출혈 관련 약 여부와 그때 공유 동의 여부 (미리 한 동의만 인정)."""
    for uid in user_ids:
        conn.execute("""INSERT OR IGNORE INTO incident_med_snapshots (incident_id, user_id, bleeding, shared)
                        VALUES (?, ?, ?, ?)""",
                     (incident_id, uid, int(has_bleeding(conn, uid)), int(consent(conn, uid, "share")["granted"])))


def shared_lines(conn, incident_id, viewer_id):
    """보는 사람에게 보여 줄 수 있는 사고 대상자별 한 줄: {user_id: 'yes'|'no'}.
    본인 것은 언제나, 다른 사람 것은 사고 때 공유 동의가 있었고 지금도 철회하지 않았을 때만."""
    out = {}
    for r in conn.execute("SELECT user_id, bleeding, shared FROM incident_med_snapshots WHERE incident_id = ?",
                          (incident_id,)):
        mine = r["user_id"] == viewer_id
        if mine or (r["shared"] and consent(conn, r["user_id"], "share")["granted"]):
            out[r["user_id"]] = "yes" if r["bleeding"] else "no"
    return out


def forget_in_transaction(conn, user_id):
    """그룹을 나가거나 내보내질 때: 약 목록, 동의, 사고 기록의 약 한 줄을 모두 지움 (건강 정보와 함께)."""
    conn.execute("DELETE FROM user_medications WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM incident_med_snapshots WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM health_consents WHERE user_id = ?", (user_id,))
    conn.execute("UPDATE users SET meds_entered_at = NULL WHERE id = ?", (user_id,))
