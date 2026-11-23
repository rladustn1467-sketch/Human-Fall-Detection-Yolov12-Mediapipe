/* ------------------------------------------------------------------
 * record.js — 진료용 기록 (7단계, 설계 7장)
 *
 *   /record/:personId : 한 사람의 12개월 요약 + 사고마다 처음부터 끝까지 한 장 + 직접 추가한 낙상·넘어질 뻔함
 *   - 화면에 이미 있는 정보만 모음. 보는 사람에게 보이지 않는 정보(동의하지 않은 진료 기록·약)는 여기서도 보이지 않고
 *     '확인 안 됨'으로 씀. 사진은 넣지 않음.
 *   - '1시간 이상 혼자 일어나지 못함': 감지 폰이 누운 자세를 1시간 넘게 확인했거나, 24시간 확인에서 '네'라고 답했을 때만
 *     '예' (사용자 결정 2026-11-20: 자세 보고와 질문을 함께 참고)
 *   - PDF로 저장·인쇄: 앱에서는 안드로이드 인쇄(Print 플러그인), PC 브라우저에서는 브라우저 인쇄
 *   - 맺음: '가족이 기록한 참고 자료이며 진단이 아닙니다'
 * ------------------------------------------------------------------ */
(function () {
  const FD = (window.FD = window.FD || {});
  const UI = FD.UI;
  const R = FD.Router;
  const { esc, ic, on, toast } = UI;
  const { Sel, Act } = FD.Store;
  const LIVE = FD.MODE === 'live';
  const YEAR = 365 * 86400000;
  const HOUR = 3600000;
  const YN = v => (v === true ? '예' : v === false ? '아니요' : '확인 안 됨');
  const RESULT = { self: '본인이 괜찮다고 응답', family: '가족이 확인하고 종료', reported: '앱에서 신고', auto_reported: '앱이 자동 신고' };
  const KIND = { fall: '넘어짐', near_miss: '넘어질 뻔함' };

  /* 이 사람의 사고: 추적에서 정해진 사람, 아니면 그 사고의 대상자. 잘못 감지로 끝낸 것은 뺌 */
  function incidentsOf(pid) {
    return Sel.history().filter(x => {
      if (x.tracking && x.tracking.endReason === 'not_a_fall') return false;
      if (x.tracking && x.tracking.subjectId) return x.tracking.subjectId === pid;
      // 누가 넘어졌는지 모르는 사고는 대상자가 한 명일 때만 그 사람 것으로 셈 (여러 명이면 아무에게도 세지 않음, 2026-11-23 점검)
      const ids = x.reportedTargetIds && x.reportedTargetIds.length ? x.reportedTargetIds : (x.personIds || []);
      return ids.length === 1 && ids[0] === pid;
    });
  }
  function longLie(x) {
    const runs = (x.posture && x.posture.lyingRuns) || [];
    if (runs.some(r => r[1] - r[0] >= HOUR)) return { v: true, how: '감지 폰이 1시간 넘게 누운 자세를 확인' };
    const a = x.tracking && x.tracking.checks.map(c => c.answers && c.answers.long_lie).find(Boolean);
    if (a === 'yes') return { v: true, how: '24시간 확인에서 답함' };
    if (a === 'no') return { v: false, how: '24시간 확인에서 답함' };
    return { v: null, how: '' };
  }
  const treated = x => ((x.care || []).some(c => c.status === 'done') ? true : null);   // 보이는 진료 기록만. 없으면 '확인 안 됨'

  function summary(pid, list, manual) {
    const t = FD.Store.now();
    const recent = list.filter(x => t - x.detectedAt <= YEAR);
    const mFalls = manual.filter(m => m.kind === 'fall' && t - new Date(m.date).getTime() <= YEAR);
    const mNear = manual.filter(m => m.kind === 'near_miss' && t - new Date(m.date).getTime() <= YEAR);
    const falls = recent.length + mFalls.length;
    const lie = recent.map(longLie);
    const lieV = lie.some(l => l.v === true) ? true : lie.length && lie.every(l => l.v === false) ? false : null;
    const treat = recent.some(x => treated(x)) ? true : null;
    return { falls, auto: recent.length, manualFalls: mFalls.length, near: mNear.length,
      criteria: [
        // 앱이 아는 횟수만 셈: 2번 미만이면 '아니요'가 아니라 '앱 기록상 N번' (모르는 낙상이 있을 수 있음)
        ['지난 12개월 동안 2번 이상 넘어짐', falls >= 2 ? true : null, falls >= 2 ? '' : `앱 기록상 ${falls}번`],
        ['치료가 필요한 부상 (진료를 받았다는 기록)', treat],
        ['1시간 이상 혼자 일어나지 못함', lieV],
        ['의식을 잃었을 가능성', null, '앱에서 묻지 않음']
      ] };
  }

  function incidentBlock(x) {
    const h = Sel.home(x.homeId);
    const E = FD.Emergency;
    const lie = longLie(x);
    const runs = (x.posture && x.posture.lyingRuns) || [];
    const t = x.tracking;
    const careRows = (x.care || []).map(c => `<li>${esc({ done: '진료 받음', planned: '받을 예정', none: '안 받음' }[c.status])}${c.visitAt ? ` · ${UI.dateTime(c.visitAt)}` : ''}${c.place ? ` · ${esc({ er: '응급실', hospital: '병원', clinic: '의원', other: '기타' }[c.place])}` : ''}
      ${c.clinicianNote ? `<br><span class="rec-quote">${esc(c.clinicianNote)}</span><small> (${esc(nameOf(c.enteredBy))}님이 입력한 글 그대로)</small>` : ''}</li>`).join('');
    const calls = (x.calls119 || []).filter(c => c.called === 'yes').map(c => `${esc(nameOf(c.callerId))}님이 119에 통화${c.transported === 'yes' ? ` · 병원 이송${c.hospital ? `(${esc(c.hospital)})` : ''}` : ''}`).join(', ');
    const checks = t ? t.checks.filter(c => c.status === 'answered').map(c => `<li>${c.phase === 99 ? '한 번 더' : c.phase + '시간'}: ${c.result === 'now' ? '<b>위험 신호</b>' : c.result === 'today' ? '오늘 진료 권유' : '이상 답 없음'}${c.answeredOn === 'family_phone' ? ' (가족이 대신 답함)' : c.answeredOn === 'detector_phone' ? ' (감지 폰에서 답함)' : ''}</li>`).join('') : '';
    return `<section class="rec-doc__inc">
      <h3>${UI.dateTime(x.detectedAt)} · ${esc(h ? Sel.homeName(h) : '집')} ${esc(x.location || '')}</h3>
      <table class="rec-doc__tbl">
        <tr><th>감지</th><td>${UI.dateTime(x.detectedAt)} (기기가 누운 자세를 처음 본 시각)${x.redetections ? ` · 다시 감지 ${x.redetections}번` : ''}</td></tr>
        <tr><th>결과</th><td>${esc(RESULT[x.result] || '-')}${x.closedAt ? ` · ${UI.hm24(x.closedAt)}` : ''}</td></tr>
        <tr><th>자세 기록</th><td>${runs.length ? `누운 자세 확인: ${runs.map(r => (r[1] - r[0] < 1000 ? UI.clock(r[0]) : `${UI.clock(r[0])}~${UI.clock(r[1])}`)).join(', ')} (확인된 때만)` : '확인된 자세 기록 없음'}</td></tr>
        <tr><th>1시간 이상 못 일어남</th><td>${YN(lie.v)}${lie.how ? ` (${esc(lie.how)})` : ''}</td></tr>
        <tr><th>119</th><td>${calls || '직접 입력한 통화 기록 없음'}</td></tr>
        ${medLine(x)}
      </table>
      ${x.injury && E ? E.injurySummary(x, { light: true }) : ''}
      ${checks ? `<p class="rec-label">낙상 뒤 확인</p><ul class="rec-doc__list">${checks}</ul>` : ''}
      ${careRows ? `<p class="rec-label">진료</p><ul class="rec-doc__list">${careRows}</ul>` : ''}
    </section>`;
  }
  const nameOf = id => { const p = Sel.person(id); return p ? p.name : '가족'; };
  function medLine(x) {
    const lines = Object.keys(x.medShare || {}).map(id => { const l = FD.Meds.shareLine(x, id); return l ? `${esc(nameOf(id))}: ${esc(l)}` : ''; }).filter(Boolean);
    return lines.length ? `<tr><th>그때의 약</th><td>${lines.join('<br>')}</td></tr>` : '';
  }

  function page(pid) {
    const me = Sel.me();
    const p = Sel.person(pid);
    if (!LIVE || !p || p.groupId !== me.groupId) return `${UI.subHeader('진료용 기록')}<div class="empty" style="margin-top:60px">기록을 찾을 수 없어요</div>`;
    const list = incidentsOf(pid);
    const manual = (FD.Store.state.manualFalls || []).filter(m => m.subjectId === pid);
    const s = summary(pid, list, manual);
    const age = p.birth ? `만 ${UI.age(p.birth)}세` : '나이 확인 안 됨';
    return `${UI.subHeader('진료용 기록', { right: `<button class="icon-btn no-print" data-action="rec.print" aria-label="PDF로 저장·인쇄">${ic('print')}</button>` })}
      <div class="page page--tight rec-doc">
        <header class="rec-doc__head"><h2>${esc(p.name)} · 낙상 기록</h2><p>${esc(age)} · 지병: ${esc(UI.listLabel(p.conditions))} · 만든 날 ${UI.dateTime(FD.Store.now())}</p></header>
        <section class="rec-doc__sum"><h3>지난 12개월</h3>
          <p>넘어짐 <b>${s.falls}번</b> (앱이 감지 ${s.auto} · 직접 추가 ${s.manualFalls}) · 넘어질 뻔함 ${s.near}번 (따로 셈)</p>
          <table class="rec-doc__tbl"><caption>세계 낙상 지침(2022)이 고위험으로 보는 경우</caption>
            ${s.criteria.map(c => `<tr><th>${esc(c[0])}</th><td>${c[2] ? esc(c[2]) : YN(c[1])}</td></tr>`).join('')}</table>
          <p class="rec-small">'확인 안 됨'은 아니라는 뜻이 아니에요. 앱이 확인하지 못했다는 뜻이에요.</p>
          <p class="rec-label">의사에게 물어볼 것</p>
          <ul class="rec-doc__list"><li>먹고 있는 약이 넘어지는 데 영향을 주는지 (약 검토)</li><li>누웠을 때와 섰을 때 혈압 재 보기</li><li>시력 검사</li><li>뼈 건강 (골다공증)</li></ul>
        </section>
        <h3 class="rec-doc__h">사고 기록 (${list.length}건)</h3>
        ${list.map(incidentBlock).join('') || '<p class="rec-small">앱이 감지한 낙상이 없어요.</p>'}
        <h3 class="rec-doc__h">직접 추가한 낙상·넘어질 뻔함 (${manual.length}건)</h3>
        ${manual.length ? `<ul class="rec-doc__list">${manual.map(m => `<li>${esc(m.date)} · ${KIND[m.kind]}${m.place ? ` · ${esc(m.place)}` : ''}${m.note ? ` · ${esc(m.note)}` : ''} <small>(${esc(nameOf(m.enteredBy))}님이 입력)</small>
          ${me.id === m.subjectId || me.id === m.enteredBy ? `<button class="link-btn link-btn--muted no-print" data-action="rec.mf-del" data-id="${m.id}">지우기</button>` : ''}</li>`).join('')}</ul>` : '<p class="rec-small">없어요.</p>'}
        <button class="btn btn--outline btn--block no-print" style="margin-top:10px" data-action="rec.mf-add" data-id="${esc(pid)}">${ic('plus')} 카메라가 놓친 낙상·넘어질 뻔함 추가</button>
        <p class="rec-doc__foot">가족이 기록한 참고 자료이며 진단이 아닙니다. 사진은 넣지 않았어요.</p>
        <button class="btn btn--primary btn--lg btn--block no-print" style="margin-top:14px" data-action="rec.print">${ic('print')} PDF로 저장·인쇄</button>
      </div>`;
  }
  R.register('/record/:id', p => page(p.id), { parent: '/history', live: true });

  /* 낙상 이력 화면 위: 대상자마다 진료용 기록 버튼 */
  function historyEntry(me) {
    if (!LIVE || !me) return '';
    const people = Sel.people(me.groupId).filter(p => p.isTarget);
    if (!people.length) return '';
    return `<div class="rec-entry"><p>${ic('file-medical')} 진료용 기록 (의사에게 보여 주기)</p>
      <div class="filter-bar">${people.map(p => `<button class="chip" data-action="rec.open" data-id="${esc(p.id)}">${esc(p.name)}</button>`).join('')}</div></div>`;
  }
  on('rec.open', el => R.go('/record/' + el.dataset.id));

  /* 직접 추가 */
  on('rec.mf-add', el => {
    const pid = el.dataset.id;
    const today = new Date(FD.Store.now());
    const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
    UI.openSheet({ title: '낙상·넘어질 뻔함 추가', html: `
      <p class="label">무엇이었나요?</p>
      <div class="chip-row" data-group="kind"><button type="button" class="chip is-on" data-action="rec.chip" data-v="fall">넘어짐</button><button type="button" class="chip" data-action="rec.chip" data-v="near_miss">넘어질 뻔함</button></div>
      <div class="field"><label for="mf-date">날짜</label><input id="mf-date" type="date" max="${iso}" value="${iso}"><p class="field__error" id="mf-date-err" role="alert" hidden></p></div>
      ${UI.field({ id: 'mf-place', label: '장소 (예: 욕실, 계단)', maxlength: 40 })}
      ${UI.field({ id: 'mf-note', label: '메모 (어떻게 넘어졌는지)', maxlength: 200, hint: '증상이나 진료 내용은 사고 기록의 진료 기록에 적어 주세요.' })}
      <p class="rec-small">그룹 가족 모두가 볼 수 있어요.</p>
      <button class="btn btn--primary btn--lg btn--block" data-action="rec.mf-save" data-id="${esc(pid)}">저장</button>` });
  });
  on('rec.mf-save', async el => {
    const root = document.getElementById('sheet-root');
    const kind = (root.querySelector('[data-group="kind"] .chip.is-on') || {}).dataset;
    const body = { subjectId: el.dataset.id, kind: kind ? kind.v : null, date: UI.val('mf-date'), place: UI.val('mf-place') || null, note: UI.val('mf-note') || null };
    try { await UI.busy(el, () => Act.addManualFall(body)); } catch (e) { UI.showError(e, { date: 'mf-date', place: 'mf-place', note: 'mf-note' }); return; }
    UI.closeSheet(); toast('추가했어요', 'ok'); R.go(R.path(), { replace: true });
  });
  on('rec.mf-del', async el => {
    if (!(await UI.confirm({ title: '이 기록을 지울까요?', ok: '지우기', cancel: '취소', danger: true }))) return;
    try { await UI.busy(el, () => Act.deleteManualFall(el.dataset.id)); } catch (e) { UI.showError(e); return; }
    toast('지웠어요'); R.go(R.path(), { replace: true });
  });

  /* PDF로 저장·인쇄: 앱(안드로이드)은 Print 플러그인, 브라우저는 window.print */
  on('rec.print', async () => {
    const plugin = window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins.Print;
    if (plugin) {
      try { await plugin.print({ title: '진료용 낙상 기록' }); } catch (e) { toast('인쇄 화면을 열지 못했어요'); }
      return;
    }
    // 예전 버전 앱(인쇄 플러그인 없음)에서는 window.print 가 아무것도 하지 않으므로 안내
    if (window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform()) { toast('앱을 최신 버전으로 바꾸면 PDF로 저장할 수 있어요'); return; }
    window.print();
  });

  FD.Record = { historyEntry, page, incidentsOf, summary, longLie };
})();
