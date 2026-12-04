/* ------------------------------------------------------------------
 * prevent.js — T-02 예방 탭 (8단계, 설계 9장, 서버 prevention.py)
 *
 * 계약은 그대로: window.FD_PREVENT.render(container) / destroy().
 * 실제 모드(로그인)에서 보여 주는 것 (사용자 결정 2026-11-23: 사용 조건이 분명한 자료만):
 *   1. 나의 점검: 미국 CDC STEADI 'Stay Independent' 12문항 (이 앱이 우리말로 옮김, 공식 한국어판 아님, 출처 표시).
 *      4점 이상이면 "의사와 이야기해 보세요". 답한 항목마다 정해진 안내. 결과는 본인만 봄
 *   2. 몸 기능 확인: CDC 30초 의자에서 일어서기 (나이·성별 기준) · 4단계 균형 검사. 앱이 시간을 재고 가족이 결과를 입력
 *      (카메라 판정 없음). 결과는 본인만 봄. 가족이 바로 옆에 있을 때만
 *   3. 운동: 질병관리청 노인 낙상 예방 운동(기초군·일반군) 누리집으로 연결 (공공누리 4유형: 바꾸지 않고 출처와 함께).
 *      위험 신호가 있으면 "운동 전에 의사와 상담"을 먼저. '오늘 운동했어요', 주 3회 목표, 지난달과 비교
 *   4. 가족 운동: 이번 주 운동한 날과 응원 (순위표 없음)
 *   5. 집 안 점검: 질병관리청 실내 환경 점검표(가정용) 21문항 (공공누리 1유형, 출처 표시)
 *   6. 생활 수칙
 * 테스트 모드는 예전 안내 목록만. 참고용이며 진단이 아님.
 * ------------------------------------------------------------------ */
(function () {
  // CDC STEADI Stay Independent (2023판) 12문항: 이 앱이 우리말로 옮김. [문장, 점수, 해당하면 보여 줄 안내]
  const SI = [
    ['지난 1년 동안 넘어진 적이 있어요.', 2, '넘어진 적이 있으면 다시 넘어지기 쉬워요. 다음 진료 때 꼭 말해 주세요.'],
    ['지팡이나 보행기를 쓰거나, 쓰라는 말을 들었어요.', 2, '보조기가 몸에 맞는지 물리치료사나 의사에게 확인해 보세요.'],
    ['걸을 때 가끔 휘청거려요.', 1, '균형 운동이 도움이 돼요. 아래 운동을 천천히 시작해 보세요.'],
    ['집에서 걸을 때 가구를 붙잡아요.', 1, '다니는 길에 잡을 손잡이를 다는 것을 생각해 보세요.'],
    ['넘어질까 걱정돼요.', 1, '걱정 때문에 덜 움직이면 다리 힘이 약해질 수 있어요. 안전한 운동부터 해 보세요.'],
    ['의자에서 일어날 때 손으로 짚고 밀어야 해요.', 1, '다리 근력 운동이 도움이 돼요.'],
    ['길가 턱(연석)에 올라서기 어려워요.', 1, '다리 근력과 균형 운동이 도움이 돼요.'],
    ['화장실에 급하게 가야 할 때가 자주 있어요.', 1, '밤에 화장실 가는 길을 밝게 하고, 의사와 상의해 보세요.'],
    ['발에 감각이 둔한 곳이 있어요.', 1, '발 감각이 둔하면 걸음이 불안해질 수 있어요. 의사와 상의해 보세요.'],
    ['먹는 약 때문에 가끔 어지럽거나 평소보다 피곤해요.', 1, '약 때문에 어지러울 수 있어요. 의사나 약사와 약을 검토해 보세요.'],
    ['잠자는 약이나 기분을 좋게 하는 약을 먹어요.', 1, '이런 약은 넘어질 위험을 높일 수 있어요. 의사나 약사와 상의해 보세요.'],
    ['자주 슬프거나 우울해요.', 1, '마음이 힘들면 의사와 이야기해 보세요. 도움을 받을 수 있어요.']
  ];
  // 질병관리청 실내 환경 점검표(가정용) 21문항: '예'가 안전. [구역, 항목]
  const HOME = [
    ['현관·계단', '현관에 잡을 수 있는 손잡이가 있어요'], ['현관·계단', '현관 통로에 걸려 넘어질 물건이 없어요'], ['현관·계단', '계단에 미끄럼 방지와 손잡이가 있어요'],
    ['거실', '다니는 길에 전선이나 전화선이 없어요'], ['거실', '통로에 쌓아 둔 물건이 없어요'], ['거실', '문턱이나 경사가 없어요'],
    ['주방', '바닥이 젖거나 미끄럽지 않아요'], ['주방', '높은 곳의 물건을 꺼낼 일이 적어요'],
    ['화장실', '변기 옆에 손잡이가 있어요'], ['화장실', '바닥에 미끄럼 방지 매트가 있어요'], ['화장실', '문 앞 깔개가 미끄러지지 않아요'],
    ['침실', '침대에 앉으면 발이 바닥에 닿아요'], ['침실', '침대 옆에 물건을 둘 탁자가 있어요'], ['침실', '일어날 때 잡을 손잡이가 있어요'],
    ['조명', '집 안이 밝아요'], ['조명', '침대에서 손을 뻗어 켤 수 있는 등(또는 야간등)이 있어요'], ['조명', '현관·계단에 저절로 켜지는 등이 있어요'],
    ['옷·신발·안경', '바닥에 끌리는 긴 옷을 입지 않아요'], ['옷·신발·안경', '끈이 없고 잘 맞는 미끄럼 방지 신발을 신어요'],
    ['옷·신발·안경', '집 안에서 미끄럼 방지 양말이나 실내화를 신어요'], ['옷·신발·안경', '안경이 잘 맞고 깨끗해요']
  ];
  const BAL = ['두 발을 나란히 붙이고 서기', '한 발의 안쪽 가운데를 다른 발 엄지발가락에 붙이고 서기 (반 일렬)', '한 발을 다른 발 바로 앞에 일렬로 놓고 서기', '한 발로 서기 (편한 발 하나로)'];
  const OL_LEVEL = { low: '위험 낮음', caution: '주의', high: '위험 높음' };   // 질병관리청: 30초 이상 / 10~30초 / 10초 미만
  const OL_TRIALS = [['right', 0, '오른발로 서기 1번째'], ['left', 0, '왼발로 서기 1번째'], ['right', 1, '오른발로 서기 2번째'], ['left', 1, '왼발로 서기 2번째']];
  /* 동작 그림: 시연 카메라 화면(demo.js)과 같은 그림체로 앱이 직접 그린 그림 (사진·저작권 자료 없음, 2026-12-04 사용자 요청).
     색: 피부 #e2bb9c, 흰머리 #c9c6c0, 웃옷 #5d6f8f, 바지 #3f4d63, 신발 #2b2f36. 발 그림은 위에서 본 모습이고 위쪽이 앞이에요 */
  const C = { skin: '#e2bb9c', hair: '#c9c6c0', shirt: '#5d6f8f', sleeve: '#55688a', pants: '#3f4d63', shoe: '#2b2f36', wood: '#a7774f' };
  const svgBox = (vb, label, body) => `<svg class="pv-pic pv-pic--scene" viewBox="${vb}" role="img" aria-label="${label}" xmlns="http://www.w3.org/2000/svg">${body}</svg>`;
  // 방 배경: 벽·바닥·걸레받이·빛 (id 는 그림마다 달라야 하므로 접두어)
  const room = (k, w, h, floorY) => `<defs>
      <linearGradient id="${k}w" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ece6dc"/><stop offset="1" stop-color="#d8d0c4"/></linearGradient>
      <linearGradient id="${k}f" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#c49a72"/><stop offset="1" stop-color="#94704f"/></linearGradient>
      <radialGradient id="${k}l" cx=".3" cy=".2" r=".9"><stop offset="0" stop-color="#fff" stop-opacity=".35"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>
    <rect width="${w}" height="${h}" fill="url(#${k}w)"/><rect y="${floorY}" width="${w}" height="${h - floorY}" fill="url(#${k}f)"/>
    ${Array.from({ length: 6 }, (_, i) => `<line x1="${i * w / 5}" y1="${floorY}" x2="${i * w / 5 - 30}" y2="${h}" stroke="#000" stroke-opacity=".07"/>`).join('')}
    <rect y="${floorY - 4}" width="${w}" height="5" fill="#f3eee6"/>`;
  const light = (k, w, h) => `<rect width="${w}" height="${h}" fill="url(#${k}l)"/>`;
  const shadow = (cx, cy, rx) => `<ellipse cx="${cx}" cy="${cy}" rx="${rx}" ry="${rx / 6}" fill="#000" opacity=".18"/>`;
  const headG = (x, y) => `<circle cx="${x}" cy="${y}" r="11" fill="${C.skin}"/><path d="M${x - 11} ${y - 3} q11 -14 22 0 q-2 -9 -11 -10 q-9 1 -11 10z" fill="${C.hair}"/>`;
  const label = (x, y, t) => `<g><rect x="${x - t.length * 6 - 8}" y="${y - 13}" width="${t.length * 12 + 16}" height="19" rx="9.5" fill="#fff" opacity=".9"/><text x="${x}" y="${y + 1}" font-size="12" font-weight="700" text-anchor="middle" fill="#2c3b41">${t}</text></g>`;
  // 옆에서 본 나무 의자 (x: 앞쪽 다리, 사람은 오른쪽을 봄)
  const chairSide = (x, y) => `<g><rect x="${x - 44}" y="${y - 58}" width="7" height="62" rx="3" fill="#7c5536"/><rect x="${x - 46}" y="${y}" width="50" height="8" rx="3" fill="${C.wood}"/>
    <rect x="${x - 42}" y="${y + 8}" width="5" height="40" fill="#7c5536"/><rect x="${x - 4}" y="${y + 8}" width="5" height="40" fill="#7c5536"/></g>`;
  // 앉은 사람 (의자 위, 팔을 가슴에 엇갈려 모음)
  const sitting = (x, y) => `<g>${shadow(x - 6, y + 50, 30)}
    <rect x="${x - 34}" y="${y - 50}" width="26" height="46" rx="11" fill="${C.shirt}"/>${headG(x - 21, y - 62)}
    <rect x="${x - 30}" y="${y - 8}" width="40" height="13" rx="6" fill="${C.pants}"/><rect x="${x + 2}" y="${y - 2}" width="11" height="48" rx="5" fill="${C.pants}"/>
    <rect x="${x - 2}" y="${y + 44}" width="20" height="8" rx="4" fill="${C.shoe}"/>
    <rect x="${x - 38}" y="${y - 36}" width="32" height="8" rx="4" fill="${C.sleeve}" transform="rotate(-18 ${x - 22} ${y - 32})"/>
    <rect x="${x - 38}" y="${y - 34}" width="32" height="8" rx="4" fill="#4c5d7c" transform="rotate(18 ${x - 22} ${y - 30})"/></g>`;
  // 선 사람 (앞에서 본 모습). arms: 'cross' 가슴에 모음, 'out' 양옆으로 벌림. lift: 'left'|'right' 그 발을 듦
  const standing = (x, floor, arms, lift) => {
    const hip = floor - 62, lh = lift === 'left' ? 20 : 0, rh = lift === 'right' ? 20 : 0;
    const leg = (dx, up) => up
      ? `<rect x="${x + dx}" y="${hip}" width="11" height="${58 - up}" rx="5" fill="${C.pants}"/><rect x="${x + dx - 2}" y="${floor - 8 - up}" width="15" height="9" rx="4" fill="${C.shoe}"/>`
      : `<rect x="${x + dx}" y="${hip}" width="11" height="58" rx="5" fill="${C.pants}"/><rect x="${x + dx - 2}" y="${floor - 8}" width="15" height="9" rx="4" fill="${C.shoe}"/>`;
    const armsSvg = arms === 'out'
      ? `<rect x="${x - 52}" y="${hip - 50}" width="42" height="9" rx="4.5" fill="${C.sleeve}"/><rect x="${x + 10}" y="${hip - 50}" width="42" height="9" rx="4.5" fill="${C.sleeve}"/><circle cx="${x - 53}" cy="${hip - 45.5}" r="5" fill="${C.skin}"/><circle cx="${x + 53}" cy="${hip - 45.5}" r="5" fill="${C.skin}"/>`
      : `<rect x="${x - 15}" y="${hip - 40}" width="30" height="8" rx="4" fill="${C.sleeve}" transform="rotate(-16 ${x} ${hip - 36})"/><rect x="${x - 15}" y="${hip - 38}" width="30" height="8" rx="4" fill="#4c5d7c" transform="rotate(16 ${x} ${hip - 34})"/>`;
    return `<g>${shadow(x, floor + 1, 24)}${leg(-12, lh)}${leg(1, rh)}<rect x="${x - 15}" y="${hip - 56}" width="30" height="60" rx="12" fill="${C.shirt}"/>${headG(x, hip - 68)}${armsSvg}</g>`;
  };
  const CHAIR_PIC = svgBox('0 0 320 190', '팔을 가슴에 모으고 의자에 앉았다가 완전히 일어서는 모습',
    room('pc', 320, 190, 148) + chairSide(86, 104) + sitting(88, 104)
    + `<path d="M150 96 h22 m-8 -8 l8 8 l-8 8" fill="none" stroke="#2c3b41" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" opacity=".7"/>`
    + chairSide(262, 104) + standing(252, 152, 'cross') + light('pc', 320, 190) + label(70, 178, '1. 앉기') + label(250, 178, '2. 완전히 서기'));
  // 위에서 본 신발 한 짝 (x, y: 가운데). ghost: 든 발(흐리게)
  const shoe = (x, y, ghost) => `<g${ghost ? ' opacity=".35"' : ''}>${ghost ? '' : `<ellipse cx="${x + 3}" cy="${y + 4}" rx="13" ry="29" fill="#000" opacity=".15"/>`}
    <rect x="${x - 12}" y="${y - 28}" width="24" height="56" rx="12" fill="${C.shoe}"/><rect x="${x - 8}" y="${y - 20}" width="16" height="30" rx="8" fill="#4a5260"/>
    <path d="M${x - 5} ${y - 12} h10 M${x - 5} ${y - 6} h10 M${x - 5} ${y} h10" stroke="#c9ced6" stroke-width="1.6" stroke-linecap="round"/>
    <rect x="${x - 12}" y="${y + 14}" width="24" height="14" rx="7" fill="#20242a"/></g>`;
  const floorTop = k => `<defs><linearGradient id="${k}f" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#c9a27a"/><stop offset="1" stop-color="#a27a56"/></linearGradient></defs>
    <rect width="200" height="150" fill="url(#${k}f)"/>${[0, 1, 2, 3, 4].map(i => `<line x1="${i * 44 + 14}" y1="0" x2="${i * 44 + 14}" y2="150" stroke="#000" stroke-opacity=".08" stroke-width="2"/>`).join('')}
    <g><rect x="8" y="8" width="44" height="20" rx="10" fill="#fff" opacity=".9"/><text x="30" y="22" font-size="12" font-weight="700" text-anchor="middle" fill="#2c3b41">↑ 앞</text></g>`;
  const BAL_PIC = [
    svgBox('0 0 200 150', '두 발을 나란히 붙인 모습', floorTop('pb1') + shoe(87, 80) + shoe(113, 80)),
    svgBox('0 0 200 150', '한 발의 안쪽 가운데가 다른 발 엄지발가락 옆에 오도록 반쯤 앞에 둔 모습', floorTop('pb2') + shoe(88, 96) + shoe(113, 62)),
    svgBox('0 0 200 150', '한 발 뒤꿈치를 다른 발 발끝에 붙여 일렬로 둔 모습', floorTop('pb3') + shoe(100, 108) + shoe(100, 50)),
    svgBox('0 0 200 150', '한 발로 서고 다른 발은 바닥에서 든 모습', floorTop('pb4') + shoe(88, 80) + shoe(118, 74, true) + label(150, 132, '들기')),
  ];
  const ONELEG_PIC = svgBox('0 0 240 200', '두 팔을 양옆으로 벌리고 한 발을 바닥에서 15cm쯤 든 모습',
    room('po', 240, 200, 160) + `<g opacity=".9"><rect x="186" y="96" width="7" height="66" rx="3" fill="#7c5536"/><rect x="176" y="118" width="46" height="8" rx="3" fill="${C.wood}"/><rect x="214" y="126" width="5" height="36" fill="#7c5536"/></g>`
    + standing(110, 164, 'out', 'right')
    + `<path d="M138 144 v20 M133 144 h10 M133 164 h10" stroke="#2c3b41" stroke-width="2" opacity=".75"/>` + label(178, 158, '15cm')
    + light('po', 240, 200) + label(110, 190, '선 발은 움직이지 않아요'));
  const flow = (p, main, foot) => `<div class="pv-flow">${p === null ? '' : `<div class="pv-prog" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(p * 100)}"><b style="width:${Math.round(p * 100)}%"></b></div>`}
    <div class="pv-flow__main">${main}</div><div class="pv-flow__foot">${foot}</div></div>`;
  const sec = v => `${Number.isInteger(v) ? v : v.toFixed(1)}초`;
  const KDCA_BASIC = 'https://www.kdca.go.kr/bbs/kdca/47/218710/artclView.do';
  const KDCA_NEWS = 'https://www.kdca.go.kr/bbs/kdca/42/214925/artclView.do';
  // 질병관리청 운동 영상 (유튜브, 평택·송탄보건소 채널에 올라온 같은 영상, 2026-11-23 oEmbed로 확인).
  // 썸네일은 유튜브가 주는 그림을 그대로 보여 주고 누르면 원래 영상으로 가요 (영상·그림을 바꾸지 않음, 공공누리 4유형)
  /* 운동 영상: 공식 기관 유튜브 채널만 (영상 id·채널은 YouTube oEmbed로 확인, 2026-12-03). 링크와 썸네일만 보여 줌.
     prog: basic(기초군) | general(일반군) | all. cat: VCAT 키 */
  const VCAT = { all: '전체', strength: '근력', balance: '균형', stretch: '스트레칭', seated: '앉아서', full: '전신' };
  const VIDEOS = [
    { prog: 'basic', cat: 'full', id: 'v_bqrY0hSnk', title: '기초군 운동 (질병관리청)', sub: '운동 전 체력 점검에서 기초군인 분 · 근력·유연성·균형', src: '질병관리청' },
    { prog: 'general', cat: 'full', id: '9eXc8n13uEc', title: '일반군 운동 (질병관리청)', sub: '운동 전 체력 점검에서 일반군인 분', src: '질병관리청' },
    { prog: 'all', cat: 'full', id: 'pCyT7MWC_H4', title: '노인 낙상예방 운동 모두 따라하기', sub: '균형·근력 운동을 처음부터 끝까지', src: '국민건강보험공단', min: 11 },
    { prog: 'basic', cat: 'stretch', id: 'q8VS3UaFNd0', title: '슬기로운 낙상예방 운동법', sub: '누워서, 앉아서 하는 10분 운동', src: '국민건강보험공단·대한물리치료사협회', min: 11 },
    { prog: 'basic', cat: 'seated', id: 'DTU72r3ygDE', title: '힘뇌체조 앉아서 따라하기', sub: '걷기 힘든 분도 의자에 앉아서', src: '국민건강보험공단', min: 13 },
    { prog: 'all', cat: 'strength', id: 'Im424xQINWw', title: '낙상예방을 위한 근력운동', sub: '다리 힘 기르기', src: '경기도 통합건강증진사업지원단', min: 7 },
    { prog: 'general', cat: 'strength', id: 'ABAcp563EaY', title: '서서 하는 하체 튼튼 근력운동', sub: '의자를 잡고 서서 해요', src: '강서구보건소', min: 6 },
    { prog: 'general', cat: 'balance', id: '1rPttw9z-DU', title: '낙상 예방을 위한 균형운동', sub: '재활의학과·노인병내과 교수가 만든 운동', src: '분당서울대학교병원', min: 10 },
    { prog: 'general', cat: 'full', id: 'wb21cGyMvFM', title: '낙상 예방 운동 프로그램', sub: '근력·균형·유연성 함께', src: '국민체력100 (국민체육진흥공단)', min: 16 },
    { prog: 'general', cat: 'full', id: 'aS38qAJlrK0', title: '겨울철 낙상 예방 운동 1', sub: '온라인 체력증진교실 2주차', src: '국민체력100 (국민체육진흥공단)', min: 11 },
    { prog: 'general', cat: 'full', id: 'EI3imZYTFj4', title: '겨울철 낙상 예방 운동 2', sub: '온라인 체력증진교실 3주차', src: '국민체력100 (국민체육진흥공단)', min: 11 },
    { prog: 'all', cat: 'full', id: 'zu8THeadb2Y', title: '노래와 함께하는 낙상예방체조', sub: '준비운동 뒤 노래에 맞춰 체조', src: '보훈재활체육센터', min: 22 },
  ];
  const VIDEO_FIRST = 2;   // 예방 탭에 보이는 대표 영상 수 (나머지는 운동 영상 페이지, 2026-12-03 사용자 요청)
  const PROGRAM = { basic: '기초군 운동', general: '일반군 운동', other: '다른 운동' };
  const RULES = ['앉았다가 일어날 때는 천천히 일어나요.', '집 안에서도 미끄럽지 않은 신발이나 양말을 신어요.', '자주 쓰는 물건은 손이 닿는 곳에 둬요.',
    '어지러운 약을 먹고 있다면 의사나 약사와 상의해요.', '시력을 정기적으로 확인해요.'];
  let host = null;
  let calOpen = false;   // 운동 기록의 이번 달 달력 펼침
  let warnOpen = false;  // '의사와 상담하세요' 이유 펼침
  let vidCat = 'all';   // 운동 영상 페이지의 종류

  const FD = () => window.FD;
  const live = () => FD().MODE === 'live' && FD().Store.Sel.me();
  const esc = s => FD().UI.esc(s);
  const ic = n => FD().UI.ic(n);
  const pad = n => String(n).padStart(2, '0');
  const isoDay = t => { const d = new Date(t); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
  function isoWeek(t) {
    const d = new Date(t); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + 3 - ((d.getDay() + 6) % 7));
    const w1 = new Date(d.getFullYear(), 0, 4);
    const n = 1 + Math.round(((d - w1) / 86400000 - 3 + ((w1.getDay() + 6) % 7)) / 7);
    return `${d.getFullYear()}-W${pad(n)}`;
  }
  const latest = kind => (FD().Store.state.prevention || { entries: [] }).entries.find(e => e.kind === kind);

  /* 생활 수칙: 아이콘 타일 */
  const RULE_IC = ['couch', 'shoe-prints', 'hand', 'pills', 'glasses'];
  const rulesHtml = () => `<section class="pv-rules" aria-labelledby="pv-rules-h"><h2 class="pv-section-title" id="pv-rules-h">생활 수칙</h2>
    <div class="pv-rules__grid">${RULES.map((t, i) => `<div class="pv-rule"><span class="pv-rule__ic">${ic(RULE_IC[i] || 'circle-check')}</span><p>${esc(t)}</p></div>`).join('')}</div></section>`;
  const cardHead = (icon, title, meta) => `<div class="pv-card__head"><span class="pv-card__ic">${ic(icon)}</span><div><h2 class="pv-card__title">${title}</h2>${meta ? `<p class="pv-card__meta">${meta}</p>` : ''}</div></div>`;

  function staticHtml() {
    return '<header class="tab-head"><div><h1 class="page-title">예방</h1><p class="page-sub">넘어지는 일은 집 안에서 많이 일어나요. 할 수 있는 것부터 하나씩 살펴보세요.</p></div></header>'
      + '<section id="prevent-module" aria-label="예방"><div class="page page--tight">'
      + `<section class="pv-card">${cardHead('house', '집 안 점검', '넘어지기 쉬운 곳부터')}<ul class="pv-checks">${HOME.slice(0, 5).map(h => `<li>${ic('circle-check')}<span>${esc(h[1])}.</span></li>`).join('')}</ul></section>`
      + rulesHtml() + '</div></section>';
  }

  /* 운동 전에 의사와 먼저 상의할 신호: 점검 4점 이상, 의자 일어서기 평균 아래, 일렬 서기 10초 못 버팀, 12개월 2번 이상 넘어짐 */
  /* 운동 전에 의사와 상담할 이유: 점수가 낮은 결과나 지난 12개월 낙상이 있을 때만 (2026-12-03 사용자 요청: 낙상 1번부터).
     [제목, 설명] 목록 */
  /* 맞는 운동(기초군·일반군)이 먼저, 그다음 누구나, 그다음 나머지 (같으면 목록 순서) */
  function sortedVideos(prog, list) {
    const rank = v => (!prog ? 0 : v.prog === prog ? 0 : v.prog === 'all' ? 1 : 2);
    return list.map((v, i) => [v, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(x => x[0]);
  }
  function videoCard(v, prog) {
    return `<a class="pv-video" href="https://www.youtube.com/watch?v=${v.id}" target="_blank" rel="noopener" aria-label="${esc(v.title)} 영상 보기 (${esc(v.src)})">
        <span class="pv-video__thumb"><img src="https://i.ytimg.com/vi/${v.id}/hqdefault.jpg" alt="" loading="lazy" onerror="this.parentNode.classList.add('is-broken')"><i class="pv-video__play">${ic('play')}</i>${v.min ? `<em class="pv-video__len">${v.min}분</em>` : ''}</span>
        <span class="pv-video__text"><b>${esc(v.title)}</b>${prog && v.prog === prog ? ' <em class="pv-video__tag">추천</em>' : ''}<small class="pv-video__sub">${esc(v.sub)}</small><small class="pv-video__src">${esc(v.src)} · ${VCAT[v.cat]}</small></span></a>`;
  }
  /* 예방 탭 카드: 대표 영상만 + 모두 보기 */
  function videosHtml(prog) {
    const top = sortedVideos(prog, VIDEOS).slice(0, VIDEO_FIRST);
    return `<div class="pv-videos">${top.map(v => videoCard(v, prog)).join('')}</div>
        <button class="btn btn--soft btn--block pv-vmore" data-action="pv.videos" aria-label="운동 영상 ${VIDEOS.length}개 모두 보기">더보기 ${ic('chevron-right')}</button>`;
  }
  /* 운동 영상 페이지 (#/prevent/videos): 종류 칩 + 전체 영상 */
  function videosPage() {
    const UI = FD().UI;
    const prog = live() ? suggestedProgram() : null;
    const cats = Object.keys(VCAT).filter(k => k === 'all' || VIDEOS.some(v => v.cat === k));
    const list = sortedVideos(prog, VIDEOS.filter(v => vidCat === 'all' || v.cat === vidCat));
    return `${UI.subHeader('운동 영상')}<div class="page page--tight" id="pv-videos-page">
      <p class="pv-sub" style="margin-top:4px">${prog ? `몸 기능 확인 결과 <b>${PROGRAM[prog]}</b>이 적합해요.<br>내 몸에 맞는 영상이 먼저 추천돼요.` : '몸 기능 확인을 하면 맞는 운동을 알려 드려요.'}</p>
      <div class="chip-row pv-vcats" role="group" aria-label="운동 종류">${cats.map(k => `<button class="chip${vidCat === k ? ' is-on' : ''}" data-action="pv.vcat" data-v="${k}" aria-pressed="${vidCat === k}">${VCAT[k]}${k === 'all' ? '' : ` ${VIDEOS.filter(v => v.cat === k).length}`}</button>`).join('')}</div>
      <div class="pv-videos">${list.map(v => videoCard(v, prog)).join('')}</div>
      <p class="pv-vnote">${ic('circle-info')} 질병관리청·국민건강보험공단 등 공식 기관의 유튜브 영상이에요. 앱은 링크만 보여 주고 영상을 저장하지 않아요.
        어지럽거나 아프면 바로 멈추고, 처음에는 가족이 옆에 있을 때 해 보세요.</p>
    </div>`;
  }
  function caution(me) {
    const reasons = [];
    const si = latest('stay_independent'); if (si && si.flag) reasons.push([`나의 점검 ${si.score}점`, '4점 이상이면 넘어질 위험이 있어요']);
    const ch = latest('chair_stand'); if (ch && ch.flag) reasons.push([`30초 의자에서 일어서기 ${ch.data.count}번`, '나이 평균보다 적어요']);
    const ba = latest('balance'); if (ba && ba.flag) reasons.push([`균형 검사 ${ba.data.stage}단계까지`, '일렬로 서서 10초를 버티기 어려워요']);
    const ol = latest('one_leg'); if (ol && ol.data.level === 'high') reasons.push([`한 발 서기 평균 ${sec(ol.data.avg)}`, '10초가 안 되면 넘어질 위험이 높아요']);
    if (FD().Record) {
      const t = FD().Store.now();
      const n = FD().Record.incidentsOf(me.id).filter(x => t - x.detectedAt <= 365 * 86400000).length
        + (FD().Store.state.manualFalls || []).filter(m => m.subjectId === me.id && m.kind === 'fall' && t - new Date(m.date).getTime() <= 365 * 86400000).length;
      if (n >= 1) reasons.push([`지난 12개월 ${n}번 넘어짐`, '넘어진 적이 있으면 다시 넘어지기 쉬워요']);
    }
    return reasons;
  }
  function suggestedProgram() {
    // 질병관리청 운동 전 점검: 의자 9번 이하 또는 한 발 서기(양발 2번씩 평균) 10초 미만이면 기초군.
    // 한 발 서기를 아직 안 했으면 균형 검사 4단계(한 발 10초)로 대신 봐요.
    const ch = latest('chair_stand'), ol = latest('one_leg'), ba = latest('balance');
    const legLow = ol ? ol.data.avg < 10 : (ba ? ba.data.stage < 4 : false);
    if ((ch && ch.data.count < 10) || legLow) return 'basic';
    return ch || ol || ba ? 'general' : null;
  }

  function liveHtml() {
    const S = FD().Store; const Sel = S.Sel; const me = Sel.me(); const UI = FD().UI;
    const pv = S.state.prevention || { entries: [], exercise: [], cheers: [] };
    const now = S.now(); const today = isoDay(now); const week = isoWeek(now);
    const si = latest('stay_independent'); const ch = latest('chair_stand'); const ba = latest('balance'); const home = latest('home_check');
    const ol = latest('one_leg');
    const mine = pv.exercise.filter(x => x.userId === me.id);
    const days = list => new Set(list.map(x => x.day));
    const thisWeek = days(mine.filter(x => isoWeek(new Date(x.day + 'T12:00').getTime()) === week)).size;
    const month = today.slice(0, 7);
    const prevMonth = (() => { const d = new Date(now); d.setDate(1); d.setMonth(d.getMonth() - 1); return isoDay(d.getTime()).slice(0, 7); })();
    const thisMonthN = days(mine.filter(x => x.day.startsWith(month))).size;
    const lastMonthN = days(mine.filter(x => x.day.startsWith(prevMonth))).size;
    const warn = caution(me);
    const prog = suggestedProgram();
    const family = Sel.people(me.groupId).filter(p => p.id !== me.id);
    const cheersForMe = pv.cheers.filter(c => c.to === me.id && c.week === week).map(c => Sel.person(c.from)).filter(Boolean);
    const card = (id, icon, title, meta, body) => `<section class="pv-card" id="pv-${id}">${cardHead(icon, title, meta)}${body}</section>`;
    const measureRow = (icon, title, status, action) => `<div class="pv-row"><span class="pv-row__ic">${ic(icon)}</span><div class="pv-row__main"><b>${title}</b><div class="pv-row__st">${status}</div></div>
      <button class="btn btn--soft btn--sm" data-action="${action}">시작</button></div>`;
    const none = '<span class="pv-none">아직 안 했어요</span>';
    // 운동 기록 (해빗 트래커): 이번 주 7일, 연속 목표 달성 주, 이번 달 달력. 날짜를 누르면 그날 한 운동을 고름
    const doneDays = days(mine);
    const dayOf = off => { const d = new Date(now); d.setHours(12, 0, 0, 0); d.setDate(d.getDate() + off); return d; };
    const monday = -((new Date(now).getDay() + 6) % 7);
    const editable = iso => iso <= today && (new Date(today + 'T12:00') - new Date(iso + 'T12:00')) / 86400000 <= 7;
    const WD = ['월', '화', '수', '목', '금', '토', '일'];
    const weekHtml = WD.map((w, i) => {
      const d = dayOf(monday + i); const iso = isoDay(d.getTime());
      const cls = `${doneDays.has(iso) ? ' is-done' : ''}${iso === today ? ' is-today' : ''}${editable(iso) ? '' : ' is-locked'}`;
      return `<button class="pv-day${cls}" data-action="pv.day" data-day="${iso}" ${editable(iso) ? '' : 'aria-disabled="true"'} aria-label="${d.getMonth() + 1}월 ${d.getDate()}일 ${w}요일${doneDays.has(iso) ? ' 운동함' : ''}">
        <span class="pv-day__w">${w}</span><span class="pv-day__c">${doneDays.has(iso) ? ic('check') : d.getDate()}</span></button>`;
    }).join('');
    let streak = 0;   // 목표(주 3일)를 채운 주가 몇 주 연속인지 (이번 주는 채웠을 때만 셈)
    for (let k = thisWeek >= 3 ? 0 : 1; k < 18; k++) {
      const wk = isoWeek(dayOf(monday - 7 * k).getTime());
      if (days(mine.filter(x => isoWeek(new Date(x.day + 'T12:00').getTime()) === wk)).size >= 3) streak += 1; else break;
    }
    const calHtml = () => {
      const first = new Date(now); first.setDate(1); first.setHours(12, 0, 0, 0);
      const lead = (first.getDay() + 6) % 7;
      const last = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
      const cells = Array.from({ length: lead }, () => '<span></span>').concat(Array.from({ length: last }, (_, i) => {
        const iso = `${month}-${pad(i + 1)}`;
        return `<button class="pv-cal__d${doneDays.has(iso) ? ' is-done' : ''}${iso === today ? ' is-today' : ''}${iso > today ? ' is-future' : ''}" data-action="pv.day" data-day="${iso}" ${editable(iso) ? '' : 'aria-disabled="true"'}>${i + 1}</button>`;
      }));
      return `<div class="pv-cal"><p class="pv-cal__t">${first.getMonth() + 1}월</p><div class="pv-cal__grid">${WD.map(w => `<span class="pv-cal__w">${w}</span>`).join('')}${cells.join('')}</div>
        <p class="pv-cal__note">${ic('circle-info')} 오늘부터 7일 전까지는 날짜를 눌러 기록을 고칠 수 있어요.</p></div>`;
    };
    const tracker = `<section class="pv-track" id="pv-track" aria-label="운동 기록">
        <div class="pv-track__head"><div><p class="pv-track__l">운동 기록</p><p class="pv-track__big">${thisWeek >= 3   // 목표를 넘기면 '4 / 3' 대신 한 날수와 '목표 달성' (2026-12-03 사용자 요청)
          ? `이번 주 <b>${thisWeek}</b>일 <span class="pv-track__goal">${ic('circle-check')} 목표 3일 달성${thisWeek > 3 ? ` · 목표보다 ${thisWeek - 3}일 더` : ''}</span>`
          : `이번 주 <b>${thisWeek}</b> / 3일`}</p></div>
          ${streak ? `<span class="pv-streak">${ic('activity')} ${streak}주 연속 목표 달성</span>` : `<span class="pv-streak is-off">주 3일이 목표예요</span>`}</div>
        <div class="pv-week">${weekHtml}</div>
        <div class="pv-bar"><b style="width:${Math.min(100, Math.round(thisWeek / 3 * 100))}%"></b></div>
        <div class="pv-track__sub"><span>이번 달 ${thisMonthN}일 · 지난달 ${lastMonthN}일</span><button class="link-btn" data-action="pv.cal" aria-expanded="${calOpen}">${calOpen ? '달력 접기' : '달력 보기'}</button></div>
        ${calOpen ? calHtml() : ''}
        ${cheersForMe.length ? `<p class="pv-cheer">${ic('heart')} ${cheersForMe.map(p => esc(p.name)).join(', ')}님이 이번 주 운동을 응원했어요</p>` : ''}
        <p class="label" style="margin-top:16px">오늘 운동했어요</p>
        <div class="chip-row">${Object.keys(PROGRAM).map(k => `<button class="chip${mine.some(x => x.day === today && x.program === k) ? ' is-on' : ''}" data-action="pv.done" data-v="${k}">${PROGRAM[k]}</button>`).join('')}</div>
      </section>`;
    return `<header class="tab-head"><div><h1 class="page-title">예방</h1><p class="page-sub">할 수 있는 것부터 하나씩 해 보세요. 참고용이며 진단이 아니에요.</p></div></header>
      <section id="prevent-module" aria-label="예방"><div class="page page--tight">
      ${tracker}
      ${warn.length ? `<section class="pv-warn${warnOpen ? ' is-open' : ''}" id="pv-warn">
        <button class="pv-warn__head" data-action="pv.warn" aria-expanded="${warnOpen}" aria-controls="pv-warn-body">
          <span class="pv-warn__ic">${ic('user-doctor')}</span><b>운동을 시작하기 전에 의사와 상담하세요</b>${ic(warnOpen ? 'chevron-up' : 'chevron-down')}</button>
        ${warnOpen ? `<div class="pv-warn__body" id="pv-warn-body">
          <p class="pv-warn__lead">이런 결과가 있어요</p>
          <ul class="pv-warn__list">${warn.map(r => `<li><b>${esc(r[0])}</b><span>${esc(r[1])}</span></li>`).join('')}</ul>
          <p class="pv-warn__foot">이 결과를 보여 드리고 어떤 운동이 안전한지 물어보세요. 진료용 기록을 함께 가져가면 좋아요.</p></div>` : ''}
      </section>` : ''}

      ${card('exercise', 'dumbbell', '운동 영상', '질병관리청·건강보험공단 등 공식 기관 영상', `${prog ? `<p class="pv-sub">몸 기능 확인 결과 <b>${PROGRAM[prog]}</b>이 적합해요.<br>내 몸에 맞는 영상이 먼저 추천돼요.</p>` : '<p class="pv-sub">몸 기능 확인을 하면 맞는 운동을 알려 드려요.</p>'}
        ${videosHtml(prog)}
`)}

      ${family.length ? card('family', 'users', '가족 운동', '순위는 매기지 않아요 · 운동한 날만 가족이 봐요', `<ul class="pv-family">${family.map(p => {
          const n = days(pv.exercise.filter(x => x.userId === p.id && isoWeek(new Date(x.day + 'T12:00').getTime()) === week)).size;
          const cheered = pv.cheers.some(c => c.to === p.id && c.from === me.id && c.week === week);
          return `<li>${UI.avatar(p, 'sm')}<span class="pv-family__n">${esc(p.name)} · 이번 주 ${n}일</span>${n ? `<button class="btn btn--soft btn--sm" data-action="pv.cheer" data-id="${esc(p.id)}" ${cheered ? 'disabled' : ''}>${cheered ? '응원했어요' : '응원하기'}</button>` : ''}</li>`;
        }).join('')}</ul>`) : ''}

      ${card('measure', 'heart-pulse', '몸 기능 확인', '몇 달에 한 번 · 미국 CDC·질병관리청 방법 · 결과는 나만 봐요', `<p class="pv-sub">가족이 바로 옆에 있을 때만 해 주세요. 바퀴 없는 튼튼한 의자를 벽에 붙여 두고, 어지럽거나 아프면 바로 멈춰요.</p>
        <div class="pv-rows">
        ${measureRow('couch', '30초 의자에서 일어서기', ch ? `${ch.data.count}번 · ${UI.dateTime(ch.at)}${ch.data.below === true ? ' · <span class="pv-low">나이 평균보다 적어요</span>' : ch.data.below === false ? ' · 나이 평균 이상' : ''}` : none, 'pv.chair')}
        ${measureRow('scale-balanced', '균형 검사 (4단계)', ba ? `${ba.data.stage}단계까지 10초 · ${UI.dateTime(ba.at)}${ba.flag ? ' · <span class="pv-low">일렬로 서기가 어려워요</span>' : ''}${ba.data.times ? `<br><small>${balanceLine(ba.data.times)}</small>` : ''}` : none, 'pv.balance')}
        <div id="pv-oneleg">${measureRow('person-walking', '한 발 서기 (양발 2번씩)', ol ? `평균 ${sec(ol.data.avg)} · ${UI.dateTime(ol.at)} · ${ol.data.level === 'low' ? OL_LEVEL.low : `<span class="pv-low">${OL_LEVEL[ol.data.level]}</span>`}<br><small>오른발 ${ol.data.right.map(sec).join('·')} / 왼발 ${ol.data.left.map(sec).join('·')}</small>` : none, 'pv.oneleg')}</div>
        </div>`)}

      ${card('si', 'clipboard-list', '나의 점검 (12문항)', '1년에 한 번 · 미국 CDC 질문 · 결과는 나만 봐요', `${si ? `<p class="pv-result${si.flag ? ' is-warn' : ''}"><b>${si.score}점</b> / 14점 · ${UI.dateTime(si.at)}<br>${si.flag ? '4점 이상이에요. 이 결과를 의사와 이야기해 보세요.' : '4점 미만이에요. 그래도 넘어진 적이 있다면 의사에게 말해 주세요.'}</p>
          ${si.data.answers.some(Boolean) ? `<ul class="pv-tips">${SI.filter((_, i) => si.data.answers[i]).map(x => `<li>${esc(x[2])}</li>`).join('')}</ul>` : ''}` : '<p class="pv-sub">넘어질 위험을 스스로 알아보는 12개 질문이에요.</p>'}
        <button class="btn btn--primary btn--block" data-action="pv.si">${si ? '다시 점검하기' : '점검하기'}</button>`)}

      ${card('home', 'house', '집 안 점검 (21문항)', '이사하거나 집을 고쳤을 때 · 질병관리청 점검표', `${home ? `<p class="pv-result">${home.score ? `<b>${home.score}가지</b>를 손보면 좋아요` : '모두 갖춰져 있어요'} · ${UI.dateTime(home.at)}</p>
          ${home.score ? `<ul class="pv-tips">${HOME.filter((_, i) => !home.data.answers[i]).map(h => `<li>${esc(h[0])}: ${esc(h[1])} (손보면 좋아요)</li>`).join('')}</ul>` : ''}` : '<p class="pv-sub">집 안의 넘어지기 쉬운 곳을 확인해요.</p>'}
        <button class="btn btn--primary btn--block" data-action="pv.home">${home ? '다시 점검하기' : '점검하기'}</button>`)}

      ${rulesHtml()}

      <section class="pv-sources" aria-labelledby="pv-src-h"><h2 class="pv-sources__t" id="pv-src-h">${ic('book-open')} 자료 출처</h2>
        <ul>
          <li><b>운동</b> 질병관리청, 노인 낙상 예방을 위한 운동 프로그램 (공공누리 제4유형). 영상은 유튜브(평택·송탄보건소 채널에 올라온 질병관리청 영상)에서 열려요.
            그 밖의 영상은 국민건강보험공단, 국민체력100(국민체육진흥공단 광주체력인증센터), 보훈재활체육센터, 강서구보건소, 경기도 통합건강증진사업지원단,
            분당서울대학교병원의 공식 유튜브 채널 영상이에요. 앱은 링크만 보여 주고 영상을 저장하지 않아요. 저작권은 각 기관에 있어요.
            <a href="${KDCA_BASIC}" target="_blank" rel="noopener">질병관리청 기초군 안내</a> · <a href="${KDCA_NEWS}" target="_blank" rel="noopener">보도자료</a></li>
          <li><b>몸 기능 확인</b> 미국 CDC STEADI 30-Second Chair Stand, 4-Stage Balance Test. 한 발 서기는 질병관리청 운동 전 체력 점검표 (양발 2번씩 재서 평균, 30초 이상 위험 낮음 · 10~30초 주의 · 10초 미만 위험 높음).</li>
          <li><b>나의 점검</b> 미국 질병통제예방센터(CDC) STEADI Stay Independent (Rubenstein 외, 2011). 이 앱이 우리말로 옮긴 것이며 공식 한국어판이 아니에요.</li>
          <li><b>집 안 점검</b> 질병관리청, 노인 낙상 예방을 위한 실내 환경 점검표(가정용) (공공누리 제1유형).</li>
        </ul>
      </section>
      </div></section>`;
  }

  function render(container) {
    host = container || host;
    if (!host || !host.isConnected) return;
    host.innerHTML = live() ? liveHtml() : staticHtml();
  }
  const again = () => render();

  /* ---------- 동작 ---------- */
  function onAction(name, fn) { if (window.FD && window.FD.UI) window.FD.UI.on(name, fn); }
  function sheetYesNo(title, rows, intro, save) {
    const UI = FD().UI;
    UI.openSheet({ title, html: `<p class="pv-sub">${intro}</p><ol class="pv-q">${rows.map((r, i) => `<li><p>${r.hint ? `<small class="pv-hint">${esc(r.hint)}</small><br>` : ''}${esc(r.text)}</p>
        <div class="chip-row" data-group="q${i}"><button type="button" class="chip" data-action="rec.chip" data-v="yes" aria-pressed="false">예</button><button type="button" class="chip" data-action="rec.chip" data-v="no" aria-pressed="false">아니요</button></div></li>`).join('')}</ol>
      <p class="field__error" id="pv-q-err" role="alert" hidden></p>
      <button class="btn btn--primary btn--lg btn--block" data-action="pv.save-q">저장</button>`, onMount: b => {
      b.addEventListener('click', async e => {
        const t = e.target.closest('[data-action="pv.save-q"]'); if (!t) return;
        const answers = rows.map((_, i) => { const on = b.querySelector(`[data-group="q${i}"] .chip.is-on`); return on ? on.dataset.v === 'yes' : null; });
        if (answers.some(a => a === null)) { UI.setError('pv-q', '모든 문항에 답해 주세요.'); return; }
        try { await UI.busy(t, () => save(answers)); } catch (err) { UI.showError(err); return; }
        UI.closeSheet(); again();
      });
    } });
  }
  onAction('pv.si', () => {
    const me = FD().Store.Sel.me();
    let n = 0;
    if (FD().Record) { const t = FD().Store.now(); n = FD().Record.incidentsOf(me.id).filter(x => t - x.detectedAt <= 365 * 86400000).length; }
    sheetYesNo('나의 점검', SI.map((x, i) => ({ text: x[0], hint: i === 0 && n ? `앱 기록에 지난 1년 동안 감지된 낙상이 ${n}번 있어요` : '' })),
      '각 문장이 나에게 맞으면 "예"를 눌러 주세요.', a => FD().Store.Act.preventEntry('stay_independent', a));
  });
  onAction('pv.home', () => sheetYesNo('집 안 점검', HOME.map(h => ({ text: `${h[0]} · ${h[1]}` })), '우리 집에 맞으면 "예"를 눌러 주세요.',
    a => FD().Store.Act.preventEntry('home_check', a)));

  /* 30초 의자에서 일어서기: 시작을 누르면 30초를 세고, 끝나면 일어선 횟수를 입력 */
  onAction('pv.chair', () => {
    const UI = FD().UI;
    clearInterval(timer);
    UI.openSheet({ title: '30초 의자에서 일어서기', full: true, onClose: () => clearInterval(timer), html: flow(null, `
      ${CHAIR_PIC}
      <ol class="pv-steps"><li>바퀴 없고 팔걸이 없는 의자를 벽에 붙여 두고 가운데에 앉아요.</li><li>두 팔을 가슴 앞에 엇갈려 모아요.</li>
        <li>'시작'을 누르면 30초 동안 완전히 일어섰다가 앉기를 되풀이해요. 가족은 바로 옆에 서서 횟수를 세요.</li>
        <li>팔을 써야만 일어설 수 있으면 0번으로 적어요. 어지럽거나 아프면 바로 멈춰요.</li></ol>
      <div class="pv-timer" id="pv-timer" aria-live="polite">30</div>
      <button class="btn btn--soft btn--block" data-action="pv.timer" data-sec="30">${ic('stopwatch')} 시작 (30초)</button>
      <p class="label" style="margin-top:12px">성별 (나이별 기준을 볼 때 써요)</p>
      <div class="chip-row" data-group="sex"><button type="button" class="chip" data-action="rec.chip" data-v="f">여자</button><button type="button" class="chip" data-action="rec.chip" data-v="m">남자</button></div>
      ${UI.field({ id: 'pv-count', label: '일어선 횟수', inputmode: 'numeric', maxlength: 2 })}`,
      '<button class="btn btn--primary btn--lg btn--block" data-action="pv.chair-save">저장</button>') });
  });
  let timer = null;
  onAction('pv.timer', el => {
    if (!document.getElementById('pv-timer')) return;
    stopwatch(Number(el.dataset.sec) || 30, true, () => { el.disabled = false; }).start(el);   // 3·2·1 준비 뒤 30초
  });
  onAction('pv.chair-save', async el => {
    const UI = FD().UI;
    if (!/^\d{1,2}$/.test(UI.val('pv-count'))) { UI.setError('pv-count', '횟수를 숫자로 적어 주세요.'); return; }
    const count = Number(UI.val('pv-count'));
    const sex = (document.querySelector('#sheet-root [data-group="sex"] .chip.is-on') || {}).dataset;
    try { await UI.busy(el, () => FD().Store.Act.preventEntry('chair_stand', { count, sex: sex ? sex.v : null })); } catch (e) { UI.showError(e, { count: 'pv-count' }); return; }
    UI.closeSheet(); again();
  });

  /* 4단계 균형 검사 (CDC STEADI): 단계마다 10초. 버티면 다음 단계, 못 버티면 버틴 시간을 적고 거기서 멈춤
     (CDC: "If not, STOP the test" — 더 어려운 단계는 안전을 위해 하지 않음). 끝나면 단계별 결과를 보여 주고 저장 */
  function balanceLine(times) {
    return BAL.map((_, i) => `${i + 1}단계 ${i < times.length ? (times[i] >= 10 ? '성공' : `실패(${sec(times[i])})`) : '안 함'}`).join(' · ');
  }
  // 초를 재는 타이머: 시작 시각을 기억해 두고, 멈출 때 몇 초 버텼는지 돌려줌
  // 시작을 누르면 3·2·1 준비(짧은 진동)를 보여 준 뒤에 재기 시작 (자세를 잡는 시간이 기록에 들어가지 않게, 2026-11-23 사용자 요청).
  // 준비 중에 멈추면 0초. 멈춘 뒤에는 시간이 더 늘지 않음. onEnd: 끝까지 갔을 때 (버튼 다시 켜기 등)
  function stopwatch(limit, countDown, onEnd) {
    let at = 0, begun = false, frozen = null;
    const el = () => document.getElementById('pv-timer');
    const buzz = ms => { try { if (navigator.vibrate) navigator.vibrate(ms); } catch (e) { /* 진동 없는 기기 */ } };
    const run = () => {
      const o = el(); if (!o) { clearInterval(timer); return; }
      const t = Math.min(limit, (Date.now() - at) / 1000);
      o.textContent = countDown ? (t >= limit ? '끝' : Math.ceil(limit - t)) : Math.floor(t);
      if (t >= limit) { clearInterval(timer); frozen = limit; buzz(300); if (onEnd) onEnd(); }
    };
    const api = {
      start(btn) {
        clearInterval(timer); at = 0; begun = true; frozen = null; if (btn) btn.disabled = true;
        let n = 3; const o = el(); if (o) { o.classList.add('is-ready'); o.textContent = n; } buzz(60);
        timer = setInterval(() => {
          const o2 = el(); if (!o2) { clearInterval(timer); return; }
          n -= 1;
          if (n > 0) { o2.textContent = n; buzz(60); return; }
          clearInterval(timer); o2.classList.remove('is-ready'); at = Date.now(); buzz(200);
          o2.textContent = countDown ? limit : 0;
          timer = setInterval(run, 200);
        }, 1000);
      },
      elapsed() {
        if (frozen !== null) return frozen;
        if (at) return Math.min(limit, Math.round((Date.now() - at) / 100) / 10);
        return begun ? 0 : null;
      },
      stop() { if (begun && frozen === null) frozen = api.elapsed(); clearInterval(timer); const o = el(); if (o) o.classList.remove('is-ready'); },
    };
    return api;
  }
  onAction('pv.balance', () => {
    const UI = FD().UI; const times = []; let sw = null;
    const summary = () => {
      const passed = times.filter(t => t >= 10).length;
      return flow(1, `<p class="pv-result${passed < 3 ? ' is-warn' : ''}">${passed === 4 ? '<b>4단계 모두</b> 10초 동안 버텼어요.' : `<b>${passed}단계까지</b> 10초 동안 버텼어요.`}${passed < 3 ? '<br>일렬로 서서 10초를 버티기 어려워요. 넘어질 위험이 커요.' : ''}</p>
        <ul class="pv-bal" id="pv-bal-result">${BAL.map((b, i) => `<li class="${i < times.length ? (times[i] >= 10 ? 'is-ok' : 'is-fail') : 'is-skip'}"><b>${i + 1}단계</b> ${esc(b)}<br>
          <span>${i < times.length ? (times[i] >= 10 ? '성공 · 10초 버팀' : `실패 · ${sec(times[i])} 버팀`) : '하지 않음 · 앞 단계를 못 버텨서 안전을 위해 멈췄어요'}</span></li>`).join('')}</ul>
        ${times.length < 4 ? '<p class="pv-sub">CDC 방법에서는 못 버틴 단계에서 검사를 멈춰요. 더 어려운 단계는 넘어질 수 있어요.</p>' : ''}`,
        `<button class="btn btn--primary btn--lg btn--block" data-action="pv.bal-save">저장</button>
        <button class="btn btn--ghost btn--block" data-action="pv.bal-again">처음부터 다시</button>`);
    };
    const step = api => {
      clearInterval(timer);
      const stage = times.length;
      sw = stopwatch(10, true);
      api.replace(stage >= 4 || (stage && times[stage - 1] < 10) ? summary()
        : flow(stage / 4, `<p class="pv-sub">${stage + 1} / 4단계 · 지팡이 없이, 눈을 뜨고. 가족은 바로 옆에서 잡을 준비를 해요.</p>
        <p class="pv-q1"><b>${esc(BAL[stage])}</b></p>
        ${BAL_PIC[stage]}
        <div class="pv-timer" id="pv-timer" aria-live="polite">10</div>
        <button class="btn btn--soft btn--block" data-action="pv.bal-start">${ic('stopwatch')} 시작 (10초)</button>
        <p class="pv-sub" style="margin-top:8px">발이 움직이거나 무언가를 잡으면 '못 버텼어요'를 눌러요. 그때까지 잰 시간이 적혀요.</p>`,
        `<div class="btn-pair"><button class="btn btn--ghost btn--lg" data-action="pv.bal-fail">못 버텼어요</button>
          <button class="btn btn--primary btn--lg" data-action="pv.bal-ok">10초 버텼어요</button></div>`));
    };
    UI.openSheet({ title: '균형 검사 (4단계)', full: true, html: '', onClose: () => clearInterval(timer), onMount: (b, api) => {
      step(api);
      b.addEventListener('click', async e => {
        const t = e.target.closest('button'); if (!t) return;
        const a = t.dataset.action;
        if (a === 'pv.bal-start') sw.start(t);
        if (a === 'pv.bal-ok') { sw.stop(); times.push(10); step(api); }
        if (a === 'pv.bal-fail') { const el = sw.elapsed(); sw.stop(); times.push(el === null ? 0 : Math.min(9.9, el)); step(api); }
        if (a === 'pv.bal-again') { times.length = 0; step(api); }
        if (a === 'pv.bal-save') {
          try { await UI.busy(t, () => FD().Store.Act.preventEntry('balance', { times: times.slice() })); } catch (err) { UI.showError(err); return; }
          UI.closeSheet(); again();
        }
      });
    } });
  });

  /* 한 발 서기 (질병관리청 운동 전 체력 점검표): 오른발·왼발 2번씩, 최대 60초까지 재고 평균.
     시간은 타이머로 재거나 직접 고쳐 적을 수 있어요 */
  onAction('pv.oneleg', () => {
    const UI = FD().UI; const res = { right: [], left: [] }; let i = 0; let sw = null;
    const done = () => {
      const all = res.right.concat(res.left); const avg = Math.round(all.reduce((x, y) => x + y, 0) / 4 * 10) / 10;
      const level = avg >= 30 ? 'low' : avg >= 10 ? 'caution' : 'high';
      return flow(1, `<p class="pv-result${level === 'high' ? ' is-warn' : ''}">평균 <b>${sec(avg)}</b> · ${OL_LEVEL[level]}</p>
        <ul class="pv-bal" id="pv-ol-result"><li><b>오른발</b> ${res.right.map(sec).join(' · ')}</li><li><b>왼발</b> ${res.left.map(sec).join(' · ')}</li></ul>
        <p class="pv-sub">30초 이상이면 위험 낮음, 10~30초는 주의, 10초 미만은 위험 높음이에요 (질병관리청). 양쪽 차이가 크면 약한 쪽을 더 연습해요.</p>`,
        `<button class="btn btn--primary btn--lg btn--block" data-action="pv.ol-save">저장</button>
        <button class="btn btn--ghost btn--block" data-action="pv.ol-again">처음부터 다시</button>`);
    };
    const step = api => {
      clearInterval(timer); sw = stopwatch(60, false);
      if (i >= OL_TRIALS.length) { api.replace(done()); return; }
      api.replace(flow(i / 4, `<p class="pv-sub">${i + 1} / 4번 · 벽이나 의자 옆에서, 가족이 바로 옆에 있을 때 해요.</p>
        ${i === 0 ? `<ol class="pv-steps"><li>두 팔을 양옆으로 벌리고 눈을 뜬 채 서요.</li><li>'시작'과 함께 한 발을 바닥에서 15cm쯤 들어요.</li>
          <li>든 발이 바닥에 닿거나 선 발이 움직이면 '멈춤'을 눌러요. 60초가 되면 저절로 멈춰요.</li></ol>` : ''}
        ${ONELEG_PIC}
        <p class="pv-q1"><b>${OL_TRIALS[i][2]}</b></p>
        <div class="pv-timer" id="pv-timer" aria-live="polite">0</div>
        <div class="btn-pair"><button class="btn btn--soft" data-action="pv.ol-start">${ic('stopwatch')} 시작</button>
          <button class="btn btn--ghost" data-action="pv.ol-stop">멈춤</button></div>
        ${UI.field({ id: 'pv-ol-sec', label: '버틴 시간(초) · 직접 고쳐 적어도 돼요', inputmode: 'decimal', maxlength: 4 })}`,
        `<button class="btn btn--primary btn--lg btn--block" data-action="pv.ol-next">${i === 3 ? '결과 보기' : '다음'}</button>`));
    };
    UI.openSheet({ title: '한 발 서기 (양발 2번씩)', full: true, html: '', onClose: () => clearInterval(timer), onMount: (b, api) => {
      step(api);
      b.addEventListener('click', async e => {
        const t = e.target.closest('button'); if (!t) return;
        const a = t.dataset.action;
        if (a === 'pv.ol-start') sw.start(t);
        if (a === 'pv.ol-stop') { const el = sw.elapsed(); sw.stop(); if (el !== null) { const f = document.getElementById('pv-ol-sec'); if (f) f.value = String(el); } }
        if (a === 'pv.ol-next') {
          if (sw.elapsed() !== null && !UI.val('pv-ol-sec')) { const f = document.getElementById('pv-ol-sec'); if (f) f.value = String(sw.elapsed()); }
          const v = UI.val('pv-ol-sec').trim();
          if (!/^\d{1,2}(\.\d)?$/.test(v) || Number(v) > 60) { UI.setError('pv-ol-sec', '0~60 사이의 초로 적어 주세요.'); return; }
          sw.stop(); res[OL_TRIALS[i][0]][OL_TRIALS[i][1]] = Number(v); i += 1; step(api);
        }
        if (a === 'pv.ol-again') { res.right = []; res.left = []; i = 0; step(api); }
        if (a === 'pv.ol-save') {
          try { await UI.busy(t, () => FD().Store.Act.preventEntry('one_leg', { right: res.right.slice(), left: res.left.slice() })); } catch (err) { UI.showError(err); return; }
          UI.closeSheet(); again();
        }
      });
    } });
  });

  onAction('pv.cal', () => { calOpen = !calOpen; again(); });
  onAction('pv.warn', () => { warnOpen = !warnOpen; again(); });
  onAction('pv.videos', () => { vidCat = 'all'; FD().Router.go('/prevent/videos'); });
  onAction('pv.vcat', el => { vidCat = el.dataset.v; FD().Router.go('/prevent/videos'); });
  /* 날짜를 누르면 그날 한 운동을 고름 (서버: 오늘과 지난 7일만) */
  onAction('pv.day', el => {
    const S = FD().Store; const UI = FD().UI; const day = el.dataset.day;
    const d = new Date(day + 'T12:00');
    const title = `${d.getMonth() + 1}월 ${d.getDate()}일 (${['일', '월', '화', '수', '목', '금', '토'][d.getDay()]}) 운동`;
    const body = () => {
      const logs = (S.state.prevention || { exercise: [] }).exercise.filter(x => x.userId === S.Sel.meId() && x.day === day);
      return `<p class="pv-sub">이날 한 운동을 눌러 주세요. 다시 누르면 기록이 지워져요.</p>
        <div class="stack">${Object.keys(PROGRAM).map(k => { const on = logs.some(x => x.program === k);
          return `<button class="choice${on ? ' choice--on' : ''}" data-action="pv.daylog" data-day="${day}" data-v="${k}"><span class="choice__ic">${ic(on ? 'circle-check' : 'dumbbell')}</span>
            <span><span class="choice__t">${PROGRAM[k]}</span><span class="choice__s" style="display:block">${on ? '기록했어요' : '눌러서 기록'}</span></span></button>`; }).join('')}</div>
        <button class="btn btn--primary btn--lg btn--block" style="margin-top:16px" data-action="sheet.close">완료</button>`;
    };
    UI.openSheet({ title, html: body(), refresh: api => api.replace(body()) });
    onAction('pv.daylog', async b => {
      const mine = (S.state.prevention || { exercise: [] }).exercise.find(x => x.userId === S.Sel.meId() && x.day === b.dataset.day && x.program === b.dataset.v);
      try { await UI.busy(b, () => (mine ? S.Act.deleteExercise(mine.id) : S.Act.logExercise(b.dataset.day, b.dataset.v))); } catch (e) { UI.showError(e); return; }
      UI.refreshSheet(); again();
    });
  });

  onAction('pv.done', async el => {
    const S = FD().Store; const today = isoDay(S.now());
    const mine = (S.state.prevention || { exercise: [] }).exercise.find(x => x.userId === S.Sel.meId() && x.day === today && x.program === el.dataset.v);
    try { await FD().UI.busy(el, () => (mine ? S.Act.deleteExercise(mine.id) : S.Act.logExercise(today, el.dataset.v))); } catch (e) { FD().UI.showError(e); return; }
    if (!mine) FD().UI.toast('오늘 운동을 기록했어요', 'ok');
    again();
  });
  onAction('pv.cheer', async el => {
    try { await FD().UI.busy(el, () => FD().Store.Act.cheer(el.dataset.id, isoWeek(FD().Store.now()))); } catch (e) { FD().UI.showError(e); return; }
    FD().UI.toast('응원했어요', 'ok'); again();
  });

  window.FD_PREVENT = { render, videosPage, destroy() { clearInterval(timer); host = null; }, isoWeek };
})();
