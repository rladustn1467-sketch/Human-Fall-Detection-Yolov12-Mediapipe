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
  /* 동작 그림 (앱이 직접 그린 선 그림). 발은 위에서 본 모습이고 위쪽이 앞이에요 */
  const foot = (x, y, dash) => `<g${dash ? ' stroke-dasharray="4 3" opacity=".55"' : ''}><ellipse cx="${x}" cy="${y}" rx="9" ry="21" fill="${dash ? 'none' : 'var(--primary-l, #dbe8ff)'}" stroke="var(--primary-d, #1d4ed8)" stroke-width="2"/><circle cx="${x}" cy="${y - 15}" r="3" fill="var(--primary-d, #1d4ed8)"/></g>`;
  const svgBox = (vb, label, body) => `<svg class="pv-pic" viewBox="${vb}" role="img" aria-label="${label}" xmlns="http://www.w3.org/2000/svg">${body}</svg>`;
  const ahead = '<text x="8" y="16" font-size="11" fill="currentColor">↑ 앞</text>';
  const BAL_PIC = [
    svgBox('0 0 120 110', '두 발을 나란히 붙인 모습', ahead + foot(49, 58) + foot(71, 58)),
    svgBox('0 0 120 110', '한 발의 가운데가 다른 발 엄지 옆에 오도록 반쯤 앞에 둔 모습', ahead + foot(51, 72) + foot(70, 51)),
    svgBox('0 0 120 110', '한 발 뒤꿈치를 다른 발 발끝에 붙여 일렬로 둔 모습', ahead + foot(60, 79) + foot(60, 35)),
    svgBox('0 0 120 110', '한 발로 서고 다른 발은 든 모습', ahead + foot(52, 58) + foot(74, 58, true) + '<text x="86" y="100" font-size="11" fill="currentColor">들기</text>'),
  ];
  const line = (x1, y1, x2, y2, o) => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="currentColor" stroke-width="${(o && o.w) || 3}" stroke-linecap="round"${o && o.op ? ` opacity="${o.op}"` : ''}/>`;
  const head = (x, y) => `<circle cx="${x}" cy="${y}" r="8" fill="none" stroke="currentColor" stroke-width="3"/>`;
  const chair = (x, op) => line(x, 72, x + 36, 72, { op }) + line(x, 72, x, 38, { op }) + line(x + 2, 72, x + 2, 100, { op, w: 2 }) + line(x + 34, 72, x + 34, 100, { op, w: 2 });
  const CHAIR_PIC = svgBox('0 0 200 122', '팔을 가슴에 모으고 의자에 앉았다가 완전히 일어서는 모습',
    chair(36) + head(52, 30) + line(52, 38, 52, 68) + line(52, 68, 74, 68) + line(74, 68, 74, 100) + line(44, 46, 60, 54) + line(60, 46, 44, 54)
    + '<path d="M92 60 h18 m-6 -6 l6 6 l-6 6" fill="none" stroke="currentColor" stroke-width="2"/>'
    + chair(110, .35) + head(156, 14) + line(156, 22, 156, 60) + line(156, 60, 150, 100) + line(156, 60, 162, 100) + line(148, 30, 164, 38) + line(164, 30, 148, 38)
    + '<text x="44" y="117" font-size="11" fill="currentColor">앉기</text><text x="128" y="117" font-size="11" fill="currentColor">완전히 서기</text>');
  const ONELEG_PIC = svgBox('0 0 160 115', '두 팔을 양옆으로 벌리고 한 발을 바닥에서 15cm쯤 든 모습',
    head(80, 14) + line(80, 22, 80, 62) + line(80, 34, 48, 42) + line(80, 34, 112, 42) + line(80, 62, 80, 104) + line(80, 62, 96, 78) + line(96, 78, 92, 90)
    + line(36, 105, 124, 105, { w: 2, op: .5 }) + '<line x1="104" y1="90" x2="104" y2="104" stroke="currentColor" stroke-width="1.5" stroke-dasharray="3 2"/><text x="108" y="100" font-size="10" fill="currentColor">15cm</text>');
  const flow = (p, main, foot) => `<div class="pv-flow">${p === null ? '' : `<div class="pv-prog" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(p * 100)}"><b style="width:${Math.round(p * 100)}%"></b></div>`}
    <div class="pv-flow__main">${main}</div><div class="pv-flow__foot">${foot}</div></div>`;
  const sec = v => `${Number.isInteger(v) ? v : v.toFixed(1)}초`;
  const KDCA_BASIC = 'https://www.kdca.go.kr/bbs/kdca/47/218710/artclView.do';
  const KDCA_NEWS = 'https://www.kdca.go.kr/bbs/kdca/42/214925/artclView.do';
  // 질병관리청 운동 영상 (유튜브, 평택·송탄보건소 채널에 올라온 같은 영상, 2026-11-23 oEmbed로 확인).
  // 썸네일은 유튜브가 주는 그림을 그대로 보여 주고 누르면 원래 영상으로 가요 (영상·그림을 바꾸지 않음, 공공누리 4유형)
  const VIDEOS = [
    { prog: 'basic', id: 'v_bqrY0hSnk', title: '기초군 운동 (질병관리청)', sub: '운동 전 체력 점검에서 기초군인 분 · 근력·유연성·균형' },
    { prog: 'general', id: '9eXc8n13uEc', title: '일반군 운동 (질병관리청)', sub: '운동 전 체력 점검에서 일반군인 분' },
  ];
  const PROGRAM = { basic: '기초군 운동', general: '일반군 운동', other: '다른 운동' };
  const RULES = ['앉았다가 일어날 때는 천천히 일어나요.', '집 안에서도 미끄럽지 않은 신발이나 양말을 신어요.', '자주 쓰는 물건은 손이 닿는 곳에 둬요.',
    '어지러운 약을 먹고 있다면 의사나 약사와 상의해요.', '시력을 정기적으로 확인해요.'];
  let host = null;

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

  function staticHtml() {
    const list = (title, items) => '<p class="group-label" style="margin-top:18px">' + title + '</p><div class="card"><ul class="prevent-list">'
      + items.map(t => '<li>' + t + '</li>').join('') + '</ul></div>';
    return '<header class="tab-head"><div><h1 class="page-title">예방</h1></div></header>'
      + '<section id="prevent-module" aria-label="예방"><div class="page page--tight">'
      + '<p class="row__sub">넘어지는 일은 집 안에서 많이 일어나요. 할 수 있는 것부터 하나씩 살펴보세요.</p>'
      + list('집 안 점검', HOME.slice(0, 5).map(h => h[1] + '.')) + list('생활 수칙', RULES) + '</div></section>';
  }

  /* 운동 전에 의사와 먼저 상의할 신호: 점검 4점 이상, 의자 일어서기 평균 아래, 일렬 서기 10초 못 버팀, 12개월 2번 이상 넘어짐 */
  function caution(me) {
    const reasons = [];
    const si = latest('stay_independent'); if (si && si.flag) reasons.push(`나의 점검 ${si.score}점`);
    const ch = latest('chair_stand'); if (ch && ch.flag) reasons.push('의자에서 일어서기가 나이 평균보다 적음');
    const ba = latest('balance'); if (ba && ba.flag) reasons.push('일렬로 서서 10초를 버티기 어려움');
    if (FD().Record) {
      const t = FD().Store.now();
      const n = FD().Record.incidentsOf(me.id).filter(x => t - x.detectedAt <= 365 * 86400000).length
        + (FD().Store.state.manualFalls || []).filter(m => m.subjectId === me.id && m.kind === 'fall' && t - new Date(m.date).getTime() <= 365 * 86400000).length;
      if (n >= 2) reasons.push(`지난 12개월 ${n}번 넘어짐`);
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
    const card = (id, title, body) => `<section class="pv-card" id="pv-${id}"><h2 class="pv-card__title">${title}</h2>${body}</section>`;
    return `<header class="tab-head"><div><h1 class="page-title">예방</h1></div></header>
      <section id="prevent-module" aria-label="예방"><div class="page page--tight">
      <p class="row__sub">할 수 있는 것부터 하나씩 해 보세요. 참고용이며 진단이 아니에요.</p>
      ${warn.length ? `<div class="pv-warn">${ic('user-doctor')}<div><b>운동을 시작하기 전에 의사와 상담하세요</b><p>${warn.map(esc).join(' · ')}</p></div></div>` : ''}

      ${card('exercise', '운동', `${prog ? `<p class="pv-sub">몸 기능 확인 결과로는 <b>${PROGRAM[prog]}</b>이 맞아요 (질병관리청 운동 전 점검 기준).</p>` : '<p class="pv-sub">몸 기능 확인을 하면 맞는 운동을 알려 드려요.</p>'}
        <div class="pv-videos">${VIDEOS.slice().sort((x, y) => (y.prog === prog) - (x.prog === prog)).map(v => `
          <a class="pv-video" href="https://www.youtube.com/watch?v=${v.id}" target="_blank" rel="noopener" aria-label="${esc(v.title)} 영상 보기">
            <span class="pv-video__thumb"><img src="https://i.ytimg.com/vi/${v.id}/hqdefault.jpg" alt="" loading="lazy" onerror="this.parentNode.classList.add('is-broken')"><i class="pv-video__play">${ic('play')}</i></span>
            <span class="pv-video__text"><b>${esc(v.title)}</b>${v.prog === prog ? ' <em class="pv-video__tag">추천</em>' : ''}<br><small>${esc(v.sub)}</small></span></a>`).join('')}</div>
        <p class="pv-src">출처: 질병관리청, 노인 낙상 예방을 위한 운동 프로그램 (공공누리 제4유형). 영상은 유튜브(평택·송탄보건소 채널에 올라온 질병관리청 영상)에서 열려요.
          <a href="${KDCA_BASIC}" target="_blank" rel="noopener">질병관리청 기초군 안내</a> · <a href="${KDCA_NEWS}" target="_blank" rel="noopener">보도자료</a></p>
        <p class="pv-goal">이번 주 <b>${thisWeek}</b> / 3일 운동했어요 · 이번 달 ${thisMonthN}일 (지난달 ${lastMonthN}일)</p>
        <div class="pv-bar"><b style="width:${Math.min(100, Math.round(thisWeek / 3 * 100))}%"></b></div>
        ${cheersForMe.length ? `<p class="pv-cheer">${ic('heart')} ${cheersForMe.map(p => esc(p.name)).join(', ')}님이 이번 주 운동을 응원했어요</p>` : ''}
        <p class="label" style="margin-top:10px">오늘 운동했어요</p>
        <div class="chip-row">${Object.keys(PROGRAM).map(k => `<button class="chip${mine.some(x => x.day === today && x.program === k) ? ' is-on' : ''}" data-action="pv.done" data-v="${k}">${PROGRAM[k]}</button>`).join('')}</div>`)}

      ${family.length ? card('family', '가족 운동', `<ul class="pv-family">${family.map(p => {
          const n = days(pv.exercise.filter(x => x.userId === p.id && isoWeek(new Date(x.day + 'T12:00').getTime()) === week)).size;
          const cheered = pv.cheers.some(c => c.to === p.id && c.from === me.id && c.week === week);
          return `<li><span>${esc(p.name)} · 이번 주 ${n}일</span>${n ? `<button class="btn btn--soft btn--sm" data-action="pv.cheer" data-id="${esc(p.id)}" ${cheered ? 'disabled' : ''}>${cheered ? '응원했어요' : '응원하기'}</button>` : ''}</li>`;
        }).join('')}</ul><p class="pv-src">순위는 매기지 않아요. 운동한 날만 가족이 봐요.</p>`) : ''}

      ${card('measure', '몸 기능 확인', `<p class="pv-sub">가족이 바로 옆에 있을 때만 해 주세요. 바퀴 없는 튼튼한 의자를 벽에 붙여 두고, 어지럽거나 아프면 바로 멈춰요.</p>
        <div class="pv-row"><div><b>30초 의자에서 일어서기</b><br>${ch ? `${ch.data.count}번 · ${UI.dateTime(ch.at)}${ch.data.below === true ? ' · <span class="pv-low">나이 평균보다 적어요</span>' : ch.data.below === false ? ' · 나이 평균 이상' : ''}` : '<span class="pv-sub">아직 안 했어요</span>'}</div>
          <button class="btn btn--soft" data-action="pv.chair">하기</button></div>
        <div class="pv-row"><div><b>균형 검사 (4단계)</b><br>${ba ? `${ba.data.stage}단계까지 10초 · ${UI.dateTime(ba.at)}${ba.flag ? ' · <span class="pv-low">일렬로 서기가 어려워요</span>' : ''}${ba.data.times ? `<br><small class="pv-sub">${balanceLine(ba.data.times)}</small>` : ''}` : '<span class="pv-sub">아직 안 했어요</span>'}</div>
          <button class="btn btn--soft" data-action="pv.balance">하기</button></div>
        <div class="pv-row" id="pv-oneleg"><div><b>한 발 서기 (양발 2번씩)</b><br>${ol ? `평균 ${sec(ol.data.avg)} · ${UI.dateTime(ol.at)} · ${ol.data.level === 'low' ? OL_LEVEL.low : `<span class="pv-low">${OL_LEVEL[ol.data.level]}</span>`}<br><small class="pv-sub">오른발 ${ol.data.right.map(sec).join('·')} / 왼발 ${ol.data.left.map(sec).join('·')}</small>` : '<span class="pv-sub">아직 안 했어요</span>'}</div>
          <button class="btn btn--soft" data-action="pv.oneleg">하기</button></div>
        <p class="pv-src">출처: 미국 CDC STEADI 30-Second Chair Stand, 4-Stage Balance Test. 한 발 서기는 질병관리청 '운동 전 체력 점검표'(양발 2번씩 재서 평균, 30초 이상 위험 낮음 · 10~30초 주의 · 10초 미만 위험 높음). 결과는 나만 봐요.</p>`)}

      ${card('si', '나의 점검 (12문항)', `${si ? `<p class="pv-result${si.flag ? ' is-warn' : ''}"><b>${si.score}점</b> / 14점 · ${UI.dateTime(si.at)}<br>${si.flag ? '4점 이상이에요. 이 결과를 의사와 이야기해 보세요.' : '4점 미만이에요. 그래도 넘어진 적이 있다면 의사에게 말해 주세요.'}</p>
          ${si.data.answers.some(Boolean) ? `<ul class="pv-tips">${SI.filter((_, i) => si.data.answers[i]).map(x => `<li>${esc(x[2])}</li>`).join('')}</ul>` : ''}` : '<p class="pv-sub">넘어질 위험을 스스로 알아보는 12개 질문이에요. 2분이면 끝나요.</p>'}
        <button class="btn btn--primary btn--block" data-action="pv.si">${si ? '다시 점검하기' : '점검하기'}</button>
        <p class="pv-src">출처: 미국 질병통제예방센터(CDC) STEADI 'Stay Independent' (Rubenstein 외, 2011). 이 앱이 우리말로 옮긴 것이며 공식 한국어판이 아니에요. 결과는 나만 봐요.</p>`)}

      ${card('home', '집 안 점검 (21문항)', `${home ? `<p class="pv-result">${home.score ? `<b>${home.score}가지</b>를 손보면 좋아요` : '모두 갖춰져 있어요'} · ${UI.dateTime(home.at)}</p>
          ${home.score ? `<ul class="pv-tips">${HOME.filter((_, i) => !home.data.answers[i]).map(h => `<li>${esc(h[0])}: ${esc(h[1])} (손보면 좋아요)</li>`).join('')}</ul>` : ''}` : '<p class="pv-sub">집 안의 넘어지기 쉬운 곳을 확인해요.</p>'}
        <button class="btn btn--primary btn--block" data-action="pv.home">${home ? '다시 점검하기' : '점검하기'}</button>
        <p class="pv-src">출처: 질병관리청, 노인 낙상 예방을 위한 실내 환경 점검표(가정용) (공공누리 제1유형).</p>`)}

      <p class="group-label" style="margin-top:18px">생활 수칙</p><div class="card"><ul class="prevent-list">${RULES.map(t => `<li>${t}</li>`).join('')}</ul></div>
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

  window.FD_PREVENT = { render, destroy() { clearInterval(timer); host = null; }, isoWeek };
})();
