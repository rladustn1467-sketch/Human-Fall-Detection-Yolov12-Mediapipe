/* ------------------------------------------------------------------
 * emergency.js — 긴급 이벤트 화면 E-01 ~ E-07
 *
 * 사고 상태(store 의 incident 객체)만 보고 화면을 결정합니다. 어떤 화면을 보고 있든 그 위에 표시됩니다.
 *   낙상자(감지된 집의 감지 대상자)  : E-01 (감지됨 / 가족 알림 후 / 도움 요청 후 / 가족 확인 중)
 *   가족                            : E-02(응답 없음) · E-03(도움 요청) · E-06(확인 중)
 *   신고하려는 사람                  : E-04(대상자 선택) → E-05(신고 확인)
 *   전원                            : E-07(신고 완료 / 종료)
 * 남은 시간은 저장된 기준 시각(detectedAt, autoReportAt …)에서 매번 계산합니다.
 * ------------------------------------------------------------------ */
(function () {
  const FD = (window.FD = window.FD || {});
  const UI = FD.UI;
  const { esc, ic, on, toast } = UI;
  const { Sel, Act } = FD.Store;
  const S = 1000, M = 60000;
  // 119 신고는 서버에 기록만 하고 실제 119 에는 절대 연락하지 않음 (report_kind 'simulation', 시험으로 고정).
  // 화면에는 늘 '모의 119'라고 씀 (사용자 결정 2026-12-03, 2026-11-04 '표시 안 함'을 대신함)
  const LIVE = FD.MODE === 'live';
  // 실제 모드: '모의 119 전화' 버튼. 실제로 전화를 걸지 않음 (tel: 링크 금지, 사용자 결정 2026-12-03 — 2026-10-30 '직접 전화'를 대신함).
  // 누르면 안내만 보여 주고 서버에 '버튼 누름'만 기록 (records.js). 옆에 '119에 말할 내용' (소방청 신고 순서). 테스트 모드에는 넣지 않음
  const call119 = (cls, id) => LIVE ? `<button type="button" class="btn ${cls}" data-call119="${esc(id || '')}">${ic('phone')} 모의 119 전화</button>`
    + (id ? `<button class="btn ${cls}" data-action="rec.script" data-id="${esc(id)}">${ic('list-ol')} 119에 말할 내용</button>` : '') : '';

  const mem = {};        // 사고별 사용자 화면 상태 { min, help, lvl }
  let flow = null;       // { id, step: 'pick'|'confirm', selected: [], unknown, from }
  let lastSig = '';

  const root = () => document.getElementById('overlay-root');

  /* ---------- 선택 ---------- */
  function alertLevel(inc, me) {
    if (inc.status !== 'checking') return 0;
    const lv = Sel.reminderLevel(inc);
    if (inc.checkedBy === me.id) return lv;
    return lv >= 3 ? 3 : 0;
  }
  function choose(me) {
    const all = Sel.incidentsFor(me);
    const active = all.filter(i => !Sel.isTerminal(i));
    active.forEach(inc => {
      const m = mem[inc.id] = mem[inc.id] || { min: false, help: 0, lvl: 0, again: inc.redetections || 0 };
      if (inc.helpTimes.length > m.help) { m.help = inc.helpTimes.length; m.min = false; }
      if ((inc.redetections || 0) > (m.again || 0)) { m.again = inc.redetections; m.min = false; }   // 다시 넘어짐: 닫아 둔 화면을 다시 띄움
      const lv = alertLevel(inc, me);
      if (lv > m.lvl) { m.lvl = lv; m.min = false; }
    });
    const victimActive = active.filter(i => Sel.roleIn(i, me) === 'victim').sort((a, b) => a.detectedAt - b.detectedAt);
    if (victimActive.length) return victimActive[0];
    const fam = active.filter(i => !mem[i.id].min).sort((a, b) => (Sel.deadline(a) - Sel.deadline(b)) || (a.detectedAt - b.detectedAt));
    if (fam.length) return fam[0];
    const ended = all.filter(i => Sel.isTerminal(i)).filter(i => !(Sel.roleIn(i, me) === 'victim' && i.result === 'self')).sort((a, b) => b.closedAt - a.closedAt);
    return ended[0] || null;
  }

  /* ---------- 공통 조각 ---------- */
  function top(label, o) {
    o = o || {};
    return `<div class="ov__top">
      ${o.back ? `<button class="ov__x" data-action="em.back" aria-label="뒤로">${ic('chevron-left')}</button>` : `<span class="ov__badge">${ic(o.icon || 'triangle-exclamation')} ${esc(label)}</span>`}
      ${o.close ? `<button class="ov__x" data-action="em.min" aria-label="닫고 홈으로">${ic('xmark')}</button>` : o.back ? `<span class="ov__badge">${esc(label)}</span>` : '<span></span>'}
    </div>`;
  }
  const wrap = (cls, inner) => `<div class="ov ${cls}" role="alertdialog" aria-modal="true" aria-live="polite">${inner}</div>`;
  const victims = inc => Sel.targets(inc.homeId);
  const victimNames = inc => victims(inc).map(p => p.name).join('·');
  function ring(a, b, big, small) {
    return `<div class="ring" role="timer"><svg viewBox="0 0 210 210" aria-hidden="true"><circle class="ring__bg" cx="105" cy="105" r="98"/><circle class="ring__fg" cx="105" cy="105" r="98" data-ring="${a},${b}"/></svg>
      <div class="ring__num"><span ${big}>--</span><small>${small}</small></div></div>`;
  }

  /* ---------- 부상 질문 (injury.py, 2-1단계: 본인 폰 버튼) ----------
     근거와 순서: humanfall/reports/2-1단계 부상 질문 구현 계획.md. 진단이 아닌 참고용 질문 */
  const Q = {
    breath: ['숨쉬기 힘들거나 가슴이 아프세요?', '숨쉬기·가슴'],
    head: ['넘어질 때 머리를 부딪히셨어요?', '머리 부딪힘'],
    spine: ['목·허리·엉덩이(고관절)가 많이 아프세요?', '목·허리·고관절 통증'],
    bleed: ['피가 많이 나세요?', '출혈'],
    weak: ['팔이나 다리에 힘이 빠지거나 저린 곳이 있으세요?', '힘 빠짐·저림'],
    dizzy: ['어지러우세요?', '어지럼'],
    nausea: ['속이 메스꺼우세요?', '메스꺼움'],
    vomit: ['토하셨어요?', '구토'],
    pain: ['아픈 곳이 있으세요?', '아픈 곳'],
    getup: ['혼자 일어날 수 있을 것 같으세요?', '혼자 일어남']
  };
  const Q_ORDER = ['breath', 'head', 'spine', 'bleed', 'weak', 'dizzy', 'nausea', 'vomit', 'pain', 'getup'];
  const PAIN_SITE = { head: '머리', neck_back: '목·허리', hip_leg: '엉덩이·다리', arm: '팔' };
  const ANS = { yes: '네', no: '아니요', unknown: '모르겠어요' };
  const painText = v => (v === 'none' ? '없음' : String(v || '').split(',').map(p => { const [s, l] = p.split(':'); return `${PAIN_SITE[s] || s}(${l === 'much' ? '많이' : '조금'})`; }).join(', '));
  const ansText = (item, v) => (item === 'pain' ? painText(v) : ANS[v] || v);
  const ON = { own_phone: '본인 폰', detector_phone: '감지 폰', family_phone: '가족 폰' };
  const qState = {};   // 사고별 화면 상태 { back: 다시 답할 질문, pain: {부위: 정도} }
  const newUid = () => (window.crypto && crypto.randomUUID ? crypto.randomUUID().replace(/-/g, '') : String(Date.now()) + Math.random().toString(36).slice(2, 12));

  /* 지금 물을 질문: 되돌리기 중이면 그 질문, 아니면 서버가 알려 준 다음 질문 */
  function currentQuestion(inc) {
    const st = qState[inc.id] || {};
    return st.back || (inc.injury && inc.injury.next) || null;
  }
  /* 감지 폰이 먼저 묻는 사고(2-2단계): 감지 폰에 30초 동안 답이 없으면 본인 폰에서도 질문 (결정 9·15) */
  function ownPhoneDue(inc) {
    const j = inc.injury;
    return !!(j && j.state === 'asking' && !inc.selfOkAt && j.startedBy === 'device' && j.ownPhoneAt && FD.Store.now() >= j.ownPhoneAt);
  }
  /* 본인 폰에 질문을 보여 줄 때: '괜찮아요'·'도움이 필요해요'를 눌렀거나(본인 폰에서 시작), 감지 폰 대체 시간이 됨 */
  function showQuestions(inc) {
    const j = inc.injury;
    if (!j || j.state !== 'asking' || !currentQuestion(inc)) return false;
    if (j.startedBy !== 'device') return true;
    return !!(inc.selfOkAt || inc.helpTimes.length || ownPhoneDue(inc));
  }
  function questionView(inc) {
    const item = currentQuestion(inc);
    const answers = (inc.injury && inc.injury.answers) || {};
    const done = Q_ORDER.filter(i => answers[i]).length;
    const prev = Q_ORDER.slice(0, Q_ORDER.indexOf(item)).reverse().find(i => answers[i]);
    const status = inc.status === 'help' ? '가족에게 도움을 요청했어요. ' : inc.status === 'no_response' ? '가족에게 알렸어요. '
      : ownPhoneDue(inc) ? '감지 폰에 답이 없어 여기서도 여쭤볼게요. ' : '';
    // 아직 '괜찮아요'·'도움이 필요해요'를 누르지 않았으면 그 버튼도 함께 (60초 응답은 이 버튼으로만)
    const quick = inc.status === 'detected' && !inc.selfOkAt
      ? `<button class="btn btn--white btn--lg" data-action="em.ok" data-id="${inc.id}">${ic('thumbs-up')} 괜찮아요</button><button class="btn btn--white btn--lg" data-action="em.help" data-id="${inc.id}">${ic('hand')} 도움이 필요해요</button>` : '';
    const cur = answers[item] ? answers[item].answer : null;
    let choices;
    if (item === 'pain') {
      const st = qState[inc.id] = qState[inc.id] || {};
      st.pain = st.pain || {};
      choices = `<div class="stack">${Object.keys(PAIN_SITE).map(k => {
        const lv = st.pain[k];
        return `<div class="inj-pain"><span class="inj-pain__site">${PAIN_SITE[k]}</span>
          <button class="btn btn--lg ${lv === 'little' ? 'btn--white-ok' : 'btn--white'}" data-action="inj.pain" data-site="${k}" data-lv="little" aria-pressed="${lv === 'little'}" aria-label="${PAIN_SITE[k]} 조금">조금</button>
          <button class="btn btn--lg ${lv === 'much' ? 'btn--white-ok' : 'btn--white'}" data-action="inj.pain" data-site="${k}" data-lv="much" aria-pressed="${lv === 'much'}" aria-label="${PAIN_SITE[k]} 많이">많이</button></div>`;
      }).join('')}</div>`;
    } else {
      choices = ['yes', 'no', 'unknown'].map(v => `<button class="btn btn--lg ${cur === v ? 'btn--white-ok' : 'btn--white'} inj-ans" data-action="inj.ans" data-id="${inc.id}" data-item="${item}" data-v="${v}">${ANS[v]}</button>`).join('');
    }
    const body = `<p class="ov__small">${esc(status)}몇 가지만 여쭤볼게요 (${Math.min(done + 1, 10)}번째 질문)</p>
      <h1 class="ov__title inj-q" style="margin-top:10px">${esc(Q[item][0])}</h1>
      ${item === 'getup' ? '<p class="ov__lead">억지로 일어나지 마세요. 어렵다면 \'아니요\'를 눌러 주세요.</p>' : ''}
      <p class="ov__small">아프거나 움직이기 어려우면 무리하게 일어나지 마세요.</p>`;
    const foot = `${item === 'pain' ? `<button class="btn btn--white-ok btn--lg" data-action="inj.pain-done" data-id="${inc.id}">다음</button>
        <button class="btn btn--white btn--lg" data-action="inj.pain-none" data-id="${inc.id}">아픈 곳 없어요</button>` : ''}${choices}
      ${prev ? `<button class="btn btn--outline" data-action="inj.back" data-id="${inc.id}" data-item="${prev}">${ic('arrow-left')} 이전 질문</button>` : ''}
      ${quick}${call119('btn--outline', inc.id)}`;
    return wrap('ov--calm', `${top('부상 확인', { icon: 'stethoscope' })}<div class="ov__body">${body}</div><div class="ov__foot">${foot}</div>`);
  }
  async function sendAnswer(id, item, value) {
    const st = qState[id] = qState[id] || {};
    if (st.sending) return;   // 두 번 눌러 다음 질문에 답이 들어가지 않게 (2026-11-23 점검)
    st.sending = true;
    let r;
    try { r = await Act.answerInjury(id, item, value, newUid()); } catch (e) { st.sending = false; UI.showError(e); sync(true); return; }
    st.sending = false;
    st.back = null;
    if (item === 'pain') st.pain = {};
    if (r && r.red) toast('가족에게 알렸어요. 움직이지 말고 기다리세요.');
    else if (r && r.done) toast('부상 확인을 마쳤어요. 이상이 생기면 바로 도움을 요청하세요.', 'ok');
    sync(true);
  }
  on('inj.ans', el => sendAnswer(el.dataset.id, el.dataset.item, el.dataset.v));
  on('inj.back', el => { (qState[el.dataset.id] = qState[el.dataset.id] || {}).back = el.dataset.item; sync(true); });
  on('inj.pain', el => {
    const me = Sel.me(); const inc = me ? choose(me) : null; if (!inc) return;
    const st = qState[inc.id] = qState[inc.id] || {}; st.pain = st.pain || {};
    st.pain[el.dataset.site] = st.pain[el.dataset.site] === el.dataset.lv ? undefined : el.dataset.lv;
    sync(true);
  });
  on('inj.pain-done', el => {
    const st = qState[el.dataset.id] || {}; const parts = Object.keys(st.pain || {}).filter(k => st.pain[k]).map(k => `${k}:${st.pain[k]}`);
    if (!parts.length) { toast("아픈 곳을 고르거나 '아픈 곳 없어요'를 눌러 주세요"); return; }
    sendAnswer(el.dataset.id, 'pain', parts.join(','));
  });
  on('inj.pain-none', el => sendAnswer(el.dataset.id, 'pain', 'none'));

  /* 가족·기록 화면의 부상 확인 요약 (위험 답 먼저, 답한 시각·기기, 확인 안 된 항목 수) */
  function injurySummary(inc, o) {
    const j = inc.injury; if (!j) return '';
    o = o || {};
    const a = j.answers || {};
    const red = new Set(j.red || []);
    const rows = Q_ORDER.filter(i => a[i]).sort((x, y) => (red.has(y) - red.has(x)))
      .map(i => `<li class="${red.has(i) ? 'is-red' : ''}">${esc(Q[i][1])}: <b>${esc(ansText(i, a[i].answer))}</b> <small>· ${UI.clock(a[i].at)} · ${esc(ON[a[i].on] || '')}</small></li>`).join('');
    const conflicts = (j.conflicts || []).map(c => `<li class="is-red">${esc(Q[c.item][1])}: <b>${esc(ansText(c.item, c.answer))}</b> <small>· 다른 기기의 답 · ${UI.clock(c.at)}</small></li>`).join('');
    const unconf = (j.unconfirmed || []).length;
    const state = { asking: '확인 중이에요', done: '확인을 마쳤어요', red_flag: '위험한 답이 있어요', incomplete: '끝까지 답하지 않았어요' }[j.state] || '';
    const headMed = a.head && ['yes', 'unknown'].includes(a.head.answer) && Object.values(inc.medShare || {}).includes('yes');
    return `<div class="ov-note ov-note--list inj-sum${o.light ? ' inj-sum--light' : ''}">${ic('stethoscope')}<div><b>부상 확인 · ${esc(state)}</b>
      ${rows || conflicts ? `<ul>${rows}${conflicts}</ul>` : '<p>아직 답이 없어요</p>'}
      ${unconf ? `<p><small>확인 안 된 항목 ${unconf}개 (답하지 않았거나 '모르겠어요')</small></p>` : ''}
      ${headMed ? '<p><b>머리를 부딪혔을 수 있고 출혈 관련 약을 복용 중이에요. 괜찮아 보여도 의료진 확인을 권해요.</b></p>' : ''}
      <p><small>본인이 답한 참고 정보예요. 진단이 아니에요.</small></p></div></div>`;
  }

  /* 사고 중 자세 (서버 posture.py, 4단계, 사용자 결정 2026-11-16): 믿을 만한 '누운 자세 확인'과 '사람을 찾지 못함'만.
     '낙상 자세 아님'은 보여 주지 않음 (누워 있어도 자주 나옴). 마지막 보고가 20초보다 오래되면 '현재 상태 미확인'.
     기립은 판별하지 않으므로 항상 '기립 상태 미확인' */
  const POSTURE_FRESH = 20 * S;
  function postureCurrent(inc) {
    const p = Sel.posture(inc) || {};
    if (!p.currentAt || FD.Store.now() - p.currentAt > POSTURE_FRESH || Sel.isTerminal(inc)) return 'unknown';
    return p.current === 'lying' || p.current === 'not_seen' ? p.current : 'unknown';
  }
  function postureLines(inc, sep) {
    const p = Sel.posture(inc) || {};
    const cur = postureCurrent(inc);
    const lines = [];
    // UX 점검 3-3 (2026-12-04): '확인'이 명령처럼 읽히지 않게, '기립'처럼 어려운 말 없이
    if (cur === 'lying') lines.push(`${UI.clock(p.currentAt)}에 누워 있는 모습이 보였어요${p.by && p.by.length && p.by[0] !== '감지 폰' ? ` (${p.by.join(', ')})` : ''}`);
    else if (cur === 'not_seen') lines.push(`${UI.clock(p.currentAt)}에 카메라가 사람을 찾지 못했어요 (누워 있어도 그럴 수 있어요)`);
    else lines.push(p.lastLyingAt ? `지금 모습은 알 수 없어요 · 마지막으로 누워 있는 모습 ${UI.clock(p.lastLyingAt)}` : '지금 모습은 알 수 없어요 (감지 뒤 자세 정보 없음)');
    if (cur !== 'unknown' && p.multi) lines.push('여러 사람이 보여 누구의 모습인지 알 수 없어요');
    lines.push('일어났는지는 앱이 알 수 없어요');
    return lines.join(sep || ' · ');
  }

  /* ---------- E-01 낙상자 ---------- */
  function viewVictim(inc, me) {
    // '괜찮아요'·'도움이 필요해요'를 누른 뒤에는 부상 질문 (위험 답이 나오면 멈추고 아래 도움 요청 화면)
    if (showQuestions(inc)) return questionView(inc);
    const h = Sel.home(inc.homeId);
    const nowT = FD.Store.now();
    const helpN = inc.helpTimes.length;
    let body = '', foot = '', cls = '';
    const btnOk = `<button class="btn btn--white-ok btn--lg" style="background:#fff;color:#1F6B45" data-action="em.ok" data-id="${inc.id}">${ic('thumbs-up')} 괜찮아요</button>`;
    // UX 점검 필7 (2026-12-04): 주 버튼은 '괜찮아요'·'도움이 필요해요' 두 개, 119는 전화 하나 (모의 신고 기록은 가족 화면에서)
    const btn119 = call119('btn--outline', inc.id);
    const btnFalse = `<button class="link-btn ov-false" data-action="em.false" data-id="${inc.id}">${ic('circle-xmark')} 잘못 감지됐어요 (넘어지지 않았어요)</button>`;
    const btnHelp = `<button class="btn btn--white btn--lg" data-action="em.help" data-id="${inc.id}">${ic('hand')} 도움이 필요해요${helpN ? ` (${helpN}회 요청함)` : ''}</button>`;

    if (inc.status === 'detected') {
      body = `<h1 class="ov__title">넘어지신 것 같아요.<br>괜찮으세요?</h1>
        <p class="ov__lead">${esc(inc.location)}에서 넘어진 것 같아요. 괜찮으면 '괜찮아요', 아니면 '도움이 필요해요'를 눌러 주세요.</p>
        ${ring(inc.detectedAt, inc.detectedAt + 60 * S, `data-secs="${inc.detectedAt + 60 * S}"`, '초 안에 응답해 주세요')}
        <p class="ov-peek">응답이 없으면 가족에게 알려요</p>
        <p class="ov__small" style="text-align:center">아프거나 움직이기 어려우면 무리하게 일어나지 마세요.</p>`;
      foot = `${btnOk}${btnHelp}${btn119}${btnFalse}`;
    } else if (inc.status === 'checking') {
      const who = Sel.person(inc.checkedBy);
      cls = 'ov--calm';
      body = `<h1 class="ov__title"><small>${esc(inc.location)} · 낙상 감지</small>${esc(who ? who.name : '가족')}님이<br>확인하고 있어요</h1>
        <p class="ov__lead">가족이 상황을 확인하고 있어요. 괜찮으시면 '괜찮아요'를 눌러 주세요.</p>`;
      foot = `${btnOk}${btn119}${btnFalse}`;
    } else {
      const red = inc.injury && inc.injury.state === 'red_flag';
      body = `${red ? `<div class="ov-alert">${ic('circle-exclamation')}<span><b>움직이지 말고 기다리세요.</b><br>가족에게 알렸어요. 위험하면 아래 버튼으로 119에 직접 전화하세요.</span></div>` : ''}
        <h1 class="ov__title">${inc.status === 'help' ? '가족에게 도움을<br>요청했어요' : '가족에게 알렸어요'}</h1>
        <p class="ov__lead">${esc(inc.location)}에서 낙상이 감지됐어요. ${inc.status === 'help' ? '가족이 곧 확인할 거예요.' : '60초 동안 응답이 없어 가족에게 알렸어요.'}${inc.selfOkAt || red ? '' : " 괜찮으시면 '괜찮아요'를 눌러 주세요."}</p>
        ${inc.status === 'help' && helpN ? `<span class="ov-state">${ic('bell')} 도움 요청 ${helpN}번째</span>` : ''}
        ${inc.autoReportAt ? `<div class="big-count"><p class="big-count__label">모의 119 자동 신고까지</p><div class="big-count__num" data-cd="${inc.autoReportAt}">--:--</div><div class="big-count__bar"><b data-bar="${inc.familyNotifiedAt},${inc.autoReportAt}"></b></div></div>
        <p class="ov__small" style="text-align:center">아무도 확인하지 않으면 모의 119에 자동으로 신고돼요.</p>` : ''}`;
      foot = (inc.selfOkAt || red ? (inc.status === 'help' ? `${btnHelp}${btn119}` : btn119)
        : inc.status === 'help' ? `${btnOk}${btnHelp}${btn119}` : `${btnOk}${btn119}`) + (red ? '' : btnFalse);
    }
    void h; void nowT;
    return wrap(cls, `${top('긴급 · 낙상 감지', { icon: 'triangle-exclamation' })}<div class="ov__body">${body}</div><div class="ov__foot">${foot}</div>`);
  }

  /* 복용 약 칸: 본인은 전체 약. 다른 사람은 그 사람이 미리 동의한 경우에만 '출혈 관련 약' 한 줄 (서버 medShare) */
  function medCell(inc, p) {
    if (!p.medicationsHidden) return `<span class="kv__v${p.medications == null ? ' muted' : ''}">${esc(UI.listLabel(p.medications))}</span>`;
    const line = FD.Meds.shareLine(inc, p.id);
    return line ? `<span class="kv__v">${esc(line)}</span>` : '<span class="kv__v muted">본인만 볼 수 있어요</span>';
  }
  /* 가족 사고 화면: 동의한 대상자의 출혈 관련 약 한 줄 (없으면 아무것도 보이지 않음) */
  function medShareNote(inc, me) {
    const lines = Object.keys(inc.medShare || {}).filter(id => id !== me.id).map(id => {
      const p = Sel.person(id); const line = FD.Meds.shareLine(inc, id);
      return p && line ? `${esc(p.name)}: ${esc(line)}` : '';
    }).filter(Boolean);
    return lines.length ? `<p class="ov-note">${ic('pills')}<span>${lines.join('<br>')}<br><small>본인이 미리 동의해 공유된 정보예요</small></span></p>` : '';
  }

  /* 가족이 할 일: 치료 지시가 아니라 일반적인 행동 안내만 (docs/PROTOTYPE_STATUS.md 의 근거) */
  const guide = () => `<div class="ov-note ov-note--list">${ic('hand-holding-heart')}<div><b>가족이 할 일</b><ol>
    <li>무리하게 일으키지 마세요.</li>
    <li>말을 걸어 의식과 호흡을 확인해 주세요.</li>
    <li>아픈 곳을 물어봐 주세요. 머리를 부딪쳤거나 움직이기 어려워하면 그대로 두고 119에 전화해 주세요.</li>
    <li>반응이 없거나 숨을 쉬지 않으면 바로 119에 전화해 주세요.</li>
  </ol></div></div>`;
  const again = inc => inc.redetections ? `<div class="ov-alert">${ic('circle-exclamation')}<span>같은 곳에서 다시 넘어짐이 감지됐어요 (${inc.redetections}번)</span></div>` : '';

  /* ---------- E-02 / E-03 / E-06 가족 ---------- */
  function viewFamily(inc, me) {
    const h = Sel.home(inc.homeId);
    const hname = Sel.homeName(h, me);
    const name = `${hname} · ${inc.location}`;
    const helpN = inc.helpTimes.length;
    const photo = `<div class="ov-photo">${UI.incidentPhoto(inc)}</div>`;
    // 경과 시간은 '감지' 기준 (바닥에 있던 시간이 아님). 자세는 감지 폰이 확인한 것만 (설계 3장, 4단계)
    const detected = `<p class="ov__small">낙상 감지 후 <span data-el="${inc.detectedAt}">--</span> 경과 (감지 ${UI.clock(inc.detectedAt)})<br>
      ${esc(postureLines(inc, '<br>')).replace(/&lt;br&gt;/g, '<br>')}</p>`;
    const btn119 = `<button class="btn btn--119" data-action="em.report-family" data-id="${inc.id}">${ic('truck-medical')} 모의 119 신고하기</button>`;
    const btnCall = `<button class="btn btn--call" data-action="em.call" data-id="${inc.id}">${ic('phone')} 넘어진 분께 전화</button>`;
    const btnMap = `<button class="btn btn--call" data-action="em.map" data-id="${inc.id}">${ic('map-location-dot')} 주소 보기</button>`;
    // UX 점검 필7 (2026-12-04): 주 버튼은 '제가 확인할게요'와 모의 119 하나 (모의 119 전화는 신고 확인 화면 안에), 전화·주소는 작게
    const contact = `<div class="btn-pair">${btnCall}${btnMap}</div>`;
    const btnFalse = `<button class="link-btn ov-false" data-action="em.false" data-id="${inc.id}">${ic('circle-xmark')} 잘못 감지됐어요</button>`;
    // '119에 말할 내용'(소방청 신고 순서)은 가족 화면에 꼭 남김 (records.js). 모의 119 전화는 신고 확인 화면 안에
    const btnScript = LIVE ? `<button class="btn btn--call" data-action="rec.script" data-id="${inc.id}">${ic('list-ol')} 119에 말할 내용</button>` : '';

    if (inc.status === 'checking') {
      const who = Sel.person(inc.checkedBy);
      const mine = inc.checkedBy === me.id;
      const lv = alertLevel(inc, me);
      // UX 점검 필5 (2026-12-04): 맡은 지 15분이 지나도 끝나지 않으면 다른 가족이 대신 맡을 수 있음 (서버도 같은 규칙)
      const stale = !mine && FD.Store.now() - inc.checkedAt >= (inc.staleAfter || 15 * 60 * S);
      const alertBox = lv > 0 || stale ? (mine
        ? `<div class="ov-alert">${ic('circle-exclamation')}<span>아직 낙상 알림이 끝나지 않았어요. 넘어진 분이 괜찮으면 알림을 끝내 주세요.<br><small>맡은 지 <span data-min="${inc.checkedAt}">--</span></small></span></div>`
        : `<div class="ov-alert">${ic('circle-exclamation')}<span>${esc(who ? who.name : '가족')}님이 확인을 맡았지만 아직 끝나지 않았어요${stale ? '. 연락이 안 되면 대신 확인해 주세요.' : ''}</span></div>`) : '';
      const body = `<span class="ov-state">${ic('user-check')} ${mine ? '내가 확인하고 있어요' : `${esc(who ? who.name : '가족')}님이 확인을 맡았어요`}</span>
        <h1 class="ov__title" style="margin-top:12px"><small>${esc(name)}</small>${mine ? '내가 확인하고<br>있어요' : `${esc(who ? who.name : '가족')}님이<br>확인하고 있어요`}</h1>
        <p class="ov__lead">낙상 감지 후 <b data-el="${inc.detectedAt}">--</b> 경과</p>
        <p class="ov__small">모의 119 자동 신고는 멈췄어요. 감지 ${UI.clock(inc.detectedAt)} · ${esc(postureLines(inc))}</p>
        ${alertBox}${again(inc)}${injurySummary(inc)}${photo}${FD.Demo ? FD.Demo.incidentButton(inc) : ''}${medShareNote(inc, me)}${guide()}`;
      const foot = `${mine ? `<button class="btn btn--white-calm btn--lg" style="background:#fff;color:var(--primary-d)" data-action="em.close" data-id="${inc.id}">${ic('circle-check')} 괜찮아요, 알림 끝내기</button>` : ''}${stale ? `<button class="btn btn--white btn--lg" data-action="em.take" data-id="${inc.id}">${ic('hand-holding-heart')} 제가 대신 확인할게요</button>` : ''}${btn119}${btnScript}${contact}${mine || stale ? btnFalse : ''}`;
      return wrap('ov--calm', `${top('낙상 알림 · 확인 중', { icon: 'user-check', close: true })}<div class="ov__body">${body}</div><div class="ov__foot">${foot}</div>`);
    }

    const isHelp = inc.status === 'help';
    const lastHelp = inc.helpTimes[helpN - 1];
    // 도움 요청이 된 이유: 본인 버튼(횟수) / 감지 폰의 '도와 주세요'·음성 '도와줘' (6단계) / 부상 확인의 위험 답
    const deviceHelp = (inc.log || []).some(l => String(l.text).includes('감지 폰에서 도움을 요청'));
    const why = helpN ? `${helpN}번째` : deviceHelp ? '감지 폰' : '부상 확인';
    const body = `<h1 class="ov__title"><small>${isHelp ? `도움 요청 (${why})` : '낙상 알림'}</small>${esc(name)}</h1>
      ${photo}${FD.Demo ? FD.Demo.incidentButton(inc) : ''}
      <p class="ov__lead" style="font-weight:700">${isHelp && helpN
        ? `본인이 '도움이 필요해요'라고 응답했어요 (낙상 감지 후 ${UI.secLabel(lastHelp - inc.detectedAt)})`
        : isHelp && deviceHelp ? '감지 폰에서 도움을 요청했어요. 확인이 필요해요.'
        : isHelp ? '부상 확인에서 위험한 답이 있었어요. 확인이 필요해요.'
        : inc.selfOkAt ? `본인이 '괜찮아요'라고 응답했어요.${inc.injury && inc.injury.state === 'asking' ? ' 부상 확인 중이에요.' : ''}`
        : '60초 동안 응답이 없었어요. 확인이 필요해요.'}</p>
      ${isHelp && helpN ? `<div class="ov-help-times" aria-label="요청 시각">${inc.helpTimes.map(t => `<span>${UI.secLabel(t - inc.detectedAt)}</span>`).join('')}</div>` : ''}
      ${inc.autoReportAt ? `<div class="big-count"><p class="big-count__label">모의 119 자동 신고까지</p><div class="big-count__num" data-cd="${inc.autoReportAt}">--:--</div><div class="big-count__bar"><b data-bar="${inc.familyNotifiedAt},${inc.autoReportAt}"></b></div></div>` : ''}
      ${detected}
      ${injurySummary(inc)}
      ${inc.autoReportAt ? `<p class="ov-note">${ic('clock')}<span>3분 안에 가족 누구도 '제가 확인할게요'를 누르지 않으면 모의 119에 자동으로 신고해요. 실제 119에는 연락되지 않아요.</span></p>` : ''}
      ${medShareNote(inc, me)}${guide()}`;
    const foot = `<button class="btn btn--white btn--lg" data-action="em.take" data-id="${inc.id}">${ic('hand-holding-heart')} 제가 확인할게요</button>${btn119}${btnScript}${contact}${btnFalse}`;
    return wrap('', `${top(isHelp ? '긴급 · 도움 요청' : '긴급 · 낙상 알림', { close: true })}<div class="ov__body">${body}</div><div class="ov__foot">${foot}</div>`);
  }
  on('em.min', () => { const me = Sel.me(); const inc = choose(me); if (inc) { (mem[inc.id] = mem[inc.id] || {}).min = true; mem[inc.id].lvl = alertLevel(inc, me); } sync(true); });

  /* ---------- E-04 대상자 선택 ---------- */
  function viewPick(inc, me) {
    const h = Sel.home(inc.homeId);
    const vs = victims(inc);
    const rec = inc.recognizedId && vs.find(p => p.id === inc.recognizedId);
    const sel = flow.selected[0];
    return wrap('ov--dark', `${top('모의 119 신고', { back: true })}<div class="ov__body">
      <h1 class="ov__title">${rec ? '낙상 대상자를<br>확인해주세요' : '낙상 대상자가<br>누구인가요?'}</h1>
      <p class="ov__lead">${rec ? `${esc(rec.name)}님이 아니라면 낙상 대상자를 선택해주세요` : `${esc(Sel.homeName(h, me))}에 감지 대상자가 ${vs.length}명 있어요.`}</p>
      <div class="pick-list" role="radiogroup" aria-label="낙상 대상자">${vs.map(p => `<button class="pick${sel === p.id ? ' is-on' : ''}" role="radio" aria-checked="${sel === p.id}" data-action="em.pick" data-id="${p.id}">
        ${LIVE ? `<span class="pick__ph pick__ph--av">${UI.avatar(p, 'lg')}</span>` : `<span class="pick__ph">${UI.maskPhoto(inc.id + p.id, { small: true })}</span>`}
        <span class="pick__main"><span class="pick__name">${esc(p.name)}${rec && rec.id === p.id ? ' <span class="tag tag--primary">앱이 고른 분</span>' : ''}</span><span class="pick__addr">${esc(UI.addr(h))}</span></span>
        <span class="pick__ck">${ic('check')}</span></button>`).join('')}</div>
      <button class="link-btn" style="margin-top:14px;align-self:center;font-size:16px" data-action="em.unknown">잘 모르겠어요</button>
      <p class="ov-peek">잘 모르겠어요를 누르면 이 집의 감지 대상자 ${vs.length}명의 정보가 모두 신고에 포함돼요.</p>
    </div><div class="ov__foot"><button class="btn btn--white btn--lg" ${sel ? '' : 'aria-disabled="true" disabled'} data-action="em.pick-next">선택하고 다음</button></div>`);
  }
  on('em.pick', el => { if (flow) { flow.selected = [el.dataset.id]; flow.unknown = false; sync(true); } });
  on('em.pick-next', () => { if (flow && flow.selected.length) { flow.step = 'confirm'; sync(true); } });
  on('em.unknown', () => { const inc = Sel.incident(flow.id); flow.selected = victims(inc).map(p => p.id); flow.unknown = true; flow.step = 'confirm'; sync(true); });

  /* ---------- E-05 119 신고 확인 ---------- */
  function viewConfirm(inc, me) {
    const h = Sel.home(inc.homeId);
    const people = flow.selected.map(id => Sel.person(id)).filter(Boolean);
    // 현관: 실제 출입 방식과 등록 여부만 (비밀번호 값은 화면에 없음, 실제 전달 기능 없음)
    const ent = kind => { const e = UI.entrance(h, kind);
      const v = e.registered ? `<span class="tag tag--ok">${ic('lock')} 등록됨</span>` : e.needsInput ? `<span class="muted">${e.method ? '미등록' : '미설정'}</span>` : esc(e.label);
      return `<div class="kv__row"><span class="kv__k">${e.name}</span><span class="kv__v">${v}</span></div>`; };
    return wrap('ov--dark', `${top('모의 119 신고 확인', { back: true })}<div class="ov__body">
      <h1 class="ov__title" style="font-size:24px">119에 말할 내용을<br>확인해 주세요</h1>
      <p class="ov__lead">모의 119 신고는 앱에 기록만 남아요. 실제 119에는 연락되지 않으니 위급하면 직접 전화해 주세요.</p>
      <div class="confirm-doc">
        <h3>위치</h3>
        <div class="kv"><div class="kv__row"><span class="kv__k">주소</span><span class="kv__v${h.address ? '' : ' muted'}">${esc(UI.addr(h))}</span></div>
          ${ent('central')}${ent('door')}
          <div class="kv__row"><span class="kv__k">낙상 위치</span><span class="kv__v">${esc(inc.location)}</span></div></div>
        <h3 style="margin-top:6px">낙상 대상자 ${people.length > 1 ? `(${people.length}명 모두 포함)` : ''}</h3>
        ${people.map(p => `<div class="person-block"><h4>${esc(p.name)}</h4><div class="kv">
          <div class="kv__row"><span class="kv__k">생년월일</span><span class="kv__v${p.birth ? '' : ' muted'}">${p.birth ? UI.birthLabel(p.birth) : '미등록'}</span></div>
          <div class="kv__row"><span class="kv__k">지병</span><span class="kv__v${p.conditions == null ? ' muted' : ''}">${esc(UI.listLabel(p.conditions))}</span></div>
          <div class="kv__row"><span class="kv__k">복용 약</span>${medCell(inc, p)}</div></div></div>`).join('')}
        ${inc.injury ? `<h3 style="margin-top:6px">부상 확인 (본인 답)</h3>${injurySummary(inc, { light: true })}` : ''}
        <div class="confirm-doc__msg"><b>119에 보낼 문구</b>낙상이 감지되어 구급 출동을 요청합니다. 위치와 환자 정보는 아래와 같습니다.</div>
      </div>
    </div><div class="ov__foot"><button class="btn btn--119-dark btn--lg" data-action="em.send" data-id="${inc.id}">${ic('paper-plane')} 모의 119 신고 기록 남기기</button>${call119('btn--white', inc.id)}</div>`);
  }
  on('em.send', async () => {
    if (!flow) return;
    const me = Sel.me(); const id = flow.id, sel = flow.selected.slice();
    flow = null;
    run(() => Act.report(id, me.id, sel), null, '이미 모의 119에 신고됐거나 끝난 사고예요');
  });

  /* ---------- E-07 신고 완료 / 종료 ---------- */
  function viewEnded(inc, me) {
    const h = Sel.home(inc.homeId); const name = `${Sel.homeName(h, me)} · ${inc.location}`;
    const by = Sel.person(inc.closedBy);
    let cls = 'ov--ended', icon = 'circle-check', title = '', lead = '', time = '', badge = '낙상 알림 끝남';
    if (inc.status === 'reported') {
      cls = 'ov--dark'; icon = 'truck-medical'; badge = '모의 119 신고됨';
      if (inc.result === 'auto_reported') { title = '모의 119에 자동으로<br>신고됐어요'; lead = '아무도 확인하지 않아 모의 119에 자동으로 신고했어요.'; }
      else { const r = Sel.person(inc.reportedBy); title = '모의 119에 신고됐어요'; lead = `${esc(r ? r.name : '가족')}님이 모의 119에 신고했어요.`; }
      time = `신고 시각 ${UI.clock(inc.reportedAt || inc.closedAt)}`;
    } else if (inc.falseAlarm) {
      const fb = Sel.person(inc.falseAlarmBy);
      icon = 'circle-xmark'; title = '잘못 감지된<br>알림이었어요'; lead = `${esc(fb ? fb.name : '가족')}님이 넘어지지 않았다고 알림을 끝냈어요.`; time = `끝낸 시각 ${UI.clock(inc.closedAt)}`;
    } else if (inc.result === 'self') {
      title = `${esc(by ? by.name : '본인')}님이<br>괜찮다고 응답했어요`; lead = '본인이 괜찮다고 응답해서 낙상 알림이 끝났어요.'; time = `끝낸 시각 ${UI.clock(inc.closedAt)}`;
    } else {
      title = `${esc(by ? by.name : '가족')}님이<br>괜찮은 것을 확인했어요`; lead = '상황을 확인하고 낙상 알림을 끝냈어요.'; time = `끝낸 시각 ${UI.clock(inc.closedAt)}`;
    }
    return wrap(cls, `${top(badge, { icon })}<div class="ov__body">
      <div class="ov-big-ic">${ic(icon)}</div>
      <h1 class="ov__title"><small>${esc(name)}</small>${title}</h1>
      <p class="ov__lead">${lead}</p>
      <span class="ov-state">${ic('clock')} ${time}</span>
      ${inc.status === 'reported' ? `<p class="ov-note">${ic('shield-halved')}<span>모의 119 신고라 실제 119에는 연락되지 않았어요. 위급하면 119에 직접 전화하세요.</span></p>` : ''}
      <div class="ov-photo">${UI.incidentPhoto(inc)}</div>
      <p class="ov__small">낙상 감지 ${UI.dateTime(inc.detectedAt)}</p>
    </div><div class="ov__foot">${inc.status === 'reported' ? call119('btn--white btn--lg', inc.id) : ''}<button class="btn btn--white btn--lg" style="color:#1d2f35" data-action="em.dismiss" data-id="${inc.id}">닫기</button></div>`);
  }
  on('em.dismiss', el => run(() => Act.dismiss(el.dataset.id, Sel.meId())));

  /* ---------- 동작 ---------- */
  /* 테스트 모드는 바로 결과(true/false), 실제 모드는 서버 응답을 기다림 (Promise).
     false = 이미 끝났거나 다른 가족이 먼저 처리함 → 최신 상태로 다시 그림 */
  async function run(fn, done, failMsg) {
    let ok;
    try { ok = await fn(); } catch (e) { UI.showError(e); sync(true); return false; }
    if (ok === false) { if (failMsg || LIVE) toast(failMsg || '이미 다른 가족이 처리했거나 종료된 사고예요'); }
    else if (done) done();
    sync(true);
    return ok;
  }
  on('em.ok', el => run(() => Act.selfOk(el.dataset.id, Sel.meId())));
  on('em.help', el => {
    const inc = Sel.incident(el.dataset.id); const n = inc ? inc.helpTimes.length + 1 : 1;
    run(() => Act.selfHelp(el.dataset.id, Sel.meId()), () => toast(n > 1 ? `가족에게 ${n}번째로 요청했어요` : '가족에게 도움을 요청했어요'));
  });
  on('em.take', el => run(() => Act.takeOver(el.dataset.id, Sel.meId())));
  on('em.close', async el => {
    const ok = await UI.confirm({ title: '낙상 알림을 끝낼까요?', body: '넘어진 분이 괜찮은 것을 확인했다면 끝내 주세요. 낙상 기록에 남아요.', ok: '끝내기', cancel: '취소', top: true });
    if (ok) run(() => Act.closeChecked(el.dataset.id, Sel.meId()));
  });
  /* '잘못 감지됐어요' (UX 점검 권1, 2026-12-04): 넘어지지 않았을 때 바로 끝냄. 다른 가족에게 알리고 낙상 뒤 확인은 하지 않음 */
  on('em.false', async el => {
    const ok = await UI.confirm({ title: '잘못 감지된 알림인가요?', body: '실제로 넘어지지 않았다면 알림을 끝내요. 다른 가족에게도 알리고, 낙상 기록에 "잘못 감지"로 남아요.', ok: '네, 넘어지지 않았어요', cancel: '취소', top: true });
    if (ok) run(() => Act.falseAlarm(el.dataset.id, Sel.meId()), () => toast('잘못 감지된 알림으로 끝냈어요'));
  });
  on('em.report-self', el => { flow = { id: el.dataset.id, step: 'confirm', selected: [Sel.meId()], unknown: false, from: 'self' }; sync(true); });
  on('em.report-family', el => {
    const inc = Sel.incident(el.dataset.id); const vs = victims(inc);
    if (vs.length === 1) flow = { id: inc.id, step: 'confirm', selected: [vs[0].id], unknown: false, from: 'family' };
    else flow = { id: inc.id, step: 'pick', selected: inc.recognizedId && vs.some(p => p.id === inc.recognizedId) ? [inc.recognizedId] : [], unknown: false, from: 'family' };
    sync(true);
  });
  on('em.back', () => {
    if (!flow) return;
    const inc = Sel.incident(flow.id); const vs = inc ? victims(inc) : [];
    if (flow.step === 'confirm' && flow.from === 'family' && vs.length > 1) { flow.step = 'pick'; flow.unknown = false; }
    else flow = null;
    sync(true);
  });
  on('em.call', el => {
    const inc = Sel.incident(el.dataset.id); const vs = victims(inc);
    if (vs.length === 1) { location.href = 'tel:' + vs[0].phone.replace(/\D/g, ''); return; }
    UI.openSheet({ title: '누구에게 전화할까요?', top: true, html: `<div class="card">${vs.map(p => `<a class="row" href="tel:${esc(p.phone.replace(/\D/g, ''))}">${UI.avatar(p)}<span class="row__main"><span class="row__title">${esc(p.name)}</span><span class="row__sub">${esc(p.phone)}</span></span>${ic('phone')}</a>`).join('')}</div>` });
  });
  on('em.map', el => {
    const inc = Sel.incident(el.dataset.id); const h = Sel.home(inc.homeId);
    UI.openSheet({ title: '낙상 위치', top: true, html: `
      <div class="card card--pad"><p class="label">${esc(Sel.homeName(h, Sel.me()))} · ${esc(inc.location)}</p>
        <p style="font-weight:800;font-size:18px">${esc(UI.addr(h))}</p></div>
      ${h.address ? `<div class="btn-pair" style="margin-top:14px"><a class="btn btn--primary" target="_blank" rel="noopener" href="https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(h.address)}">${ic('map-location-dot')} 지도 열기</a>
        <button class="btn btn--soft" data-action="em.copy-addr" data-addr="${esc(h.address)}">${ic('copy')} 주소 복사</button></div>` : '<div class="notice notice--warn" style="margin-top:14px">등록된 주소가 없어요. 낙상자에게 직접 전화해 위치를 확인해 주세요.</div>'}` });
  });
  on('em.copy-addr', el => UI.copy(el.dataset.addr, '주소를 복사했어요'));

  /* ---------- 렌더 ---------- */
  function render(force) {
    const el = root(); if (!el) return;
    const me = Sel.me();
    let inc = me ? choose(me) : null;
    if (flow && (!inc || inc.id !== flow.id || Sel.isTerminal(inc))) flow = null;
    let html = '', sig = 'none';
    if (inc) {
      const role = Sel.roleIn(inc, me);
      let view;
      if (Sel.isTerminal(inc)) view = 'ended';
      else if (flow) view = flow.step;
      else view = role === 'victim' ? 'victim' : 'family';
      const inj = inc.injury ? [inc.injury.state, inc.injury.next, Object.keys(inc.injury.answers || {}).length, JSON.stringify(qState[inc.id] || {}), ownPhoneDue(inc)].join(':') : '';
      const ps = Sel.posture(inc);
      const pos = ps ? [postureCurrent(inc), ps.currentAt, ps.lastLyingAt, ps.multi].join(':') : '';
      sig = [inc.id, view, inc.status, inc.helpTimes.length, inc.checkedBy, alertLevel(inc, me), flow ? flow.selected.join(',') + flow.unknown : '', me.id, inc.closedAt, inc.reportedBy, inc.selfOkAt, inj, pos].join('|');
      if (force || sig !== lastSig) {
        html = view === 'victim' ? viewVictim(inc, me) : view === 'family' ? viewFamily(inc, me) : view === 'pick' ? viewPick(inc, me) : view === 'confirm' ? viewConfirm(inc, me) : viewEnded(inc, me);
      }
    }
    if (sig !== lastSig || force) {
      const prevScroll = el.firstElementChild ? el.firstElementChild.scrollTop : 0;
      const same = el.dataset.sigBase === sig.split('|').slice(0, 2).join('|');
      el.innerHTML = html;
      el.dataset.sigBase = sig.split('|').slice(0, 2).join('|');
      if (same && el.firstElementChild) { el.firstElementChild.style.animation = 'none'; el.firstElementChild.scrollTop = prevScroll; }
      lastSig = sig;
      UI.lockBody(false);
    }
    UI.tick(el);
  }
  function sync(force) { render(force); FD.Router.refresh(); }

  FD.Emergency = {
    open(id) { const m = mem[id] = mem[id] || {}; m.min = false; sync(true); },
    render, sync, injurySummary, Q, ansText, postureLines,
    reset() { flow = null; lastSig = ''; }
  };
})();
