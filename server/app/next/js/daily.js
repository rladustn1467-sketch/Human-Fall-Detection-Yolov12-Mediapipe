/* ------------------------------------------------------------------
 * daily.js — 하루 첫 모습 확인 (9단계, 서버 daily_check.py)
 *
 *   집 카드 한 줄   "오늘 첫 모습 07:12" / "감지 폰에서 안부를 묻고 있어요" / "아직 오늘 모습이 확인되지 않았어요"
 *   홈 카드         본인: 동의 부탁, '잘 지내세요?' → 괜찮아요.  가족: 알림 뒤 '안부를 확인했어요'
 *   집 상세         켜기·끄기, 확인 시각, 외출·입원, 본인 동의 상태, 오늘 상태
 * 본인과 가족 모두 바꿀 수 있고(바꾸면 다른 가족에게 알림), 본인이 동의해야 시작돼요 (사용자 결정 2026-11-23).
 * 실제 모드에서만 (서버가 homes[].daily 를 보낼 때). 119 에는 어떤 경우에도 연락하지 않아요.
 * ------------------------------------------------------------------ */
(function () {
  const FD = (window.FD = window.FD || {});
  const UI = FD.UI;
  const { esc, ic, on, openSheet, closeSheet, toast } = UI;
  const { Sel, Act } = FD.Store;
  const R = FD.Router;

  const pad = n => String(n).padStart(2, '0');
  const hm = t => { const d = new Date(t); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const isoDay = t => { const d = new Date(t); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
  const md = iso => { const [, m, d] = iso.split('-'); return `${+m}월 ${+d}일`; };
  const DEADLINES = []; for (let m = 6 * 60; m <= 14 * 60; m += 30) DEADLINES.push(`${pad(Math.floor(m / 60))}:${pad(m % 60)}`);
  const ampm = s => { const [h, m] = s.split(':').map(Number); return `${h < 12 ? '오전' : '오후'} ${h <= 12 ? h : h - 12}시${m ? ` ${m}분` : ''}`; };

  const daily = h => (h && h.daily) || null;
  const active = d => d && d.enabled && d.consentBy;
  const watched = h => Sel.linked(h.id).filter(p => p.isTarget);
  const amWatched = (h, me) => watched(h).some(p => p.id === me.id);

  /* 오늘 상태 한 줄: {kind: ok|wait|ask|warn|off, text} */
  function status(h) {
    const d = daily(h);
    if (!d || !d.enabled) return null;
    if (!d.consentBy) return { kind: 'wait', text: '본인 동의를 기다리고 있어요' };
    const t = d.today;
    if (d.awayUntil && (!t || t.state !== 'alerted')) return { kind: 'off', text: `외출·입원 · ${md(d.awayUntil)}까지 쉬어요` };
    if (!t) return { kind: 'wait', text: `아직 오늘 모습이 없어요 · ${ampm(d.deadline)}에 확인해요` };
    if (t.state === 'asking') return { kind: 'ask', text: '오늘 아직 모습이 보이지 않아 안부를 묻고 있어요' };
    if (t.state === 'alerted') return { kind: 'warn', text: '아직 오늘 모습이 확인되지 않았어요' };
    if (t.state === 'skipped' && t.firstSeenAt) return { kind: 'ok', text: `오늘 첫 모습 ${hm(t.firstSeenAt)}` };   // 쉬는 날이어도 본 시각은 보여 줌
    if (t.state === 'skipped') {
      return { kind: 'off', text: t.skipReason === 'away' ? '외출·입원으로 오늘은 쉬어요'
        : t.skipReason === 'device' ? '감지 기기가 멈춰 있어 오늘은 확인하지 못했어요' : '내일부터 확인해요' };
    }
    if (t.firstSeenAt && !t.answeredAt) return { kind: 'ok', text: `오늘 첫 모습 ${hm(t.firstSeenAt)}` };
    const who = t.answeredOn === 'family_phone' ? `${esc((Sel.person(t.answeredBy) || {}).name || '가족')}님이 안부를 확인했어요`
      : "'괜찮아요'라고 답했어요";
    return { kind: 'ok', text: `${hm(t.answeredAt)}에 ${who}` };
  }
  const KIND_IC = { ok: 'sun', wait: 'clock', ask: 'comment-dots', warn: 'circle-exclamation', off: 'moon' };

  /* 집 카드 안 한 줄 (home.js) */
  function homeLine(h) {
    const s = status(h);
    if (!s) return '';
    return `<div class="dl-line dl-line--${s.kind}" data-daily="${h.id}">${ic(KIND_IC[s.kind])}<span>${s.text}</span></div>`;
  }

  /* 홈 화면 맨 위 카드 (home.js): 본인의 동의 부탁 · 안부 질문, 가족의 '안부를 확인했어요' */
  function homeCards(me) {
    if (!me.groupId) return '';
    return Sel.homes(me.groupId).map(h => {
      const d = daily(h); if (!d) return '';
      const mine = amWatched(h, me), name = esc(Sel.homeName(h, me));
      if (mine && d.enabled && !d.consentBy) {
        return `<section class="dl-card" data-daily-card="consent">${ic('hand-holding-heart', 'dl-card__ic')}<div class="dl-card__body">
          <b>가족이 '하루 첫 모습 확인'을 켜려고 해요</b><p>감지 폰이 오늘 처음 나를 본 시각만 가족에게 보내요. 영상은 보내지 않아요.</p>
          <div class="btn-pair"><button class="btn btn--ghost" data-action="daily.consent-info" data-id="${h.id}">자세히</button>
          <button class="btn btn--primary" data-action="daily.consent" data-id="${h.id}" data-v="1">동의하기</button></div></div></section>`;
      }
      const t = d.today;
      if (!active(d) || !t || (t.state !== 'asking' && t.state !== 'alerted')) return '';
      if (mine) {
        return `<section class="dl-card dl-card--ask" data-daily-card="ask">${ic('sun', 'dl-card__ic')}<div class="dl-card__body">
          <b>잘 지내세요?</b><p>오늘 아직 감지 폰에 모습이 보이지 않았어요. 괜찮으시면 눌러 주세요.</p>
          <button class="btn btn--primary btn--lg btn--block" data-action="daily.ok" data-id="${h.id}">네, 괜찮아요</button></div></section>`;
      }
      if (t.state !== 'alerted') return '';
      return `<section class="dl-card dl-card--warn" data-daily-card="missed">${ic('phone', 'dl-card__ic')}<div class="dl-card__body">
        <b>${name}: 아직 오늘 모습이 확인되지 않았어요</b><p>${ampm(d.deadline)}까지 감지 폰에 모습이 보이지 않았고, 30분 동안 답이 없었어요. 전화로 안부를 여쭤 보세요.</p>
        <button class="btn btn--soft btn--block" data-action="daily.ok" data-id="${h.id}">${ic('check')} 안부를 확인했어요</button></div></section>`;
    }).join('');
  }

  /* 집 상세 (family.js) */
  function detailSection(h, me) {
    const d = daily(h);
    if (!d) return '';
    const s = status(h);
    const ppl = watched(h);
    const mine = amWatched(h, me);
    const consentName = d.consentBy ? esc((Sel.person(d.consentBy) || {}).name || '본인') : '';
    const body = !ppl.length ? `<div class="empty" style="padding:14px">이 집에 지켜볼 분(감지 대상)이 연결되어 있지 않아요</div>`
      : `<div class="kv">
          <div class="kv__row" style="align-items:center"><span class="kv__k">사용</span><span class="kv__v">
            <button type="button" class="switch${d.enabled ? ' is-on' : ''}" role="switch" aria-checked="${d.enabled}" data-action="daily.toggle" data-id="${h.id}" aria-label="하루 첫 모습 확인 ${d.enabled ? '끄기' : '켜기'}"><span></span></button></span></div>
          <div class="kv__row" style="align-items:center"><span class="kv__k">확인 시각</span><span class="kv__v">
            <select class="dl-select" data-daily-deadline="${h.id}" aria-label="확인 시각">${DEADLINES.map(x => `<option value="${x}"${x === d.deadline ? ' selected' : ''}>${ampm(x)}</option>`).join('')}</select></span></div>
          <div class="kv__row" style="align-items:center"><span class="kv__k">외출·입원</span><span class="kv__v" style="display:flex;gap:10px;align-items:center;justify-content:flex-end">
            <span class="${d.awayUntil ? '' : 'muted'}">${d.awayUntil ? `${md(d.awayUntil)}까지` : '없음'}</span>
            <button class="link-btn" data-action="daily.away" data-id="${h.id}">${d.awayUntil ? '변경' : '설정'}</button></span></div>
          <div class="kv__row"><span class="kv__k">본인 동의</span><span class="kv__v">${d.consentBy ? `${consentName}님 동의함`
            : d.enabled ? '<span class="tag tag--warn">동의를 기다려요</span>' : '<span class="muted">켜면 본인에게 동의를 부탁해요</span>'}</span></div>
          ${s ? `<div class="kv__row"><span class="kv__k">오늘</span><span class="kv__v"><span class="dl-line dl-line--${s.kind}" style="margin:0">${ic(KIND_IC[s.kind])}<span>${s.text}</span></span></span></div>` : ''}
        </div>
        ${mine ? `<div class="btn-pair" style="margin-top:10px">${!d.consentBy ? `<button class="btn btn--primary" data-action="daily.consent" data-id="${h.id}" data-v="1">동의하기</button>`
          : `<button class="btn btn--ghost" data-action="daily.consent" data-id="${h.id}" data-v="0">동의 철회 (끄기)</button>`}</div>` : ''}`;
    return `<section class="section" id="daily-${h.id}"><div class="section__head"><h2 class="section__title">하루 첫 모습 확인</h2>
        <button class="link-btn" data-action="daily.consent-info" data-id="${h.id}">${ic('circle-info')} 어떻게 동작하나요</button></div>
      <div class="card card--pad">${body}</div>
      <p class="pv-src">정한 시각까지 감지 폰에 모습이 보이지 않으면 먼저 감지 폰과 본인 휴대폰에서 묻고, 30분 동안 답이 없으면 가족에게 알려요. 본인과 가족 모두 바꿀 수 있어요.</p></section>`;
  }

  /* ---------- 동작 ---------- */
  function explain(h) {
    const d = daily(h) || { deadline: '10:00' };
    return `<ol class="pv-steps">
      <li>감지 폰이 <b>오늘 처음 사람을 본 시각</b>만 가족에게 보내요. 영상이나 사진은 보내지 않아요.</li>
      <li>${ampm(d.deadline)}까지 모습이 보이지 않으면 감지 폰과 본인 휴대폰에서 <b>"잘 지내세요?"</b>라고 물어요.</li>
      <li>30분 동안 답도 없고 모습도 보이지 않으면 가족에게 <b>"전화로 안부를 여쭤 보세요"</b>라고 알려요. 하루에 한 번만 알려요.</li>
      <li>119에는 연락하지 않아요.</li>
      <li>외출하거나 입원할 때는 쉬게 할 수 있고, 본인은 언제든 동의를 철회해 끌 수 있어요.</li></ol>`;
  }
  async function run(el, fn, done) {
    try { await UI.busy(el, fn); } catch (e) { UI.showError(e); return false; }
    if (done) toast(done, 'ok');
    return true;
  }
  on('daily.consent-info', el => {
    const h = Sel.home(el.dataset.id); if (!h) return;
    const me = Sel.me(), d = daily(h) || {};
    const ask = amWatched(h, me) && !d.consentBy;
    openSheet({ title: '하루 첫 모습 확인', html: `${explain(h)}${ask ? `<div class="btn-pair" style="margin-top:14px">
        <button class="btn btn--ghost" data-action="daily.consent" data-id="${h.id}" data-v="0">동의하지 않아요</button>
        <button class="btn btn--primary" data-action="daily.consent" data-id="${h.id}" data-v="1">동의하기</button></div>` : ''}` });
  });
  on('daily.consent', async el => {
    const agree = el.dataset.v === '1';
    if (!agree) {
      const ok = await UI.confirm({ title: '하루 첫 모습 확인을 끌까요?', body: '가족에게 오늘 모습이 보이지 않았다는 알림이 가지 않아요. 다시 켜려면 동의가 필요해요.', ok: '끄기', cancel: '취소' });
      if (!ok) return;
    }
    if (await run(el, () => Act.dailyConsent(el.dataset.id, agree), agree ? '하루 첫 모습 확인을 시작했어요' : '하루 첫 모습 확인을 껐어요')) closeSheet();
  });
  on('daily.toggle', async el => {
    const h = Sel.home(el.dataset.id); if (!h) return;
    const d = daily(h), me = Sel.me(), turnOn = !d.enabled;
    if (turnOn && !amWatched(h, me)) {
      const ok = await UI.confirm({ title: '하루 첫 모습 확인을 켤까요?', body: `지켜보는 분(${watched(h).map(p => esc(p.name)).join(', ')})이 앱에서 동의해야 시작돼요. 동의를 부탁하는 알림을 보내요.`, ok: '켜기', cancel: '취소' });
      if (!ok) return;
    }
    await run(el, () => Act.dailySettings(h.id, turnOn, d.deadline), turnOn ? (amWatched(h, me) ? '하루 첫 모습 확인을 시작했어요' : '본인에게 동의를 부탁했어요') : '하루 첫 모습 확인을 껐어요');
  });
  document.addEventListener('change', async e => {
    const sel = e.target.closest && e.target.closest('[data-daily-deadline]'); if (!sel) return;
    const h = Sel.home(sel.dataset.dailyDeadline); if (!h) return;
    const d = daily(h);
    try { await Act.dailySettings(h.id, d.enabled, sel.value); toast(`확인 시각을 ${ampm(sel.value)}로 바꿨어요`, 'ok'); } catch (err) { UI.showError(err); }
  });
  on('daily.away', el => {
    const h = Sel.home(el.dataset.id); if (!h) return;
    const d = daily(h), today = isoDay(FD.Store.now());
    const max = isoDay(FD.Store.now() + 60 * 86400000);
    openSheet({ title: '외출·입원', html: `<p class="pv-sub">집을 비우는 동안 하루 첫 모습 확인을 쉬어요. 끝나는 날까지 쉬고 다음 날부터 다시 확인해요.</p>
      <button class="btn btn--soft btn--block" data-action="daily.away-set" data-id="${h.id}" data-v="${today}">오늘만 쉬기</button>
      ${UI.field({ id: 'dl-until', label: '끝나는 날 (최대 60일)', type: 'date', value: d.awayUntil || '' })}
      <button class="btn btn--primary btn--lg btn--block" data-action="daily.away-set" data-id="${h.id}">이 날까지 쉬기</button>
      ${d.awayUntil ? `<button class="btn btn--ghost btn--block" style="margin-top:8px" data-action="daily.away-set" data-id="${h.id}" data-v="clear">외출·입원 표시 풀기</button>` : ''}`,
      onMount: b => { const f = b.querySelector('#dl-until'); if (f) { f.min = today; f.max = max; } } });
  });
  on('daily.away-set', async el => {
    const v = el.dataset.v === 'clear' ? null : (el.dataset.v || UI.val('dl-until'));
    if (v === '') { UI.setError('dl-until', '끝나는 날을 골라 주세요.'); return; }
    if (await run(el, () => Act.dailyAway(el.dataset.id, v), v ? `${md(v)}까지 쉬어요` : '외출·입원 표시를 풀었어요')) closeSheet();
  });
  on('daily.ok', async el => {
    const h = Sel.home(el.dataset.id); if (!h) return;
    const mine = amWatched(h, Sel.me());
    await run(el, () => Act.dailyOk(h.id), mine ? '가족에게 괜찮다고 알렸어요' : '안부를 확인했다고 기록했어요');
  });

  FD.Daily = { homeLine, homeCards, detailSection, status };
})();
