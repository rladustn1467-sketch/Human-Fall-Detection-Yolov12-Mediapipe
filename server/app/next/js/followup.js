/* ------------------------------------------------------------------
 * followup.js — 낙상 뒤 24·48·72시간 확인 (5-1단계, 서버 followups.py)
 *
 *   홈 카드: 추적 중인 사고마다 다음 확인 시각, '지금 확인하기', '증상이 생겼어요', '다 나았어요'
 *   /followup/:id : 한 번의 확인 (누가 넘어졌는지 → 머리 부딪힘 → 위험 신호 → 아픈 곳 → 비교 → 평소 생활 → 진료)
 *   결과: 위험 신호 → '지금 바로 진료가 필요해요' (119 직접 전화 버튼), 오늘 진료 권유, 기록만
 *   가족도 대신 답할 수 있음 (누가·어느 폰에서 답했는지 서버가 기록). 참고용이며 진단이 아님.
 * 실제 모드(LIVE)에서만 (테스트 모드 데이터에는 추적이 없음).
 * ------------------------------------------------------------------ */
(function () {
  const FD = (window.FD = window.FD || {});
  const UI = FD.UI;
  const R = FD.Router;
  const { esc, ic, on, toast } = UI;
  const { Sel, Act } = FD.Store;
  const LIVE = FD.MODE === 'live';

  // 위험 신호 문구 (질병관리청·서울아산병원·서울대병원 근거, research_notes/.../step5_followup_wording.md)
  const RED = {
    headache_worse: '머리가 점점 더 아파요',
    vomit: '토한 적이 있어요',
    nausea: '속이 계속 메슥거려요',
    drowsy: '자꾸 잠이 오거나, 깨우기 힘들다는 말을 들었어요',
    confused: '말이 어눌해지거나 헷갈리거나, 평소와 다르게 행동한다는 말을 들었어요',
    weak_side: '한쪽 팔이나 다리에 힘이 빠지거나 저려요',
    seizure: '몸이 떨리며 경련(발작)이 있었어요',
    vision: '물체가 두 개로 보이거나, 잘 안 보이거나, 잘 안 들려요',
    leg: '다리에 힘을 주고 서기 어렵거나, 한쪽 다리가 짧아 보이거나 바깥으로 돌아가 있어요',
    urine: '소변 색이 콜라처럼 진한 갈색이에요'
  };
  const SITE = { head: '머리', neck_back: '목·허리', hip_leg: '엉덩이·다리', arm: '팔' };
  const LV = { little: '조금', much: '많이' };
  const CMP = { better: '좋아짐', same: '같음', worse: '나빠짐' };
  const CARE = { er: '응급실', clinic: '병원·의원', not_yet: '아직' };
  const PHASE = p => (p === 99 ? '한 번 더 확인' : `${p}시간 확인`);
  const END = { recovered: '회복으로 마침', symptoms_left: '증상이 남은 채 마침', unconfirmed: '확인 안 된 것이 있어 마침',
    self: "'다 나았어요'로 마침", not_a_fall: "'넘어지지 않았어요'로 마침" };
  const REASON = { worse: '전보다 나빠진 곳이 있어요', new_site: '새로 아픈 곳이 생겼어요', much_first: '많이 아픈 곳이 있어요',
    head_bleeding_med: '머리를 부딪혔고 출혈 관련 약을 드시고 있어요', not_better: '72시간이 지나도 아픈 곳이 그대로예요' };
  // 끝날 때 늘 보여 주는 안내 (설계 5장 ⑥)
  const FINAL = '확인을 마칩니다. 이 확인은 진단이 아니며 이상이 없음을 보장하지 않습니다. 앞으로 몇 주 안에 두통이 심해지거나, '
    + '말·행동이 이상하거나, 한쪽 힘이 빠지거나, 걸음이 불안해지면 바로 진료를 받으세요. 1~2주가 지나도 걷기 힘들거나 아픈 곳이 '
    + '낫지 않으면 진료를 받으세요. 넘어진 일은 다음 진료 때 꼭 알려 주세요.';
  const name = id => { const p = Sel.person(id); return p ? p.name : '넘어진 분'; };
  // 받침이 있으면 '이', 없으면 '가' (팔이, 머리가)
  const iGa = w => { const c = String(w).charCodeAt(String(w).length - 1); return c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28 ? '이' : '가'; };
  const tracked = () => Sel.history().filter(x => x.tracking);
  const dueCheck = x => (x.tracking && x.tracking.state === 'active' ? x.tracking.checks.find(c => c.status === 'due') : null);
  const nextCheck = x => (x.tracking ? x.tracking.checks.find(c => c.status === 'scheduled') : null);

  /* ---------- 홈 카드 ---------- */
  function homeCards(me) {
    if (!LIVE || !me) return '';
    const list = tracked().filter(x => x.groupId === me.groupId && x.tracking.state === 'active');
    return list.map(x => {
      const t = x.tracking; const due = dueCheck(x); const next = nextCheck(x);
      const who = t.subjectId ? (t.subjectId === me.id ? '나' : `${esc(name(t.subjectId))}님`) : '넘어진 분';
      const cared = t.checks.some(c => c.answers && ['er', 'clinic'].includes(c.answers.care));
      return `<section class="fu-card${due ? ' fu-card--due' : ''}" aria-label="낙상 뒤 확인">
        <p class="fu-card__head">${ic('stethoscope')} ${who === '나' ? '내' : who + '의'} 낙상 뒤 확인</p>
        <p class="fu-card__sub">${UI.dateTime(x.detectedAt)} 낙상 · ${esc(x.location || '')}</p>
        ${cared ? '<p class="fu-card__note">의사 안내를 먼저 따르세요. 이 확인은 보조용이에요.</p>' : ''}
        ${due ? `<p class="fu-card__now">${due.phase === 99 ? '한 번 더 확인할 때예요' : `${due.phase}시간 뒤 확인할 때예요`}${t.subjectId && t.subjectId !== me.id ? ' (대신 답할 수 있어요)' : ''}</p>
          <button class="btn btn--primary btn--block" data-action="fu.open" data-id="${due.id}">${ic('clipboard-check')} 지금 확인하기</button>`
          : next ? `<p class="fu-card__sub">다음 확인: ${UI.dateTime(next.dueAt)} (${PHASE(next.phase)})</p>` : ''}
        <div class="btn-pair" style="margin-top:10px">
          <button class="btn btn--soft" data-action="fu.symptom" data-id="${esc(x.id)}">${ic('triangle-exclamation')} 증상이 생겼어요</button>
          <button class="btn btn--ghost" data-action="fu.recovered" data-id="${esc(x.id)}">${ic('circle-check')} 다 나았어요</button></div>
        <button class="link-btn link-btn--muted" style="margin-top:8px" data-action="fu.notfall" data-id="${esc(x.id)}">실제로 넘어지지 않았어요 (잘못 감지)</button>
      </section>`;
    }).join('');
  }

  /* ---------- 한 번의 확인 ---------- */
  const draft = {};   // 확인별 입력 중인 답 { step, who, head, red: Set, pain: {}, cmp: {}, daily, care, uid }
  const newUid = () => (window.crypto && crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(36).slice(2, 12));
  function find(fid) {
    for (const x of tracked()) {
      const c = x.tracking.checks.find(k => String(k.id) === String(fid));
      if (c) return { x, c };
    }
    return null;
  }
  function steps(q) {
    return [q.askWho && 'who', q.askHead && 'head', q.askLongLie && 'longlie', 'red', 'pain', ...q.compare.map(c => 'cmp:' + c.site), 'daily', 'care'].filter(Boolean);
  }
  function choice(action, opts, cur) {
    return `<div class="fu-choices">${Object.keys(opts).map(k => `<button class="btn btn--lg ${cur === k ? 'btn--primary' : 'btn--ghost'}" data-action="${action}" data-v="${k}">${esc(opts[k])}</button>`).join('')}</div>`;
  }
  function stepView(f, st, q, d) {
    const x = f.x;
    if (st === 'who') {
      const people = Sel.targets(x.homeId).length ? Sel.targets(x.homeId) : Sel.people(Sel.me().groupId);
      return `<h2 class="fu-q">누가 넘어지셨나요?</h2>${choice('fu.who', Object.fromEntries(people.map(p => [p.id, p.name])), d.who)}
        <button class="link-btn link-btn--muted" style="margin-top:14px" data-action="fu.notfall" data-id="${esc(x.id)}">아무도 넘어지지 않았어요 (잘못 감지)</button>`;
    }
    if (st === 'head') return `<h2 class="fu-q">넘어질 때 머리를 부딪히셨나요?</h2><p class="fu-hint">넘어진 직후에 확인되지 않아 여쭤봐요.</p>${choice('fu.head', { yes: '네', no: '아니요', unknown: '모르겠어요' }, d.head)}`;
    if (st === 'longlie') return `<h2 class="fu-q">넘어진 뒤 혼자 일어나기까지 1시간 넘게 걸렸나요?</h2><p class="fu-hint">의사가 보는 진료용 기록에 쓰여요.</p>${choice('fu.longlie', { yes: '네', no: '아니요', unknown: '모르겠어요' }, d.longLie)}`;
    if (st === 'red') {
      return `<h2 class="fu-q">지금 아래 중 해당하는 것이 있나요?</h2><p class="fu-hint">해당하는 것을 모두 누르고 '다음'을 눌러 주세요. 없으면 '없어요'를 눌러 주세요.</p>
        <div class="fu-checks">${q.redFlags.map(k => `<button class="fu-check${d.red.has(k) ? ' is-on' : ''}" data-action="fu.red" data-v="${k}" aria-pressed="${d.red.has(k)}">${d.red.has(k) ? ic('square-check') : '<i class="fa-regular fa-square" aria-hidden="true"></i>'} ${esc(RED[k] || k)}</button>`).join('')}</div>
        <div class="btn-pair" style="margin-top:12px"><button class="btn btn--ghost btn--lg" data-action="fu.red-none">없어요</button>
          <button class="btn btn--primary btn--lg" data-action="fu.next" ${d.red.size ? '' : 'disabled'}>다음</button></div>`;
    }
    if (st === 'pain') {
      return `<h2 class="fu-q">지금 아픈 곳이 있나요?</h2>
        <div class="fu-pain">${Object.keys(SITE).map(s => `<div class="fu-pain__row"><span>${SITE[s]}</span>${Object.keys(LV).map(l =>
          `<button class="btn ${d.pain[s] === l ? 'btn--primary' : 'btn--ghost'}" data-action="fu.pain" data-site="${s}" data-lv="${l}" aria-pressed="${d.pain[s] === l}" aria-label="${SITE[s]} ${LV[l]}">${LV[l]}</button>`).join('')}</div>`).join('')}</div>
        <div class="btn-pair" style="margin-top:12px"><button class="btn btn--ghost btn--lg" data-action="fu.pain-none">아픈 곳 없어요</button>
          <button class="btn btn--primary btn--lg" data-action="fu.next" ${Object.keys(d.pain).filter(k => k !== 'none').length ? '' : 'disabled'}>다음</button></div>`;
    }
    if (st.startsWith('cmp:')) {
      const todo = q.compare.find(c => c.site === st.slice(4));
      return `<h2 class="fu-q">${q.compareWith === 'fall' ? '낙상 당시' : '지난 확인 때'} ${SITE[todo.site]}${iGa(SITE[todo.site])} ${LV[todo.level]} 아프다고 하셨어요. 지금은 어떤가요?</h2>
        ${choice('fu.cmp', CMP, d.cmp[todo.site])}<input type="hidden" id="fu-cmp-site" value="${todo.site}">`;
    }
    if (st === 'daily') return `<h2 class="fu-q">걷기·화장실·잠이 평소와 같나요?</h2>${choice('fu.daily', { yes: '네, 평소와 같아요', no: '아니요, 달라요' }, d.daily)}`;
    if (st === 'care') return `<h2 class="fu-q">넘어진 뒤 진료를 받으셨나요?</h2>${choice('fu.care', CARE, d.care)}`;
    return '';
  }
  function checkPage(fid) {
    const f = find(fid);
    if (!f) return `${UI.subHeader('낙상 뒤 확인')}<div class="empty" style="margin-top:60px">확인을 찾을 수 없어요</div>`;
    const me = Sel.me();
    if (f.c.status !== 'due' || !f.c.questions) return `${UI.subHeader('낙상 뒤 확인')}<div class="page page--tight">${resultView(f)}</div>`;
    const q = f.c.questions;
    const d = draft[fid] = draft[fid] || { step: 0, red: new Set(), pain: {}, cmp: {}, uid: newUid() };
    const list = steps(q);
    const st = list[Math.min(d.step, list.length - 1)];
    const proxy = f.x.tracking.subjectId && f.x.tracking.subjectId !== me.id;
    return `${UI.subHeader(PHASE(f.c.phase))}<div class="page page--tight fu-page">
      ${proxy ? `<p class="notice">${ic('user-group')} ${esc(name(f.x.tracking.subjectId))}님 대신 답하고 있어요. 직접 물어보고 답해 주세요.</p>` : ''}
      ${q.cared ? '<p class="notice">의사 안내를 먼저 따르세요. 이 확인은 보조용이에요.</p>' : ''}
      <p class="fu-progress">${d.step + 1} / ${list.length}</p>
      ${stepView(f, st, q, d)}
      ${d.step > 0 ? `<button class="link-btn" style="margin-top:16px" data-action="fu.back">${ic('arrow-left')} 이전</button>` : ''}
      <p class="rec-small" style="margin-top:18px">참고용 확인이에요. 진단이 아니에요. 위급하면 바로 119에 전화하세요.</p></div>`;
  }
  R.register('/followup/:id', p => checkPage(p.id), { parent: '/', live: true });
  const cur = () => { const m = /^\/followup\/(\d+)/.exec(R.path()); return m ? m[1] : null; };
  const rerender = () => R.go(R.path(), { replace: true });
  function advance(fid) {
    const f = find(fid); const d = draft[fid]; const list = steps(f.c.questions);
    if (d.step < list.length - 1) { d.step++; rerender(); return; }
    submit(fid);
  }
  on('fu.open', el => R.go('/followup/' + el.dataset.id));
  on('fu.back', () => { const d = draft[cur()]; if (d && d.step > 0) { d.step--; rerender(); } });
  on('fu.next', () => advance(cur()));
  on('fu.who', el => { draft[cur()].who = el.dataset.v; advance(cur()); });
  on('fu.head', el => { draft[cur()].head = el.dataset.v; advance(cur()); });
  on('fu.longlie', el => { draft[cur()].longLie = el.dataset.v; advance(cur()); });
  on('fu.red', el => { const s = draft[cur()].red; s.has(el.dataset.v) ? s.delete(el.dataset.v) : s.add(el.dataset.v); rerender(); });
  on('fu.red-none', () => { draft[cur()].red.clear(); advance(cur()); });
  on('fu.pain', el => { const p = draft[cur()].pain; delete p.none; p[el.dataset.site] === el.dataset.lv ? delete p[el.dataset.site] : (p[el.dataset.site] = el.dataset.lv); rerender(); });
  on('fu.pain-none', () => { draft[cur()].pain = { none: true }; advance(cur()); });
  on('fu.cmp', el => {
    const fid = cur(); const d = draft[fid];
    d.cmp[document.getElementById('fu-cmp-site').value] = el.dataset.v;
    advance(fid);
  });
  on('fu.daily', el => { draft[cur()].daily = el.dataset.v; advance(cur()); });
  on('fu.care', el => { draft[cur()].care = el.dataset.v; advance(cur()); });

  async function submit(fid) {
    const d = draft[fid];
    if (d.sending) return;   // 두 번 눌러도 한 번만 (2026-11-23 점검)
    d.sending = true;
    const pain = d.pain.none ? 'none' : Object.keys(d.pain).map(s => `${s}:${d.pain[s]}`).join(',');
    const answers = { redFlags: [...d.red], pain, compare: d.cmp, daily: d.daily, care: d.care };
    if (d.head) answers.head = d.head;
    if (d.longLie) answers.longLie = d.longLie;
    try {
      const r = await Act.answerFollowup(fid, answers, d.uid, d.who);
      delete draft[fid];
      rerender();
      if (r && r.result === 'ok') toast('기록했어요', 'ok');
    } catch (e) { d.sending = false; UI.showError(e); }
  }

  /* ---------- 결과 ---------- */
  function nowView(x) {
    return `<div class="fu-alert fu-alert--now">${ic('triangle-exclamation')}<div><b>지금 바로 진료가 필요해요</b>
      <p>위험 신호가 있어요. 가족에게 알렸어요. 혼자 움직이지 말고, 위급하면 바로 119에 전화하세요.</p></div></div>
      <button type="button" class="btn btn--119 btn--block btn--lg" data-call119="${esc(x.id)}" style="margin-top:12px">${ic('phone')} 모의 119 전화</button>`;
  }
  function resultView(f) {
    const { x, c } = f;
    const t = x.tracking;
    let body = '';
    if (c.result === 'now') body = nowView(x);
    else if (c.result === 'today') body = `<div class="fu-alert fu-alert--today">${ic('hospital')}<div><b>오늘 진료를 받아 보세요</b>
        <p>${c.reasons.map(r => esc(REASON[r] || r)).join(' · ')}. 가족에게도 알렸어요.</p></div></div>`;
    else if (c.status === 'answered') body = `<p class="notice notice--ok">${ic('circle-check')} 기록했어요. 이상이 생기면 '증상이 생겼어요'를 눌러 주세요.</p>`;
    else body = `<p class="notice">${c.status === 'missed' ? '이 확인에는 답이 없었어요.' : '지금은 답할 수 없는 확인이에요.'}</p>`;
    const next = nextCheck(x);
    return `${body}${t.state === 'active' && next ? `<p class="rec-small" style="margin-top:12px">다음 확인: ${UI.dateTime(next.dueAt)} (${PHASE(next.phase)})</p>` : ''}
      ${t.state === 'ended' ? `<p class="fu-final">${esc(FINAL)}</p>` : ''}
      <button class="btn btn--ghost btn--block" style="margin-top:14px" data-action="fu.home">홈으로</button>`;
  }
  on('fu.home', () => R.go('/'));

  /* ---------- 증상이 생겼어요 · 다 나았어요 · 넘어지지 않았어요 ---------- */
  /* 2026-12-03 사용자 요청: 누르자마자 가족에게 알리지 않고, 먼저 어떤 증상인지 고른 뒤
     위험 증상이면 '지금 바로 진료' + 119 직접 전화·가족에게 알리기, 그 밖의 불편함이면 '오늘 진료' + 가족에게 알리기.
     가족 알림(Act.followupSymptom)은 '가족에게 알리기'를 눌렀을 때만 */
  on('fu.symptom', el => {
    const id = el.dataset.id;
    const picked = new Set();
    let other = false, notified = false;
    const step1 = () => `<p class="fu-sym__lead">해당하는 증상을 모두 눌러 주세요. <b>하나라도 있으면 바로 진료가 필요해요.</b></p>
      <div class="fu-checks">${Object.entries(RED).map(([k, t]) => `<button class="fu-check${picked.has(k) ? ' is-on' : ''}" data-action="fu.sym" data-v="${k}" aria-pressed="${picked.has(k)}">
        ${ic(picked.has(k) ? 'square-check' : 'square')}<span>${esc(t)}</span></button>`).join('')}
        <button class="fu-check fu-check--mild${other ? ' is-on' : ''}" data-action="fu.sym-other" aria-pressed="${other}">${ic(other ? 'square-check' : 'square')}<span>그 밖에 아프거나 불편한 곳이 있어요</span></button></div>
      <div class="fu-sym__foot"><button class="btn btn--primary btn--lg btn--block" data-action="fu.sym-next">다음</button>
        <p class="rec-small" style="text-align:center;margin-top:10px">위급하면 고르지 말고 바로 119에 전화하세요.</p></div>`;
    const notifyBtn = () => (notified
      ? `<button class="btn btn--ghost btn--lg btn--block" disabled>${ic('circle-check')} 가족에게 알렸어요</button>`
      : `<button class="btn btn--primary btn--lg btn--block" data-action="fu.sym-notify">${ic('bell')} 가족에게 알리기</button>`);
    // 고른 증상: 다른 카드처럼 아이콘 원 + 한 줄씩
    const pickedList = (icon, cls, items) => `<p class="fu-sym__label">고른 증상 ${items.length}개</p>
      <div class="fu-picked">${items.map(t => `<div class="fu-picked__row"><span class="fu-picked__ic ${cls}">${ic(icon)}</span><span>${esc(t)}</span></div>`).join('')}</div>`;
    const step2 = () => {
      if (picked.size) {
        return `<div class="fu-alert fu-alert--now">${ic('triangle-exclamation')}<div><b>지금 바로 진료가 필요해요</b>
            <p>혼자 움직이지 말고, 가까운 사람에게 도움을 청하세요.</p></div></div>
          ${pickedList('triangle-exclamation', 'is-red', [...picked].map(k => RED[k]).concat(other ? ['그 밖에 아프거나 불편한 곳이 있어요'] : []))}
          <div class="stack" style="margin-top:18px">
            <button type="button" class="btn btn--119 btn--block btn--lg" data-call119="${esc(id)}">${ic('phone')} 모의 119 전화</button>
            ${notifyBtn()}</div>
          <button class="link-btn fu-sym__again" data-action="fu.sym-back">${ic('arrow-left')} 증상 다시 고르기</button>`;
      }
      if (other) {
        return `<div class="fu-alert fu-alert--today">${ic('hospital')}<div><b>오늘 진료를 받아 보세요</b>
            <p>증상이 심해지거나 위험 증상이 생기면 바로 119에 전화하세요.</p></div></div>
          ${pickedList('circle-exclamation', 'is-warn', ['그 밖에 아프거나 불편한 곳이 있어요'])}
          <div class="stack" style="margin-top:18px">${notifyBtn()}
            <button type="button" class="btn btn--ghost btn--block" data-call119="${esc(id)}">${ic('phone')} 모의 119 전화</button></div>
          <button class="link-btn fu-sym__again" data-action="fu.sym-back">${ic('arrow-left')} 증상 다시 고르기</button>`;
      }
      return `<div class="notice notice--ok">${ic('circle-check')}<span>고른 증상이 없어요. 증상이 생기면 다시 '증상이 생겼어요'를 눌러 주세요.</span></div>
        <div class="stack" style="margin-top:16px"><button class="btn btn--ghost btn--block" data-action="fu.sym-back">증상 다시 고르기</button>
          <button class="btn btn--primary btn--block" data-action="sheet.close">닫기</button></div>`;
    };
    const api = UI.openSheet({ title: '어떤 증상이 있나요?', html: step1() });
    const show = (title, html) => { const h = api.el && api.el.querySelector('.sheet__head h2'); if (h) h.textContent = title; api.replace(html); };
    on('fu.sym', b => { const k = b.dataset.v; picked.has(k) ? picked.delete(k) : picked.add(k); api.replace(step1()); });
    on('fu.sym-other', () => { other = !other; api.replace(step1()); });
    on('fu.sym-next', () => show(picked.size ? '바로 진료가 필요해요' : other ? '진료를 받아 보세요' : '증상 확인', step2()));
    on('fu.sym-back', () => show('어떤 증상이 있나요?', step1()));
    on('fu.sym-notify', async b => {
      try { await UI.busy(b, () => Act.followupSymptom(id)); } catch (e) { UI.showError(e); return; }
      notified = true; api.replace(step2()); toast('가족에게 알렸어요', 'ok');
    });
  });
  async function endTracking(id, reason, title, body) {
    if (!(await UI.confirm({ title, body, ok: '네', cancel: '취소' }))) return;
    try { await Act.endTracking(id, reason); } catch (e) { UI.showError(e); return; }
    UI.openSheet({ title: '확인을 마쳤어요', html: `<p class="fu-final">${esc(FINAL)}</p>` });
    rerender();
  }
  on('fu.recovered', el => endTracking(el.dataset.id, 'self', '다 나으셨나요?', '남은 확인을 멈춰요. 다시 아프면 진료를 받으세요.'));
  on('fu.notfall', el => endTracking(el.dataset.id, 'not_a_fall', '넘어지지 않으셨나요?', '잘못 감지된 것으로 보고 확인을 멈춰요.'));

  /* ---------- 사고 기록 상세 ---------- */
  const ON = { own_phone: '본인 폰', family_phone: '가족 폰', detector_phone: '감지 폰' };
  function answerText(a) {
    if (!a) return '';
    const red = Object.keys(RED).filter(k => a['rf_' + k] === 'yes').map(k => esc(RED[k].replace(/[?]$/, '')));
    const pain = a.pain === 'none' ? '없음' : String(a.pain || '').split(',').filter(Boolean).map(p => { const [s, l] = p.split(':'); return `${SITE[s] || s}(${LV[l] || l})`; }).join(', ');
    const cmp = Object.keys(a).filter(k => k.startsWith('cmp_')).map(k => `${SITE[k.slice(4)]} ${CMP[a[k]]}`).join(', ');
    return [red.length ? `위험 신호: ${red.join(', ')}` : '위험 신호 없음', `아픈 곳: ${pain}`, cmp && `비교: ${cmp}`,
      a.head && `머리 부딪힘: ${{ yes: '네', no: '아니요', unknown: '모름' }[a.head]}`,
      a.long_lie && `1시간 넘게 못 일어남: ${{ yes: '네', no: '아니요', unknown: '모름' }[a.long_lie]}`,
      `평소 생활: ${a.daily === 'yes' ? '같음' : a.daily === 'no' ? '다름' : '-'}`, `진료: ${CARE[a.care] || '-'}`].filter(Boolean).join(' · ');
  }
  function historySection(x) {
    if (!LIVE || !x.tracking) return '';
    const t = x.tracking;
    const due = dueCheck(x);
    const rows = t.checks.filter(c => c.status !== 'cancelled' || c.answeredAt).map(c => `<li class="rec-item"><div><b>${PHASE(c.phase)}</b> · ${
      c.status === 'answered' ? `${UI.dateTime(c.answeredAt)} · ${c.answeredBy ? `${esc(name(c.answeredBy))} (${ON[c.answeredOn] || ''})` : esc(ON[c.answeredOn] || '')}${c.result === 'now' ? ' · <b class="fu-red">지금 진료 필요</b>' : c.result === 'today' ? ' · <b>오늘 진료 권유</b>' : ''}<p>${answerText(c.answers)}</p>`
        : c.status === 'missed' ? '답 없음' : c.status === 'due' ? '지금 확인할 차례' : c.status === 'cancelled' ? '취소됨' : `예정 ${UI.dateTime(c.dueAt)}`}</div></li>`).join('');
    return `<section class="section" id="fu-history"><div class="section__head"><h2 class="section__title">낙상 뒤 확인</h2></div>
      <div class="card card--pad">
        <p>${t.subjectId ? `${esc(name(t.subjectId))}님` : '넘어진 분'} · ${t.state === 'active' ? '확인 중' : esc(END[t.endReason] || '마침')}</p>
        ${due ? `<button class="btn btn--primary btn--block" style="margin-top:10px" data-action="fu.open" data-id="${due.id}">${ic('clipboard-check')} 지금 확인하기</button>` : ''}
        <ul class="rec-list">${rows}</ul>
        ${t.state === 'ended' ? `<p class="fu-final">${esc(FINAL)}</p>` : ''}
        <p class="rec-small">참고용 기록이에요. 진단이 아니에요.</p></div></section>`;
  }

  FD.Followup = { homeCards, historySection, dueCheck };
})();
