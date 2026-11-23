/* ------------------------------------------------------------------
 * meds.js — 복용약 입력과 건강 정보 동의 (서버 medications.py)
 *
 *  - 약은 고정 성분표에서 찾아 고르거나 직접 입력. 고른 약은 "와파린 (Warfarin) — 항응고제 · 피를 묽게 하는 약"
 *  - 약 목록은 본인만 봄. 저장하려면 '약 정보 저장' 동의(선택), 가족에게는 따로 '사고 때 출혈 관련 약 여부' 동의
 *  - 동의 문구는 개인정보 보호법 제15·17·23조의 알릴 항목을 담았지만 법률 검토는 받지 않음
 *    (설계: humanfall/reports/1단계 약 정보 구현 계획.md)
 * ------------------------------------------------------------------ */
(function () {
  const FD = (window.FD = window.FD || {});
  const UI = FD.UI;
  const { esc, ic, on, openSheet, closeSheet, toast } = UI;
  const LIVE = FD.MODE === 'live';
  // 약 종류 (서버 medications.CATEGORIES 와 같음). 누르면 '이름을 몰라요' / 대표 약 / 직접 입력
  const CATS = [['bp', '혈압약'], ['diabetes', '당뇨약'], ['thinner', '피를 묽게 하는 약'], ['osteo', '골다공증약']];
  // 칩·창에 덧붙이는 설명. 병원 안내문은 '항응고제·항혈소판제' 같은 말에 약 이름 예시를 붙여 알아보게 함 (2026-11-16 조사)
  const CAT_HINT = { thinner: '아스피린·와파린 등', bp: '', diabetes: '', osteo: '' };
  const CAT_SUB = { thinner: '항응고제·항혈소판제. 넘어져 머리를 다쳤을 때 출혈 위험과 관련이 있어요.' };
  const catName = k => (CATS.find(c => c[0] === k) || [])[1];
  const ASPIRIN_LOW = '아스피린 (Aspirin) — 항혈소판제 · 혈소판이 뭉치지 않게 하는 약';
  const ASPIRIN_PAIN = '아스피린 (Aspirin) — 진통·해열 용량';

  const itemLabel = x => (typeof x === 'string' ? x : (x.label || x.text));
  /* 칩 글자 (서버 label 과 같은 규칙): 종류만 → "당뇨약 (이름 모름)", 종류 + 입력 → "메트포르민 (당뇨약 · 직접 입력)",
     표에서 찾지 못한 글 → "(직접 입력)". 키보드 자동 수정으로 다른 말이 들어가도 바로 보임 */
  const chipLabel = x => {
    if (x.ingredients && x.ingredients.length) return itemLabel(x);
    const cat = catName(x.category);
    if (cat) return x.text.replace(/\s/g, '') === cat.replace(/\s/g, '') ? `${cat} (이름 모름)` : `${x.text} (${cat} · 직접 입력)`;
    return `${x.text} (직접 입력)`;
  };
  const sameItem = (a, b) => a.text.replace(/\s/g, '') === b.text.replace(/\s/g, '') && (a.category || null) === (b.category || null)
    && JSON.stringify(a.ingredients || null) === JSON.stringify(b.ingredients || null);

  /* 약 입력칸: 선택한 약(칩) + 이름 검색 + 직접 입력. get() → [{text, ingredients, aspirinDose}] */
  function editor(el, o) {
    let items = (o.value || []).map(x => (typeof x === 'string' ? { text: x, ingredients: null, aspirinDose: null, label: x } : Object.assign({}, x)));
    let results = [], timer = null, seq = 0;
    function add(it) {
      if (items.some(x => sameItem(x, it))) return;
      items.push(it); draw();
    }
    function draw() {
      el.innerHTML = `<div class="chips med-chips">${items.map((x, i) => `<button type="button" class="chip is-on med-chip" data-i="${i}" aria-label="${esc(chipLabel(x))} 삭제">${esc(chipLabel(x))} ${ic('xmark')}</button>`).join('')}
          </div>
        <p class="row__sub" style="margin:6px 0 4px">약 종류로 고르기</p>
        <div class="chips">${CATS.map(([k, n]) => `<button type="button" class="chip" data-c="${k}">${ic('plus')} ${esc(n)}${CAT_HINT[k] ? ` <small>(${esc(CAT_HINT[k])})</small>` : ''}</button>`).join('')}</div>
        <p class="row__sub" style="margin:10px 0 4px">약 이름을 알면 검색</p>
        <div class="inline-add"><input type="text" placeholder="약 이름 검색 (예: 자렐토, 와파린)" aria-label="약 이름 검색" maxlength="40" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false"><button type="button" class="btn btn--soft btn--sm" data-add>추가</button></div>
        <div class="med-results" role="listbox" aria-label="검색 결과">${results.map((r, i) => `<button type="button" class="row med-result" role="option" data-r="${i}"><span class="row__main"><span class="row__title">${esc(r.name)}</span><span class="row__sub" style="display:block">${esc(r.label)}</span></span></button>`).join('')}</div>`;
      el.querySelectorAll('[data-i]').forEach(b => b.addEventListener('click', () => { items.splice(+b.dataset.i, 1); draw(); }));
      el.querySelectorAll('[data-c]').forEach(b => b.addEventListener('click', () => chooseInCategory(b.dataset.c)));
      el.querySelectorAll('[data-r]').forEach(b => b.addEventListener('click', () => pick(results[+b.dataset.r])));
      const inp = el.querySelector('input');
      /* 추가 버튼·Enter: 검색 결과에 같은 이름이 있으면 그 약을 고르고, 없으면 입력한 글 그대로(직접 입력) */
      const addTyped = () => {
        const t = inp.value.replace(/\s+/g, ' ').trim();
        if (!t) return;
        const same = results.find(r => r.name.replace(/\s/g, '') === t.replace(/\s/g, ''));
        if (same) { pick(same); return; }
        results = []; add({ text: t, ingredients: null, aspirinDose: null, label: t });   // 서버가 표의 이름과 같으면 분류
      };
      el.querySelector('[data-add]').addEventListener('click', addTyped);
      inp.addEventListener('keydown', e => {
        if (e.key !== 'Enter') return;
        e.preventDefault();
        // 한글 조합 중의 Enter(글자 확정)는 추가로 보지 않음. 검색 결과가 있으면 맨 위 결과를 고름
        if (e.isComposing || e.keyCode === 229) return;
        if (results.length) pick(results[0]); else addTyped();
      });
      inp.addEventListener('input', () => {
        clearTimeout(timer);
        const q = inp.value.trim();
        if (!LIVE || !q) { if (results.length) { results = []; redrawResults(); } return; }
        timer = setTimeout(async () => {
          const mine = ++seq;
          let r = [];
          try { r = (await FD.API.searchMeds(q)).results || []; } catch (e) { r = []; }
          if (mine === seq) { results = r; redrawResults(); }
        }, 250);
      });
    }
    /* 결과만 다시 그림 (입력칸의 글과 커서는 그대로) */
    function redrawResults() {
      const box = el.querySelector('.med-results');
      if (!box) return;
      box.innerHTML = results.map((r, i) => `<button type="button" class="row med-result" role="option" data-r="${i}"><span class="row__main"><span class="row__title">${esc(r.name)}</span><span class="row__sub" style="display:block">${esc(r.label)}</span></span></button>`).join('');
      box.querySelectorAll('[data-r]').forEach(b => b.addEventListener('click', () => pick(results[+b.dataset.r])));
    }
    async function pick(r, category) {
      let dose = null;
      if (r.askAspirinDose) {
        dose = await askAspirinDose();
        if (dose === undefined) return;   // 닫음
      }
      results = [];
      add({ text: r.name, ingredients: r.ingredients, aspirinDose: dose, category: category || null,
        label: r.askAspirinDose ? (dose === 'pain' ? ASPIRIN_PAIN : dose === 'low' ? ASPIRIN_LOW : r.label + ' · 용량 확인 필요') : r.label });
    }
    /* 약 종류를 고르면: 이름을 몰라요 / 대표 약(있는 종류만) / 직접 입력 */
    async function chooseInCategory(k) {
      const name = catName(k);
      let ex = [];
      if (LIVE) { try { ex = (await FD.API.searchMeds('', k)).results || []; } catch (e) { ex = []; } }
      const exHtml = ex.length ? `<p class="row__sub" style="margin:14px 0 6px">대표적인 약</p><div class="chips">${ex.map((r, i) =>
        `<button type="button" class="chip" data-action="med.ex" data-i="${i}">${esc(r.name)}</button>`).join('')}</div>` : '';
      const api = openSheet({
        title: name,
        html: `${CAT_SUB[k] ? `<p class="row__sub" style="margin-bottom:12px">${esc(CAT_SUB[k])}</p>` : ''}<button class="btn btn--soft btn--block" data-action="med.unknown">이름을 몰라요</button>
          ${exHtml}
          <p class="row__sub" style="margin:14px 0 6px">이름을 알면 직접 입력</p>
          <div class="inline-add"><input type="text" id="med-cat-input" maxlength="40" placeholder="약 이름" aria-label="${esc(name)} 이름 직접 입력" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false"><button type="button" class="btn btn--soft btn--sm" data-action="med.cat-add">추가</button></div>`
      });
      on('med.unknown', () => { closeSheet(); add({ text: name, ingredients: [], aspirinDose: null, category: k }); });
      on('med.ex', b => { closeSheet(); pick(ex[+b.dataset.i], k); });
      const addTyped = () => {
        const inp = document.getElementById('med-cat-input');
        const t = inp ? inp.value.replace(/\s+/g, ' ').trim() : '';
        if (!t) return;
        const same = ex.find(r => r.name.replace(/\s/g, '') === t.replace(/\s/g, ''));
        closeSheet();
        if (same) pick(same, k); else add({ text: t, ingredients: null, aspirinDose: null, category: k });   // 서버가 표의 이름이면 분류
      };
      on('med.cat-add', addTyped);
      const inp = api.body().querySelector('#med-cat-input');
      inp.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); addTyped(); } });
    }
    draw();
    return { get: () => items.map(x => ({ text: x.text, ingredients: x.ingredients, aspirinDose: x.aspirinDose || null, category: x.category || null })) };
  }

  /* 아스피린은 같은 이름으로 저용량(항혈소판제)과 진통제가 있어서 용도를 물음. 닫으면 undefined */
  function askAspirinDose() {
    return new Promise(resolve => {
      let done = false;
      const finish = v => { if (done) return; done = true; closeSheet(); resolve(v); };
      openSheet({
        title: '아스피린을 어떤 용도로 드시나요?',
        html: `<p class="row__sub" style="margin-bottom:14px">같은 아스피린이라도 용도에 따라 피를 묽게 하는 약인지가 달라요.</p>
          <div class="stack">
            <button class="choice" data-action="med.dose" data-v="low"><span><span class="choice__t">심장·혈관 예방용 (저용량)</span><span class="choice__s" style="display:block">보통 하루 100mg 정도</span></span></button>
            <button class="choice" data-action="med.dose" data-v="pain"><span><span class="choice__t">진통·해열용</span><span class="choice__s" style="display:block">보통 한 알 500mg 정도</span></span></button>
            <button class="choice" data-action="med.dose" data-v=""><span><span class="choice__t">잘 모르겠어요</span><span class="choice__s" style="display:block">피를 묽게 하는 약으로 보고 표시해요</span></span></button>
          </div>`,
        onClose: () => finish(undefined)
      });
      on('med.dose', b => finish(b.dataset.v || null));
    });
  }

  /* ---- 동의 ---- */
  const STORE_TEXT = `<ul class="consent-list">
      <li><b>무엇을:</b> 복용 중인 약 이름과 성분 분류, 아스피린 용도 — <b>건강 정보(민감정보)</b>예요.</li>
      <li><b>왜:</b> 낙상 사고 때 대응에 필요한 약 정보를 확인하기 위해서예요.</li>
      <li><b>누가 보나요:</b> <b>본인만</b> 봐요. 가족에게 알리는 것은 따로 동의를 받아요.</li>
      <li><b>언제까지:</b> <b>직접 지우거나, 동의를 철회하거나, 가족 그룹을 나갈 때까지</b> 보관해요.</li>
      <li>동의하지 않아도 다른 기능은 그대로 쓸 수 있어요. 설정에서 언제든 철회할 수 있고, 철회하면 약 정보가 지워져요.</li>
    </ul>`;
  const SHARE_TEXT = `<ul class="consent-list">
      <li><b>누구에게:</b> 같은 <b>가족 그룹의 구성원</b>에게 보여요.</li>
      <li><b>무엇을:</b> <b>"출혈 관련 약(항응고제·항혈소판제) 복용 여부" 한 가지</b>만 보여요. 약 이름과 다른 약은 보이지 않아요. 건강 정보(민감정보)예요.</li>
      <li><b>왜:</b> 넘어져 머리를 다쳤을 수 있을 때 가족이 빠르게 대응하도록 돕기 위해서예요.</li>
      <li><b>언제:</b> 이 동의 <b>뒤에 생긴 낙상 사고</b>의 사고 화면과 사고 기록에서만 보여요.</li>
      <li><b>언제까지:</b> 사고 기록이 남아 있는 동안. 동의를 철회하면 <b>지난 사고에서도 가족에게 보이지 않아요.</b></li>
      <li>동의하지 않아도 다른 기능은 그대로 쓸 수 있어요.</li>
    </ul>`;

  function askConsent(kind) {
    return new Promise(resolve => {
      let done = false;
      const finish = v => { if (done) return; done = true; closeSheet(); resolve(v); };
      openSheet({
        title: kind === 'store' ? '약 정보 저장 동의 (선택)' : '사고 때 가족에게 알리기 동의 (선택)',
        html: `${kind === 'store' ? STORE_TEXT : SHARE_TEXT}
          <button class="btn btn--primary btn--lg btn--block" style="margin-top:16px" data-action="med.consent-yes">동의해요</button>
          <button class="btn btn--ghost btn--block" style="margin-top:8px" data-action="med.consent-no">동의하지 않아요</button>`,
        onClose: () => finish(false)
      });
      on('med.consent-yes', async el => {
        try { await UI.busy(el, () => FD.Store.Act.setConsent(kind, true)); } catch (e) { UI.showError(e); return; }
        finish(true);
      });
      on('med.consent-no', () => finish(false));
    });
  }

  const consentOf = (me, kind) => !!(me && me.medConsent && me.medConsent[kind] && me.medConsent[kind].granted);

  /* 약을 저장하기 전에: 약이 있으면 저장 동의가 있어야 함. 없으면 물어봄. 동의 안 하면 false */
  async function ensureStoreConsent(items) {
    if (!LIVE || !items || !items.length) return true;
    if (consentOf(FD.Store.Sel.me(), 'store')) return true;
    return askConsent('store');
  }

  /* 설정 화면: 공유 동의 켜기·끄기, 저장 동의 철회 */
  function settingsHtml(me) {
    if (!LIVE) return '';
    const store = consentOf(me, 'store'), share = consentOf(me, 'share');
    const when = c => (c && c.at ? ` · ${UI.dateTime(c.at)} 동의` : '');
    return `<section class="info-item" id="med-consents"><div class="info-item__head"><h3>약 정보 공유</h3></div>
      <div class="row"><span class="row__main"><span class="row__title">사고 때 가족에게 출혈 관련 약 복용 여부 알리기</span>
        <span class="row__sub">${share ? '켜짐' + when(me.medConsent.share) : '꺼짐 · 약 정보는 본인만 볼 수 있어요'}</span></span>
        ${UI.toggle(share, 'med.share', `aria-label="사고 때 가족에게 출혈 관련 약 복용 여부 알리기"${store ? '' : ' disabled'}`)}</div>
      ${store ? `<p class="row__sub" style="margin-top:8px">약 정보 저장에 동의함${when(me.medConsent.store)} · <button class="link-btn link-btn--muted" data-action="med.store-revoke">동의 철회 (약 정보 삭제)</button></p>`
        : '<p class="row__sub" style="margin-top:8px">약을 저장할 때 저장 동의를 받아요.</p>'}
    </section>`;
  }
  on('med.share', async el => {
    const me = FD.Store.Sel.me();
    if (consentOf(me, 'share')) {
      try { await UI.busy(el, () => FD.Store.Act.setConsent('share', false)); } catch (e) { UI.showError(e); return; }
      toast('가족에게 알리지 않아요. 지난 사고에서도 보이지 않아요.');
    } else if (await askConsent('share')) toast('사고 때 가족에게 출혈 관련 약 복용 여부를 알려요', 'ok');
    // 2026-11-23 점검: 프로필 화면은 저절로 다시 그리지 않아 스위치가 예전 모양으로 남았음 → 이 칸만 다시 그림
    const box = document.getElementById('med-consents');
    if (box) box.outerHTML = settingsHtml(FD.Store.Sel.me());
  });
  on('med.store-revoke', async el => {
    const ok = await UI.confirm({ title: '약 정보 저장 동의를 철회할까요?', body: '저장한 약 정보가 지워지고, 가족에게 알리기도 꺼져요.', ok: '철회', cancel: '취소', danger: true });
    if (!ok) return;
    try { await UI.busy(el, () => FD.Store.Act.setConsent('store', false)); } catch (e) { UI.showError(e); return; }
    toast('동의를 철회하고 약 정보를 지웠어요');
    FD.Router.go(FD.Router.path(), { replace: true });
  });

  /* 사고 화면·기록에서 다른 사람 약 한 줄 (서버가 동의한 사람만 보냄) */
  function shareLine(inc, personId) {
    const v = inc && inc.medShare ? inc.medShare[personId] : undefined;
    if (v === 'yes') return '출혈 관련 약 복용 중';
    if (v === 'no') return '출혈 관련 약 등록 안 됨';
    return null;
  }

  FD.Meds = { editor, itemLabel, ensureStoreConsent, settingsHtml, shareLine };
})();
