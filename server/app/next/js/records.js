/* ------------------------------------------------------------------
 * records.js — 사고 뒤 기록 (3단계, 서버 care.py)
 *
 *   ① 119에 말할 내용: 소방청 구급 신고 순서대로 읽기만 하면 되게 (행정안전부 국민재난안전포털 '119 구급신고요령')
 *   ② 실제 119 통화 기록: 앱의 119 버튼을 누르면 '누름'만 기록. 사고가 끝난 뒤 앱을 처음 열 때 누른 사람에게 한 번
 *      "119에 통화하셨나요?" (통화했음 / 통화 안 함 / 건너뛰기). 그룹 가족 모두 봄 (사용자 결정 2026-11-16)
 *   ③ 진료 기록: 의료진 안내는 입력한 글 그대로. 본인·입력자만 보고, 본인이 '진료 기록 가족과 공유'에 동의하면 가족도 봄
 * 앱은 119 에 전화하거나 문자를 보내지 않음. '모의 119 전화' 버튼은 안내만 보여 주고 전화를 걸지 않음 (tel: 링크 금지, 2026-12-03).
 * 실제 모드(LIVE)에서만 동작 (테스트 모드에는 119 전화 버튼이 없음).
 * ------------------------------------------------------------------ */
(function () {
  const FD = (window.FD = window.FD || {});
  const UI = FD.UI;
  const { esc, ic, on, toast } = UI;
  const { Sel, Act } = FD.Store;
  const LIVE = FD.MODE === 'live';
  const YNU = { yes: '네', no: '아니요', unknown: '모름' };
  const AMB = { yes: '왔음', no: '안 옴', unknown: '모름' };
  const TRANS = { yes: '병원으로 감', no: '안 감', unknown: '모름' };
  const STATUS = { done: '진료 받음', planned: '받을 예정', none: '안 받음' };
  const PLACE = { er: '응급실', hospital: '병원', clinic: '의원', other: '기타' };
  const TESTS = { xray: '엑스레이', ct: 'CT', mri: 'MRI', blood: '혈액검사', other: '기타' };
  const name = id => { const p = Sel.person(id); return p ? p.name : '(그룹을 떠난 사람)'; };
  const NOT = '<span class="muted">확인 안 됨</span>';

  /* ---------- ① 119에 말할 내용 ---------- */
  function scriptPeople(inc) {
    const ids = (inc.reportedTargetIds && inc.reportedTargetIds.length) ? inc.reportedTargetIds : Sel.targets(inc.homeId).map(p => p.id);
    return ids.map(id => Sel.person(id)).filter(Boolean);
  }
  function answerLine(inc, item) {
    const a = inc.injury && inc.injury.answers ? inc.injury.answers[item] : null;
    const E = FD.Emergency;
    if (!a || a.answer === 'unknown') return `${esc(E.Q[item][1])}: ${a ? '모르겠어요' : NOT}${a ? ` <small>(${UI.clock(a.at)})</small>` : ''}`;
    return `${esc(E.Q[item][1])}: <b>${esc(E.ansText(item, a.answer))}</b> <small>(${UI.clock(a.at)} 답함)</small>`;
  }
  function medLine(inc, p, me) {
    if (p.id === me.id || !p.medicationsHidden) {
      const list = Array.isArray(p.medications) ? p.medications.slice() : null;
      if (!list) return `약: ${NOT}`;
      if (!list.length) return '약: 없음';
      list.sort((x, y) => (!!(y && y.bleeding) - !!(x && x.bleeding)));
      return `약: ${list.map(m => esc(typeof m === 'string' ? m : (m.label || m.text))).join(', ')}`;
    }
    const line = FD.Meds.shareLine(inc, p.id);
    return line ? `약: ${esc(line)}` : '약 정보: 본인만 볼 수 있음';
  }
  function lastResponse(inc) {
    const ts = [inc.selfOkAt, ...(inc.helpTimes || [])];
    Object.values((inc.injury && inc.injury.answers) || {}).forEach(a => { if (a.on !== 'family_phone') ts.push(a.at); });
    const t = Math.max(0, ...ts.filter(Boolean));
    return t ? `본인이 앱에 마지막으로 응답한 시각: ${UI.clock(t)} <small>(그 시각에 버튼을 눌렀다는 뜻이에요)</small>` : '본인 응답: 없음';
  }
  function scriptHtml(inc) {
    const me = Sel.me();
    const h = Sel.home(inc.homeId) || {};
    const people = scriptPeople(inc);
    const step = (n, title, body) => `<li class="rec-step"><span class="rec-step__n">${n}</span><div><b>${title}</b><div class="rec-step__body">${body}</div></div></li>`;
    const person = p => {
      const age = p.birth ? `만 ${UI.age(p.birth)}세` : `나이 ${NOT}`;
      const cond = p.conditions == null ? `지병: ${NOT}` : `지병: ${esc(UI.listLabel(p.conditions))}`;
      return `<p>${people.length > 1 ? `<b>${esc(p.name)}</b> · ` : ''}${age} · ${cond}<br>${medLine(inc, p, me)}</p>`;
    };
    return `<p class="rec-lead">119에 전화할 때 이 순서로 말해 주세요. 위에서부터 읽어 주세요.</p>
      <ol class="rec-steps">
        ${step(1, '"넘어진 분이 있어요"', '<p>낙상 환자가 있다고 먼저 말해요.</p>')}
        ${step(2, '주소', h.address ? `<p><b>${esc(UI.addr(h))}</b><br>${esc(inc.location || '')}</p>`
          : `<p>${NOT} · 등록된 주소가 없어요. 주변 건물, 승강기 번호, 전봇대 번호를 말해 주세요.</p>`)}
        ${step(3, '지금 상태', `<p>낙상 감지 ${UI.clock(inc.detectedAt)} <small>(기기가 처음 감지한 시각)</small><br>
            ${esc(FD.Emergency.postureLines(inc))}<br>${lastResponse(inc)}</p>
            <p>${answerLine(inc, 'breath')}<br>${answerLine(inc, 'head')}<br>${answerLine(inc, 'bleed')}<br>${answerLine(inc, 'pain')}</p>`)}
        ${step(4, '나이 · 지병 · 약', people.length ? people.map(person).join('') : `<p>${NOT}</p>`)}
        ${step(5, '신고하는 사람', `<p>${esc(me ? me.name : '')} · ${esc(me ? me.phone : '')}</p>`)}
        ${step(6, '"전화를 끊지 말고 안내를 따르세요"', '<p>119 상담원의 안내를 끝까지 들어요.</p>')}
      </ol>
      <p class="rec-small">앱이 확인한 정보예요 · ${UI.clock(FD.Store.now())} 기준. 확인하지 못한 것은 '확인 안 됨'으로 적었어요.</p>
      ${LIVE ? `<button type="button" class="btn btn--119 btn--block" data-call119="${esc(inc.id)}" style="margin-top:12px">${ic('phone')} 모의 119 전화</button>` : ''}`;
  }
  function openScript(id) {
    let last = '';   // 내용이 바뀔 때만 다시 그림 (2초마다 다시 그려 읽는 자리를 잃지 않게)
    UI.openSheet({ title: '119에 말할 내용', top: true, html: '', refresh: api => { const inc = Sel.incident(id) || Sel.historyItem(id); if (!inc) return; const h = scriptHtml(inc).replace(/· [^<]*기준\./, ''); if (h !== last) { last = h; api.replace(scriptHtml(inc)); } },
      onMount: (body, api) => { const inc = Sel.incident(id) || Sel.historyItem(id); api.replace(inc ? scriptHtml(inc) : '<p>사고를 찾을 수 없어요</p>'); } });
  }
  on('rec.script', el => openScript(el.dataset.id));

  /* '모의 119 전화' 버튼: 전화는 절대 걸지 않고 안내만. 실제 모드에서는 서버에 '누름'만 남김 */
  document.addEventListener('click', e => {
    const a = e.target.closest && e.target.closest('[data-call119]');
    if (!a) return;
    e.preventDefault();
    UI.toast('모의 119 전화예요. 실제로 전화가 걸리지 않아요.');
    if (!LIVE || !a.dataset.call119) return;
    try { Promise.resolve(Act.call119Pressed(a.dataset.call119)).catch(() => {}); } catch (err) { /* 기록 실패는 무시 */ }
  }, true);

  /* ---------- ② 119에 통화하셨나요? (사고가 끝난 뒤 앱을 처음 열 때 한 번) ---------- */
  const asked = new Set();
  function overlayOpen() {
    const r = document.getElementById('overlay-root');
    return !!(r && r.children.length && r.textContent.trim());
  }
  function askCallOnce() {
    if (!LIVE) return;
    const me = Sel.me(); if (!me) return;
    if (Sel.incidentsFor(me).some(i => !Sel.isTerminal(i)) || overlayOpen()) return;   // 사고 중이거나 사고 화면이 떠 있으면 다음에
    if (document.querySelector('#sheet-root .sheet-wrap')) return;   // 다른 창(동의 등)이 열려 있으면 다음에 (덮어쓰지 않게)
    const inc = Sel.history().find(i => i.call119Prompt && !asked.has(i.id));   // 서버가 버튼을 누른 본인에게만 true
    if (!inc) return;
    asked.add(inc.id);
    let answered = false;
    const send = async (choice, details, el) => {
      try { await UI.busy(el, () => Act.call119Prompt(inc.id, choice, details)); answered = true; }
      catch (err) { UI.showError(err); return false; }
      UI.closeSheet();
      return true;
    };
    const ask = api => api.replace(`<p class="rec-lead">${UI.dateTime(inc.detectedAt)} ${esc(inc.location || '')} 낙상 때 앱의 119 전화 버튼을 누르셨어요.
        통화했는지는 앱이 알 수 없어서 한 번만 여쭤봐요.</p>
      <div class="btn-col"><button class="btn btn--primary btn--lg" data-action="rec.p-called">통화했음</button>
        <button class="btn btn--soft btn--lg" data-action="rec.p-no">통화 안 함</button>
        <button class="btn btn--ghost" data-action="rec.p-skip">건너뛰기 (다시 묻지 않아요)</button></div>`);
    UI.openSheet({ title: '119에 통화하셨나요?', onMount: (b, api) => {
      ask(api);
      b.addEventListener('click', async e => {
        const t = e.target.closest('button'); if (!t) return;
        if (t.dataset.action === 'rec.p-no') { if (await send('not_called', null, t)) toast('기록했어요'); }
        else if (t.dataset.action === 'rec.p-skip') { if (await send('skip', null, t)) toast('다시 묻지 않아요. 사고 기록에서 직접 적을 수 있어요.'); }
        else if (t.dataset.action === 'rec.p-called') api.replace(callForm({}, inc, { prompt: true }));
        else if (t.dataset.action === 'rec.call-save') { if (await send('called', readCallForm(b, inc), t)) toast('119 통화 기록을 저장했어요', 'ok'); }
      });
    }, onClose: () => { if (!answered) Promise.resolve(Act.call119Prompt(inc.id, 'skip')).catch(() => {}); } });   // 그냥 닫아도 다시 묻지 않음
  }

  /* ---------- 입력 양식 ---------- */
  const chips = (group, map, value, multi) => `<div class="chip-row" data-group="${group}"${multi ? ' data-multi="1"' : ''}>${Object.keys(map).map(k =>
    `<button type="button" class="chip${(multi ? (value || []).includes(k) : value === k) ? ' is-on' : ''}" data-action="rec.chip" data-v="${k}" aria-pressed="${(multi ? (value || []).includes(k) : value === k) ? 'true' : 'false'}">${esc(map[k])}</button>`).join('')}</div>`;
  on('rec.chip', el => {
    const row = el.closest('.chip-row'); const was = el.classList.contains('is-on');
    if (row.dataset.multi !== '1') row.querySelectorAll('.chip').forEach(c => { c.classList.remove('is-on'); c.setAttribute('aria-pressed', 'false'); });
    el.classList.toggle('is-on', !was);   // 한 번 더 누르면 선택 취소
    el.setAttribute('aria-pressed', was ? 'false' : 'true');
  });
  const picked = (root, group) => { const row = root.querySelector(`.chip-row[data-group="${group}"]`); if (!row) return null;
    const v = [...row.querySelectorAll('.chip.is-on')].map(c => c.dataset.v); return row.dataset.multi === '1' ? v : (v[0] || null); };
  const pad = n => String(n).padStart(2, '0');
  const localDT = t => { if (!t) return ''; const d = new Date(t); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const readDT = (root, id) => { const v = (root.querySelector('#' + id) || {}).value; const t = v ? new Date(v).getTime() : null; return Number.isFinite(t) ? t : null; };
  const textArea = (id, label, value, max, hint) => `<div class="field"><label for="${id}">${label}</label>
    <textarea id="${id}" maxlength="${max}" rows="3">${esc(value || '')}</textarea>${hint ? `<p class="field__hint">${hint}</p>` : ''}<p class="field__error" id="${id}-err" role="alert" hidden></p></div>`;
  const dtField = (id, label, value, type) => `<div class="field"><label for="${id}">${label}</label><input id="${id}" type="${type || 'datetime-local'}" value="${esc(value || '')}"><p class="field__error" id="${id}-err" role="alert" hidden></p></div>`;

  function callForm(c, inc, o) {
    o = o || {};
    const members = Sel.people((Sel.me() || {}).groupId);
    return `${o.prompt ? '' : `<div class="field"><label for="rec-caller">통화한 사람</label><select id="rec-caller">${members.map(p =>
        `<option value="${esc(p.id)}"${(c.callerId || Sel.meId()) === p.id ? ' selected' : ''}>${esc(p.name)}</option>`).join('')}</select></div>
      <p class="label">통화했나요?</p>${chips('called', { yes: '통화했음', no: '통화 안 함' }, c.called || 'yes')}`}
      ${dtField('rec-called-at', '통화 시각 (모르면 비워 두세요)', localDT(c.calledAt))}
      <p class="label">구급대가 왔나요?</p>${chips('ambulance', AMB, c.ambulance)}
      <p class="label">병원으로 갔나요?</p>${chips('transported', TRANS, c.transported)}
      ${UI.field({ id: 'rec-hospital', label: '이송 병원 (알면)', value: c.hospital, maxlength: 60 })}
      ${textArea('rec-note', '메모', c.note, 300, '누가 어떻게 처리했는지 적어 주세요. 건강 내용은 진료 기록에 적어 주세요.')}
      <p class="rec-small">그룹 가족 모두가 볼 수 있어요. 고르지 않은 칸은 비워 둬도 돼요.</p>
      <button class="btn btn--primary btn--lg btn--block" data-action="rec.call-save" ${c.id ? `data-id="${c.id}"` : ''} data-inc="${esc(inc.id)}">저장</button>`;
  }
  function readCallForm(root) {
    const sel = root.querySelector('#rec-caller');
    return { callerId: sel ? sel.value : undefined, called: picked(root, 'called') || undefined, calledAt: readDT(root, 'rec-called-at'),
      ambulance: picked(root, 'ambulance'), transported: picked(root, 'transported'),
      hospital: (root.querySelector('#rec-hospital') || {}).value || null, note: (root.querySelector('#rec-note') || {}).value || null };
  }
  const ERR = { calledAt: 'rec-called-at', hospital: 'rec-hospital', note: 'rec-note', visitAt: 'rec-visit-at', clinicianNote: 'rec-clin', revisitOn: 'rec-revisit' };
  function openCallForm(incId, recId) {
    const inc = Sel.historyItem(incId) || Sel.incident(incId); if (!inc) return;
    const c = recId ? (inc.calls119 || []).find(r => String(r.id) === String(recId)) || {} : {};
    UI.openSheet({ title: recId ? '119 통화 기록 고치기' : '119 통화 기록 추가', html: callForm(c, inc), onMount: b => {
      b.addEventListener('click', async e => {
        const t = e.target.closest('[data-action="rec.call-save"]'); if (!t) return;
        const body = readCallForm(b);
        try { await UI.busy(t, () => (recId ? Act.updateCall119(recId, body) : Act.addCall119(incId, body))); }
        catch (err) { UI.showError(err, ERR); return; }
        UI.closeSheet(); toast('저장했어요', 'ok'); rerender();
      });
    } });
  }
  on('rec.call-add', el => openCallForm(el.dataset.id));
  on('rec.call-edit', el => openCallForm(el.dataset.inc, el.dataset.id));
  on('rec.call-del', async el => {
    if (!(await UI.confirm({ title: '이 통화 기록을 지울까요?', ok: '지우기', cancel: '취소', danger: true }))) return;
    try { await UI.busy(el, () => Act.deleteCall119(el.dataset.id)); } catch (err) { UI.showError(err); return; }
    toast('지웠어요'); rerender();
  });

  function careForm(c, inc) {
    const people = scriptPeople(inc);
    const others = Sel.people((Sel.me() || {}).groupId).filter(p => !people.some(q => q.id === p.id));
    const subject = c.subjectId || (people[0] || Sel.me() || {}).id;
    return `<div class="field"><label for="rec-subject">진료받은 사람</label><select id="rec-subject" ${c.id ? 'disabled' : ''}>${people.concat(others).map(p =>
        `<option value="${esc(p.id)}"${subject === p.id ? ' selected' : ''}>${esc(p.name)}</option>`).join('')}</select></div>
      <p class="label">진료를 받았나요?</p>${chips('status', STATUS, c.status || 'done')}
      ${dtField('rec-visit-at', '진료 일시', localDT(c.visitAt))}
      <p class="label">어디서요?</p>${chips('place', PLACE, c.place)}
      <p class="label">받은 검사 (여러 개 고를 수 있어요)</p>${chips('tests', TESTS, c.tests || [], true)}
      ${textArea('rec-clin', '의료진 진단·안내', c.clinicianNote, 1000, '들은 그대로 적어 주세요. 앱은 이 글을 해석하거나 요약하지 않아요.')}
      ${dtField('rec-revisit', '다시 갈 날짜', c.revisitOn || '', 'date')}
      <p class="rec-small">진료받은 본인과 입력한 사람만 볼 수 있어요. 본인이 '진료 기록 가족과 공유'를 켜면 그룹 가족도 봐요.</p>
      <button class="btn btn--primary btn--lg btn--block" data-action="rec.care-save">저장</button>`;
  }
  function openCareForm(incId, careId) {
    const inc = Sel.historyItem(incId) || Sel.incident(incId); if (!inc) return;
    const c = careId ? (inc.care || []).find(r => String(r.id) === String(careId)) || {} : {};
    UI.openSheet({ title: careId ? '진료 기록 고치기' : '진료 기록 추가', html: careForm(c, inc), onMount: b => {
      b.addEventListener('click', async e => {
        const t = e.target.closest('[data-action="rec.care-save"]'); if (!t) return;
        const body = { subjectId: (b.querySelector('#rec-subject') || {}).value, status: picked(b, 'status'), visitAt: readDT(b, 'rec-visit-at'),
          place: picked(b, 'place'), tests: picked(b, 'tests') || [], clinicianNote: (b.querySelector('#rec-clin') || {}).value || null,
          revisitOn: (b.querySelector('#rec-revisit') || {}).value || null };
        try { await UI.busy(t, () => (careId ? Act.updateCare(careId, body) : Act.addCare(incId, body))); }
        catch (err) { UI.showError(err, ERR); return; }
        UI.closeSheet(); toast('저장했어요', 'ok'); rerender();
      });
    } });
  }
  on('rec.care-add', el => openCareForm(el.dataset.id));
  on('rec.care-edit', el => openCareForm(el.dataset.inc, el.dataset.id));
  on('rec.care-del', async el => {
    if (!(await UI.confirm({ title: '이 진료 기록을 지울까요?', body: '지우면 되돌릴 수 없어요.', ok: '지우기', cancel: '취소', danger: true }))) return;
    try { await UI.busy(el, () => Act.deleteCare(el.dataset.id)); } catch (err) { UI.showError(err); return; }
    toast('지웠어요'); rerender();
  });

  /* 사고 기록 상세는 자동으로 다시 그리지 않는 화면이라 저장·삭제 뒤 직접 다시 그림 */
  const rerender = () => FD.Router.go(FD.Router.path(), { replace: true });

  /* ---------- 사고 기록 상세의 두 칸 ---------- */
  function callRow(x, c, me) {
    const parts = [];
    if (c.pressedAt) parts.push(`${UI.clock(c.pressedAt)} 앱의 119 전화 버튼을 누름`);
    parts.push(c.called === 'yes' ? `통화했음${c.calledAt ? ` (${UI.clock(c.calledAt)})` : ''}` : c.called === 'no' ? '통화 안 함'
      : c.prompt === 'skipped' ? '통화 여부: 입력 안 함' : '통화 여부: 아직 몰라요');
    if (c.ambulance) parts.push(`구급대: ${AMB[c.ambulance]}`);
    if (c.transported) parts.push(TRANS[c.transported]);
    if (c.hospital) parts.push(`이송 병원: ${esc(c.hospital)}`);
    const mine = me && (me.id === c.enteredBy || me.id === c.callerId);
    return `<li class="rec-item"><div><b>${esc(name(c.callerId))}</b> · ${parts.join(' · ')}
      ${c.note ? `<p class="rec-quote">${esc(c.note)}</p>` : ''}<small>${esc(name(c.enteredBy))}님이 입력 · ${UI.dateTime(c.enteredAt)}</small></div>
      ${mine ? `<div class="rec-item__act"><button class="link-btn" data-action="rec.call-edit" data-inc="${esc(x.id)}" data-id="${c.id}">고치기</button>
        ${!c.pressedAt && me.id === c.enteredBy ? `<button class="link-btn link-btn--muted" data-action="rec.call-del" data-id="${c.id}">지우기</button>` : ''}</div>` : ''}</li>`;
  }
  function careRow(x, c, me) {
    const head = [STATUS[c.status], c.visitAt ? UI.dateTime(c.visitAt) : '', c.place ? PLACE[c.place] : ''].filter(Boolean).join(' · ');
    return `<li class="rec-item"><div><b>${esc(name(c.subjectId))}</b> · ${esc(head)}
      ${c.tests && c.tests.length ? `<p>받은 검사: ${c.tests.map(t => esc(TESTS[t] || t)).join(', ')}</p>` : ''}
      ${c.clinicianNote ? `<p class="rec-label">의료진 진단·안내 (입력한 글 그대로)</p><p class="rec-quote">${esc(c.clinicianNote)}</p>` : ''}
      ${c.revisitOn ? `<p>다시 갈 날짜: ${esc(c.revisitOn)}</p>` : ''}
      <small>${esc(name(c.enteredBy))}님이 입력 · ${UI.dateTime(c.updatedAt || c.enteredAt)}${c.shared ? ' · 본인이 가족과 공유함' : ''}</small></div>
      <div class="rec-item__act">${me && me.id === c.enteredBy ? `<button class="link-btn" data-action="rec.care-edit" data-inc="${esc(x.id)}" data-id="${c.id}">고치기</button>` : ''}
        ${me && (me.id === c.enteredBy || me.id === c.subjectId) ? `<button class="link-btn link-btn--muted" data-action="rec.care-del" data-id="${c.id}">지우기</button>` : ''}</div></li>`;
  }
  function historySections(x) {
    if (!LIVE) return '';
    const me = Sel.me();
    const reported = x.reportedAt ? `<p class="rec-small">${x.result === 'auto_reported' ? '앱이 자동으로' : `${esc(name(x.reportedBy))}님이 앱에서`} ${UI.hm24(x.reportedAt)}에 모의 119에 신고했어요 (실제 119에는 연락되지 않았어요)</p>` : '';
    const calls = x.calls119 || [];
    const care = x.care || [];
    const ps = Sel.posture(x);
    const runs = (ps && ps.lyingRuns) || [];
    const runText = r => (r[1] - r[0] < 1000 ? UI.clock(r[0]) : `${UI.clock(r[0])}~${UI.clock(r[1])}`);
    return `${runs.length ? `<section class="section" id="rec-posture"><div class="section__head"><h2 class="section__title">쓰러져 있던 시간</h2></div>
        <div class="card card--pad"><p>누운 자세가 확인된 때: ${runs.map(runText).join(', ')}</p>
          <p class="rec-small">${esc((ps.by || ['감지 폰']).join('·'))}이 확인한 때만 적었어요. 확인하지 못한 시간에도 누워 있었을 수 있어요. 일어났는지는 앱이 판별하지 않아요.</p></div></section>` : ''}
      <section class="section" id="rec-119"><div class="section__head"><h2 class="section__title">119 기록</h2></div>
        <div class="card card--pad">
          <button class="btn btn--soft btn--block" data-action="rec.script" data-id="${esc(x.id)}">${ic('list-ol')} 119에 말할 내용 보기</button>
          ${reported}
          <p class="rec-label" style="margin-top:12px">직접 입력한 119 통화 기록</p>
          ${calls.length ? `<ul class="rec-list">${calls.map(c => callRow(x, c, me)).join('')}</ul>` : '<p class="rec-small">아직 없어요. 통화했는지는 앱이 알 수 없어서 직접 적어 주세요.</p>'}
          <button class="btn btn--outline btn--block" style="margin-top:10px" data-action="rec.call-add" data-id="${esc(x.id)}">${ic('plus')} 119 통화 기록 추가</button>
        </div></section>
      <section class="section" id="rec-care"><div class="section__head"><h2 class="section__title">진료 기록</h2></div>
        <div class="card card--pad">
          ${care.length ? `<ul class="rec-list">${care.map(c => careRow(x, c, me)).join('')}</ul>` : '<p class="rec-small">볼 수 있는 진료 기록이 없어요.</p>'}
          <button class="btn btn--outline btn--block" style="margin-top:10px" data-action="rec.care-add" data-id="${esc(x.id)}">${ic('plus')} 진료 기록 추가</button>
          <p class="rec-small" style="margin-top:10px">가족이 기록한 참고 자료이며 진단이 아닙니다. 진료받은 본인과 입력한 사람만 보고, 본인이 공유를 켜면 가족도 봐요.</p>
        </div></section>`;
  }

  /* ---------- 내 프로필: 진료 기록 가족과 공유 (별도 동의) ---------- */
  const shareOn = me => !!(me && me.medConsent && me.medConsent.care_share && me.medConsent.care_share.granted);
  function settingsHtml(me) {
    if (!LIVE || !me) return '';
    const c = me.medConsent && me.medConsent.care_share;
    return `<section class="info-item" id="care-consent"><div class="info-item__head"><h3>진료 기록 공유</h3></div>
      <div class="row"><span class="row__main"><span class="row__title">내 진료 기록을 그룹 가족과 공유</span>
        <span class="row__sub">${shareOn(me) ? `켜짐${c && c.at ? ` · ${UI.dateTime(c.at)} 동의` : ''}` : '꺼짐 · 진료 기록은 나와 입력한 사람만 봐요'}</span></span>
        ${UI.toggle(shareOn(me), 'rec.care-share', 'aria-label="내 진료 기록을 그룹 가족과 공유"')}</div></section>`;
  }
  on('rec.care-share', async el => {
    const me = Sel.me();
    if (shareOn(me)) {
      try { await UI.busy(el, () => Act.setConsent('care_share', false)); } catch (e) { UI.showError(e); return; }
      toast('공유를 껐어요. 지난 진료 기록도 가족에게서 숨겨요.');
    } else {
      const ok = await UI.confirm({ title: '진료 기록을 가족과 공유할까요?',
        body: '내가 진료받은 기록(진료 여부·검사·의료진 안내 글)을 그룹 가족 모두가 볼 수 있어요. 건강 정보라서 따로 동의를 받아요. 언제든 끌 수 있고, 끄면 지난 기록도 가족에게서 숨겨요.',
        ok: '동의하고 공유', cancel: '취소' });
      if (!ok) return;
      try { await UI.busy(el, () => Act.setConsent('care_share', true)); } catch (e) { UI.showError(e); return; }
      toast('진료 기록을 가족과 공유해요', 'ok');
    }
    // 프로필 화면의 다른 입력은 그대로 두고 이 칸만 다시 그림
    const box = document.getElementById('care-consent');
    if (box) box.outerHTML = settingsHtml(Sel.me());
  });

  FD.Records = { scriptHtml, openScript, askCallOnce, historySections, settingsHtml };
})();
