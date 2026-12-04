/* ------------------------------------------------------------------
 * home.js — T-01 홈, S-01 기기 상세, S-02 낙상 이력 목록, S-03 낙상 이력 상세
 * ------------------------------------------------------------------ */
(function () {
  const FD = (window.FD = window.FD || {});
  const UI = FD.UI;
  const { esc, ic, on, openSheet, closeSheet, toast } = UI;
  const { Sel, Act } = FD.Store;
  const R = FD.Router;

  const openState = {};      // 집별 펼침 상태 (사용자가 직접 바꾼 값)
  let restOpen = false;      // "나머지 N곳" 펼침

  /* ------------------------------------------------------------
   * 홈 구성 요소
   * ---------------------------------------------------------- */
  function incidentBanner(inc, me) {
    const h = Sel.home(inc.homeId);
    const name = Sel.homeName(h, me);
    const role = Sel.roleIn(inc, me);
    let cls = '', icon = 'triangle-exclamation', t = '', s = '';
    if (inc.status === 'detected') {
      t = `${esc(name)} · ${esc(inc.location)} 낙상 감지`;
      s = `응답까지 <b data-cd="${inc.detectedAt + 60000}">--:--</b>`;
    } else if (inc.status === 'checking') {
      const who = Sel.person(inc.checkedBy);
      cls = ' incident-banner--calm'; icon = 'user-check';
      t = `${esc(who ? who.name : '가족')}님 확인 중`;
      s = `${esc(name)} · ${esc(inc.location)} · <span data-min="${inc.detectedAt}">--</span>`;
    } else {
      t = `${esc(name)} · ${esc(inc.location)} ${inc.status === 'help' ? '도움 요청' : '낙상 알림'}`;
      s = `모의 119 자동 신고까지 <b data-cd="${inc.autoReportAt}">--:--</b>`;
    }
    void role;
    return `<button class="incident-banner${cls}" data-action="incident.open" data-id="${inc.id}" aria-label="진행 중인 낙상 사고 열기">
      <span class="incident-banner__ic">${ic(icon)}</span>
      <span class="incident-banner__main"><span class="incident-banner__t" style="display:block">${t}</span><span class="incident-banner__s" style="display:block">${s}</span></span>
      ${ic('chevron-right', 'chev')}</button>`;
  }
  on('incident.open', el => FD.Emergency.open(el.dataset.id));

  // 실제 모드의 기기는 서버가 기기 신호로 상태를 계산 (d.live). '다시 연결' 같은 시연 동작은 시험 모드에서만
  const LIVE = FD.MODE === 'live';

  function devRow(d, canEdit) {
    const bad = d.status === 'disconnected', off = d.status === 'off';
    const cls = bad ? ' det-dev--bad' : off ? ' det-dev--off' : '';
    const t = FD.Store.now();
    let fix = '';
    // '방금부터'는 비문 (UX 점검 3-3): 방금이면 '방금 끊겼어요', 그 뒤로는 'N분 전부터'
    const since = UI.ago(t - d.since) === '방금' ? '방금 끊겼어요' : `<span data-ago="${d.since}">${UI.ago(t - d.since)}</span>부터`;
    if (bad && LIVE) {
      fix = `<div class="det-dev__fix"><span>${esc(UI.DEVICE_PROBLEM[d.problem] || '연결되지 않았어요')}${d.problem === 'never' ? '' : ` · ${since}`}</span></div>`;
    } else if (bad) {
      fix = `<div class="det-dev__fix"><span>${since} · 전원/와이파이 확인</span>${canEdit ? `<button class="btn btn--soft btn--sm" data-action="dev.reconnect" data-id="${d.id}">다시 연결</button>` : ''}</div>`;
    } else if (off) {
      // 실제 모드: 감지 켜기·끄기는 그 감지 기기에서만 (앱에서는 상태만 봄, 서버도 거절)
      fix = `<div class="det-dev__fix"><span>${UI.ago(t - d.since)}부터 감지를 쉬고 있어요${LIVE ? ' · 기기에서 켤 수 있어요' : ''}</span>${canEdit && !LIVE ? `<button class="btn btn--soft btn--sm" data-action="dev.quick-on" data-id="${d.id}">감지 켜기</button>` : ''}</div>`;
    }
    return `<div class="det-dev${cls}">
      <button class="det-dev__row" data-action="dev.open" data-id="${d.id}" aria-label="${esc(UI.deviceName(d))} ${UI.STATUS_LABEL[d.status]} · 상세보기">
        <span class="det-dev__ic">${ic(UI.DEVICE_ICON[d.type])}</span>
        <span class="det-dev__name">${esc(UI.deviceName(d))}</span>
        <span class="det-dev__state">${UI.STATUS_LABEL[d.status]}</span>
        <span class="det-dev__more" aria-hidden="true">상세보기${ic('chevron-right')}</span>
      </button>${fix}</div>`;
  }

  function homeCard(h, me, activeIncs) {
    const sum = Sel.homeSummary(h);
    const abnormal = sum.kind !== 'ok';
    const incident = activeIncs.find(i => i.homeId === h.id);
    const isOpen = openState[h.id] !== undefined ? openState[h.id] : (abnormal || !!incident);
    const devs = Sel.devices(h.id).slice().sort((a, b) => (a.status === 'ok') - (b.status === 'ok'));
    const canEdit = Sel.isHomeAdmin(h.id, me);   // 기기 추가·수정은 그 집의 관리자만
    const icon = { ok: 'shield-halved', warn: 'triangle-exclamation', none: 'plus' }[sum.kind] || 'circle-pause';
    const summary = `${sum.title} · ${sum.detail}`;
    return `<section class="det-home det-home--${incident ? 'incident' : sum.kind}${isOpen ? ' is-open' : ''}" aria-label="${esc(Sel.homeName(h, me))} 감지 현황">
      <button class="det-home__head" data-action="home.toggle" data-id="${h.id}" aria-expanded="${isOpen}">
        <span class="det-ic det-ic--${incident ? 'stop' : sum.kind}">${ic(incident ? 'bell' : icon)}</span>
        <span style="flex:1;min-width:0"><span class="det-home__name" style="display:block">${esc(Sel.homeName(h, me))}</span>
        <span class="det-home__sum k-${incident ? 'stop' : sum.kind}" style="display:block">${incident ? '낙상 사고 진행 중' : esc(summary)}</span></span>
        ${ic('chevron-down', 'det-home__caret')}</button>
      ${FD.Daily ? FD.Daily.homeLine(h) : ''}
      <div class="det-home__devs">${devs.length ? devs.map(d => devRow(d, canEdit)).join('') : `<div class="det-dev"><div class="det-dev__fix" style="margin:0"><span>아직 연결된 감지 기기가 없어요</span>${canEdit ? `<button class="btn btn--soft btn--sm" data-action="home.add-device" data-id="${h.id}">기기 연결하기</button>` : ''}</div></div>`}</div>
    </section>`;
  }
  on('home.toggle', el => {
    const id = el.dataset.id; const card = el.closest('.det-home');
    const now = !card.classList.contains('is-open');
    openState[id] = now; card.classList.toggle('is-open', now); el.setAttribute('aria-expanded', now);
  });
  on('home.rest', el => {
    restOpen = !restOpen;
    const box = document.getElementById('rest-list'); if (box) box.style.display = restOpen ? 'block' : 'none';
    el.querySelector('.det-home__caret').style.transform = restOpen ? 'rotate(180deg)' : '';
  });
  on('home.add-device', el => FD.Sheets.addDevice(el.dataset.id));

  function homesSection(me) {
    if (!me.groupId) return '';
    const all = Sel.homes(me.groupId);
    if (!all.length) {
      return `<div class="card card--pad empty" style="margin-bottom:12px">${ic('house-circle-exclamation')}등록된 집이 없어요.<br>가족 탭에서 집 정보를 입력할 수 있어요.</div>`;
    }
    const active = Sel.incidentsFor(me).filter(i => !Sel.isTerminal(i));
    const info = all.map(h => ({ h, sum: Sel.homeSummary(h), inc: active.some(i => i.homeId === h.id), mine: me.homeIds.includes(h.id) }));
    const rank = x => x.inc ? 0 : x.sum.kind !== 'ok' ? 1 : x.mine ? 2 : 3;
    info.sort((a, b) => rank(a) - rank(b));
    const normals = info.filter(x => rank(x) >= 2);
    const lead = info.filter(x => rank(x) < 2);
    let html = lead.map(x => homeCard(x.h, me, active)).join('');
    if (normals.length > 2) {
      const first = normals[0], rest = normals.slice(1);
      html += homeCard(first.h, me, active);
      html += `<button class="det-more" data-action="home.rest" aria-expanded="${restOpen}"><span class="det-ic det-ic--ok">${ic('shield-halved')}</span><span style="flex:1">나머지 ${rest.length}곳 · 모두 정상</span>${ic('chevron-down', 'det-home__caret')}</button>
        <div id="rest-list" style="display:${restOpen ? 'block' : 'none'}">${rest.map(x => homeCard(x.h, me, active)).join('')}</div>`;
    } else html += normals.map(x => homeCard(x.h, me, active)).join('');
    return html;
  }

  /* 이 휴대폰으로 감지하기 카드 (실제 모드, Android 앱 안에서만). 휴대폰의 상태는 비동기로 받아 오고, 바뀌었을 때만 다시 그림 */
  function selfCard() {
    if (!UI.nativeDetector() || !FD.DeviceConnect) return '';
    const S = FD.DeviceConnect.self;
    S.status().then(r => { if (r && r.changed && R.path() === '/') R.refresh(); });
    const s = S.last;
    if (s && s.paired) {
      const on_ = s.enabled && s.detecting;
      const sub = s.held ? "로그아웃해서 감지를 멈췄어요. '상태 보기'에서 다시 켤 수 있어요"
        : !s.enabled ? '감지를 꺼 두었어요' : s.detecting ? '카메라로 낙상을 감지하고 있어요' : '카메라가 아직 준비되지 않았어요';
      return `<div class="phone-card${on_ ? ' is-on' : ''}"><span class="phone-card__ic">${ic('mobile-screen')}</span><span class="phone-card__main"><span class="phone-card__t" style="display:block">${on_ ? '<i class="live-dot"></i>' : ''}이 휴대폰${s.location ? ' · ' + esc(s.location) : ''}</span><span class="phone-card__s" style="display:block">${sub}</span></span>
        <button class="btn btn--sm${on_ ? '' : ' btn--primary'}"${on_ ? ' style="background:rgba(255,255,255,.2);color:#fff"' : ''} data-action="home.self">상태 보기</button></div>`;
    }
    return `<div class="phone-card"><span class="phone-card__ic">${ic('mobile-screen')}</span><span class="phone-card__main"><span class="phone-card__t" style="display:block">이 휴대폰으로 감지하기</span><span class="phone-card__s" style="display:block">짧은 확인 뒤 이 휴대폰으로 바로 감지해요</span></span>
      <button class="btn btn--primary btn--sm" data-action="home.self">연결하기</button></div>`;
  }
  on('home.self', () => FD.DeviceConnect.self.start());

  function phoneCard(me) {
    if (!me.isTarget) {
      return `<div class="phone-card"><span class="phone-card__ic">${ic('bell')}</span><span class="phone-card__main"><span class="phone-card__t" style="display:block">알림만 받는 중</span><span class="phone-card__s" style="display:block">가족의 낙상 알림을 받고 있어요</span></span>
        <button class="btn btn--primary btn--sm" data-action="home.enable">낙상 감지 켜기</button></div>`;
    }
    // 실제 모드: Android 앱 안에서만 '이 휴대폰으로 감지하기' (devices.js). 휴대폰이 알려 준 연결 상태 그대로 표시
    if (LIVE) {
      const own = selfCard();
      if (own || UI.nativeDetector()) return own;
      const p = FD.Demo && FD.Demo.myPhone(me);   // 시연으로 연결한 이 휴대폰
      if (p) {
        return `<div class="phone-card is-on"><span class="phone-card__ic">${ic('mobile-screen')}</span><span class="phone-card__main"><span class="phone-card__t" style="display:block"><i class="live-dot"></i>이 휴대폰 · ${esc(p.location)}</span><span class="phone-card__s" style="display:block">카메라로 낙상을 감지하고 있어요</span></span>
          <button class="btn btn--sm" style="background:rgba(255,255,255,.2);color:#fff" data-action="dev.open" data-id="${p.id}">상태 보기</button></div>`;
      }
      return `<div class="phone-card"><span class="phone-card__ic">${ic('mobile-screen')}</span><span class="phone-card__main"><span class="phone-card__t" style="display:block">이 휴대폰으로 감지하기</span><span class="phone-card__s" style="display:block">짧은 확인 뒤 이 휴대폰으로 바로 감지해요</span></span>
        <button class="btn btn--primary btn--sm" data-action="home.self">연결하기</button></div>`;
    }
    if (me.phoneCamera) {
      return `<div class="phone-card is-on"><span class="phone-card__ic">${ic('mobile-screen')}</span><span class="phone-card__main"><span class="phone-card__t" style="display:block"><i class="live-dot"></i>이 휴대폰으로 감지 중</span><span class="phone-card__s" style="display:block">이 휴대폰 카메라를 쓰고 있어요</span></span>
        <button class="btn btn--sm" style="background:rgba(255,255,255,.2);color:#fff" data-action="phone.off">감지 끄기</button></div>`;
    }
    return `<div class="phone-card"><span class="phone-card__ic">${ic('mobile-screen')}</span><span class="phone-card__main"><span class="phone-card__t" style="display:block">이 휴대폰으로 감지하기</span><span class="phone-card__s" style="display:block">꺼짐</span></span>
      <button class="btn btn--primary btn--sm" data-action="phone.on">감지하기</button></div>`;
  }
  on('home.enable', () => FD.Onboarding.startEnable());
  on('phone.on', () => { Act.phoneCamera(Sel.meId(), true); toast('이 휴대폰으로 감지를 시작했어요', 'ok'); });
  on('phone.off', async () => {
    const ok = await UI.confirm({ title: '감지를 끌까요?', body: '끄면 이 휴대폰 앞에서 넘어져도 가족에게 알림이 가지 않아요.', ok: '감지 끄기', cancel: '취소', danger: true });
    if (ok) { Act.phoneCamera(Sel.meId(), false); toast('이 휴대폰의 감지를 껐어요'); }
  });

  /* 받침이 있으면 '을', 없으면 '를' (복용약을, 주소를). followup.js 의 iGa 와 같은 방식 */
  const eulReul = w => { const c = String(w).charCodeAt(String(w).length - 1); return c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28 ? '을' : '를'; };

  /* 설정 미완료 항목 */
  function todos(me) {
    const out = [];
    me.homeIds.map(id => Sel.home(id)).filter(Boolean).forEach(h => {
      const nm = Sel.homeName(h, me);
      // 기기 0대: 고장이 아니라 할 일 (기기 추가는 그 집의 관리자만). 시연 기기도 Sel.devices 에 들어감 (demo.js)
      if (Sel.isHomeAdmin(h.id, me) && !Sel.devices(h.id).length) out.push({ t: `${nm} 감지 기기를 연결해 주세요`, a: 'todo.device', id: h.id });
      if (!h.address) out.push({ t: `${nm} 주소를 입력해 주세요`, a: 'todo.address', id: h.id });
      // 현관: 출입 방식이 미설정이거나 비밀번호 방식인데 미등록일 때만 (열쇠·현관 없음·잠금장치 없음은 할 일 없음)
      // 현관은 그 집의 관리자만 바꿀 수 있으므로 구성원에게는 보이지 않음
      if (Sel.isHomeAdmin(h.id, me)) ['central', 'door'].forEach(kind => {
        const e = UI.entrance(h, kind);
        if (!e.method) out.push({ t: `${nm} ${e.name} 출입 방식을 알려 주세요`, a: 'todo.pw', id: h.id, key: e.pwKey });
        else if (e.needsInput) out.push({ t: `${nm} ${e.name} 비밀번호를 등록해 주세요`, a: 'todo.pw', id: h.id, key: e.pwKey });
      });
    });
    if (me.isTarget) {
      const missing = [];
      if (!me.birth) missing.push('생년월일');
      if (me.conditions == null) missing.push('지병');
      if (me.medications == null) missing.push('복용약');
      if (missing.length) out.push({ t: `${missing.join('·')}${eulReul(missing[missing.length - 1])} 입력해 주세요`, a: 'todo.profile' });
    }
    return out;
  }
  on('todo.device', el => FD.Sheets.addDevice(el.dataset.id));
  on('todo.address', el => FD.Sheets.editAddress(el.dataset.id));
  on('todo.pw', el => FD.Sheets.password(el.dataset.id, el.dataset.key));
  on('todo.profile', () => R.go('/settings/profile'));

  /* 알림을 받을 준비 (UX 점검 R8·권5)
     - 가족 알림은 그 집의 감지 대상이 아닌 그룹 가족에게 감: 그룹의 모두가 그 집의 감지 대상이면 받을 사람이 없음
     - 이 기기에서 휴대폰 알림(푸시)을 받을 수 없음: 낙상 지킴이 앱 밖(브라우저). 알림을 받아야 하는 가족(감지 대상이 아닌 분)에게만, 한 줄 */
  const PUSH_HINT_KEY = id => 'fd.pushHint.' + id;
  function pushHintHidden(me) { try { return localStorage.getItem(PUSH_HINT_KEY(me.id)) === '1'; } catch (e) { return false; } }
  function alertWarnings(me) {
    const out = [];
    if (!me.groupId) return out;
    const people = Sel.people(me.groupId);
    Sel.homes(me.groupId).forEach(h => {
      if (people.length && people.every(p => p.isTarget && p.homeIds.includes(h.id))) {
        out.push({ t: `${Sel.homeName(h, me)}: 넘어졌을 때 알림을 받을 가족이 없어요 · 가족 초대하기`, a: 'todo.invite' });
      }
    });
    if (LIVE && !me.isTarget && !(FD.Push && FD.Push.available()) && !pushHintHidden(me)) {
      out.push({ t: '이 기기에서는 휴대폰 알림을 받을 수 없어요. 낙상 지킴이 앱을 설치하면 받을 수 있어요', dismiss: 'todo.push-hide', kind: 'push' });
    }
    return out;
  }
  on('todo.invite', () => R.go('/family/invite'));
  on('todo.push-hide', () => {
    try { localStorage.setItem(PUSH_HINT_KEY(Sel.meId()), '1'); } catch (e) { /* 이번 화면에서만 숨김 */ }
    const row = document.querySelector('[data-todo="push"]');
    const card = row && row.closest('.todo-card');
    if (row) row.remove();
    if (card && !card.querySelector('.todo-item')) card.remove();
  });
  function todoItem(x) {
    if (x.dismiss) {
      return `<div class="todo-item" data-todo="${x.kind}"><span>${esc(x.t)}</span><button class="btn btn--soft btn--sm" data-action="${x.dismiss}">알겠어요</button></div>`;
    }
    return `<button class="todo-item" data-action="${x.a}" data-id="${x.id || ''}" data-key="${x.key || ''}"><span>${esc(x.t)}</span>${ic('chevron-right', 'chev')}</button>`;
  }

  function recentSection(me) {
    const t = FD.Store.now();
    const items = Sel.history().filter(x => x.groupId === me.groupId && t - x.detectedAt <= 7 * 86400000).slice(0, 3);
    return `<section class="section" aria-labelledby="recent-h">
      <div class="section__head"><h2 class="section__title" id="recent-h">최근 알림</h2><button class="link-btn" data-action="hist.list">더보기</button></div>
      <div class="card">${items.length ? items.map(historyRow).join('') : `<div class="empty">${ic('bell-slash')}최근 낙상 알림이 없어요</div>`}</div>
    </section>`;
  }
  on('hist.list', () => R.go('/history'));

  const resultLabel = x => UI.resultLabel(x);   // 잘못 감지(falseAlarm)는 '잘못 감지'
  function resultIcon(r) { return { self: 'user-check', family: 'people-group', reported: 'truck-medical', auto_reported: 'robot' }[r] || 'bell'; }
  function historyRow(x) {
    const h = Sel.home(x.homeId);
    const name = h ? Sel.homeName(h) : '집';
    return `<button class="recent-item" data-action="hist.open" data-id="${x.id}">
      <span class="recent-ic recent-ic--${x.result}">${ic(resultIcon(x.result))}</span>
      <span style="flex:1;min-width:0"><span class="row__title" style="display:block">${esc(name)} · ${esc(x.location)}</span>
      <span class="row__sub" style="display:block">${UI.dateTime(x.detectedAt)}</span></span>
      <span class="tag ${x.result === 'self' ? 'tag--ok' : x.result === 'family' ? 'tag--info' : 'tag--stop'}">${resultLabel(x)}</span></button>`;
  }
  on('hist.open', el => R.go('/history/' + el.dataset.id));

  /* 홈 위쪽 요약: 내 그룹의 모든 집 기기를 모아 '감지 중 / 전체' 원형 표시.
     제목 순서: 진행 중인 낙상 > 안부 확인 필요(하루 첫 모습, daily.js) > 기기 문제 > 기기 없음(할 일) > 모두 감지 중 */
  function heroSummary(me, incs) {
    if (!me.groupId) return '';
    const homes = Sel.homes(me.groupId);
    const sums = homes.map(h => Sel.homeSummary(h));
    if (!sums.length) return '';
    const working = sums.reduce((n, x) => n + x.working, 0);
    const total = sums.reduce((n, x) => n + x.total, 0);
    const pct = total ? Math.round(working / total * 100) : 0;
    const dailyAlert = homes.some(h => h.daily && h.daily.today && h.daily.today.state === 'alerted');
    const title = incs.length ? '낙상 사고에 대응하고 있어요'
      : dailyAlert ? '안부 확인이 필요한 집이 있어요'
      : sums.some(x => x.kind !== 'ok' && x.kind !== 'none') ? '확인이 필요한 기기가 있어요'
      : sums.some(x => x.kind === 'none') ? '감지 기기를 연결해 주세요' : '모든 기기가 감지 중이에요';
    const count = total ? `${total}대 중 ${working}대 감지 중` : '연결된 기기 없음';
    return `<div class="home-hero__sum">
      <div class="hero-ring" style="--p:${pct}" role="img" aria-label="기기 ${count}"><span class="hero-ring__track"></span><span class="hero-ring__txt">${working}/${total}<small>감지 중</small></span></div>
      <div class="home-hero__msg"><p class="home-hero__t">${title}</p><p class="home-hero__s">집 ${sums.length}곳 · ${count}</p></div>
    </div>`;
  }

  /* ------------------------------------------------------------
   * T-01 홈
   * ---------------------------------------------------------- */
  R.register('/', () => {
    const me = Sel.me();
    const incs = Sel.incidentsFor(me).filter(i => !Sel.isTerminal(i)).sort((a, b) => (Sel.deadline(a) - Sel.deadline(b)) || (a.detectedAt - b.detectedAt));
    const td = todos(me);
    const aw = alertWarnings(me);
    const hr = new Date(FD.Store.now()).getHours();
    const hello = hr < 6 ? '늦은 시간이에요' : hr < 12 ? '좋은 아침이에요' : hr < 18 ? '안녕하세요' : '편안한 저녁이에요';
    const unread = Sel.notifsFor(me).filter(n => n.read === false).length;
    return `<header class="home-head"><div class="home-head__top"><span class="home-head__avatar" aria-hidden="true">${esc((me.name || '').slice(0, 1))}</span>
        <div class="home-head__who"><p class="home-head__hello">${hello}, ${esc(me.name)}님</p><h1 class="home-head__title">${esc(Sel.group(me.groupId) ? Sel.group(me.groupId).name : '낙상 감지')}</h1></div>
        <button class="icon-btn home-head__bell" data-action="notif.open" aria-label="알림${unread ? ` (읽지 않은 알림 ${unread}개)` : ''}">${ic('bell')}${unread ? '<i class="home-head__dot" aria-hidden="true"></i>' : ''}</button></div>
        ${heroSummary(me, incs)}</header>
      <div class="home-body">
        ${FD.Demo ? FD.Demo.watchingBanner(me) : ''}
        ${incs.map(i => incidentBanner(i, me)).join('')}
        ${FD.Followup ? FD.Followup.homeCards(me) : ''}
        ${FD.Daily ? FD.Daily.homeCards(me) : ''}
        <section aria-labelledby="det-h"><div class="section__head"><h2 class="section__title" id="det-h">감지 현황</h2></div>${homesSection(me)}</section>
        ${phoneCard(me)}
        ${aw.length ? `<section class="todo-card todo-card--alert" aria-label="알림 받을 준비"><p class="todo-card__head">${ic('bell')} 알림을 받을 준비를 확인해 주세요</p>
          ${aw.map(todoItem).join('')}</section>` : ''}
        ${td.length ? `<section class="todo-card" aria-label="설정 미완료"><p class="todo-card__head">${ic('list-check')} 아직 마치지 않은 설정이 있어요</p>
          ${td.map(todoItem).join('')}</section>` : ''}
        ${recentSection(me)}
      </div>`;
  }, { tab: 'home', live: true });

  /* ------------------------------------------------------------
   * 알림센터: 나에게 온 알림 기록 (낙상 사고 진행, 가족·집 변경). 열면 읽음으로 표시
   * ---------------------------------------------------------- */
  const NOTIF_ICON = { family_alert: 'triangle-exclamation', help: 'hand', self_ok: 'user-check', checked: 'user-check',
    closed: 'circle-check', reported: 'truck-medical', auto_reported: 'truck-medical', redetected: 'person-falling',
    checking_reminder: 'clock', checker_left: 'triangle-exclamation', followup_due: 'clipboard-check', followup_reminder: 'clipboard-check',
    followup_missed: 'triangle-exclamation', followup_now: 'triangle-exclamation', followup_today: 'hospital', followup_symptom: 'triangle-exclamation', device_problem: 'triangle-exclamation', device_back: 'circle-check', device_low_battery: 'battery-quarter', home_changed: 'house',
    daily_consent: 'hand-holding-heart', daily_missed: 'phone', daily_seen: 'sun', member_joined: 'user-plus', member_removed: 'user-minus' };
  on('notif.open', () => R.go('/notifications'));
  /* 사고 없는 알림도 눌러서 관련 화면으로 (UX 점검 2-4·권12): 집·기기·하루 첫 모습 → 그 집 상세, 가족 참여·내보냄 → 가족 탭 */
  function notifTarget(n) {
    if (n.incidentId) return null;
    const k = n.kind || '';
    if (/^(daily_|device_)/.test(k) || k === 'home_changed') return n.homeId && Sel.home(n.homeId) ? '/family/home/' + n.homeId : null;
    if (k === 'member_joined' || k === 'member_removed') return '/family';
    return null;
  }
  on('notif.item', el => {
    if (el.dataset.go) { R.go(el.dataset.go); return; }
    const inc = Sel.incident(el.dataset.inc);
    if (!inc) return;
    if (Sel.isTerminal(inc)) R.go('/history/' + inc.id);
    else if (FD.Emergency) FD.Emergency.open(inc.id);
  });
  R.register('/notifications', () => {
    const me = Sel.me();
    const list = Sel.notifsFor(me).slice().sort((a, b) => b.at - a.at);
    return {
      html: `${UI.subHeader('알림')}<div class="page page--tight">
        <div class="card">${list.length ? list.map(n => { const go = notifTarget(n), can = !!(n.incidentId || go);
          return `<button class="row" data-action="notif.item" data-kind="${esc(n.kind || '')}" data-inc="${esc(n.incidentId || '')}" data-go="${esc(go || '')}" ${can ? '' : 'disabled'}>
          <span class="det-dev__ic">${ic(NOTIF_ICON[n.kind] || 'bell')}</span>
          <span class="row__main"><span class="row__title"${n.read === false ? ' style="font-weight:800"' : ''}>${esc(n.text)}</span><span class="row__sub">${UI.dateTime(n.at)}</span></span>
          ${can ? ic('chevron-right', 'chev') : ''}</button>`; }).join('') : `<div class="empty">${ic('bell-slash')}받은 알림이 없어요</div>`}</div>
      </div>`,
      mount: () => {
        if (list.some(n => n.read === false)) Promise.resolve().then(() => Act.markNotifsRead()).catch(() => { /* 다음에 다시 표시 */ });
      }
    };
  }, { parent: '/', live: true });

  /* ------------------------------------------------------------
   * S-01 기기 상세 (바텀시트)
   * ---------------------------------------------------------- */
  function deviceHtml(d, editing) {
    const me = Sel.me();
    const canEdit = Sel.isHomeAdmin(d.homeId, me);   // 기기 이름·삭제는 그 집의 관리자만
    const h = Sel.home(d.homeId);
    const t = FD.Store.now();
    const tagCls = d.status === 'ok' ? 'tag--ok' : d.status === 'off' ? '' : 'tag--stop';
    if (editing && canEdit) {
      // 실제 기기의 종류는 연결할 때 정해짐 (위치 이름만 바꿈)
      return `${LIVE ? '' : `<div class="label">기기 종류</div>
        <div class="segmented" style="margin-bottom:16px">
          <button type="button" class="${editing.type === 'homecam' ? 'is-on' : ''}" data-action="devs.type" data-type="homecam">홈캠</button>
          <button type="button" class="${editing.type === 'cctv' ? 'is-on' : ''}" data-action="devs.type" data-type="cctv">CCTV</button>
        </div>`}
        ${UI.field({ id: 'devs-loc', label: '위치 이름', value: editing.location, maxlength: 20, onenter: 'devs.save' })}
        <div class="confirm__actions"><button class="btn btn--ghost btn--block" data-action="devs.cancel">취소</button><button class="btn btn--primary btn--block" data-action="devs.save">저장</button></div>`;
    }
    return `<div style="display:flex;align-items:center;gap:14px;margin-bottom:14px">
        <span class="det-ic det-ic--${d.status === 'ok' ? 'ok' : d.status === 'off' ? 'warn' : 'stop'}" style="width:54px;height:54px;border-radius:16px;font-size:22px">${ic(UI.DEVICE_ICON[d.type])}</span>
        <div><p style="font-weight:800;font-size:19px">${esc(UI.deviceName(d))}</p><p class="row__sub">${esc(Sel.homeName(h, me))}</p></div>
        <span class="tag ${tagCls}" style="margin-left:auto">${UI.STATUS_LABEL[d.status]}</span></div>
      ${d.demo ? FD.Demo.deviceInfo(d) : LIVE ? liveDeviceInfo(d, t) : `
      ${d.status !== 'ok' ? `<p class="row__sub" style="margin-bottom:12px">${UI.ago(t - d.since)}부터 ${d.status === 'off' ? '감지를 쉬고 있어요' : '연결되지 않았어요'}</p>` : ''}
      ${d.status === 'disconnected' ? `<div class="notice notice--warn" style="margin-bottom:14px">${ic('wrench')}<div><b>이렇게 확인해 보세요</b><br>1. 기기 전원이 켜져 있는지 확인해 주세요.<br>2. 와이파이 연결 상태를 확인해 주세요.<br>3. 그래도 안 되면 공유기와 기기를 껐다 켜 주세요.</div></div>` : ''}`}
      ${FD.Demo ? `<div style="margin-bottom:12px">${FD.Demo.liveButton(d)}</div>` : ''}
      ${canEdit && d.demo ? `<button class="btn btn--danger-ghost btn--block" data-action="demo.remove" data-id="${d.id}">${ic('trash')} 연결 해제</button>`
        : canEdit ? `<div class="stack">
          ${d.status === 'disconnected' && !LIVE ? `<button class="btn btn--primary btn--lg btn--block" data-action="devs.reconnect" data-id="${d.id}">다시 연결</button>` : ''}
          ${LIVE ? `<div class="notice">${ic('circle-info')}<span>감지 켜기·끄기는 그 감지 기기에서 직접 할 수 있어요. 여기서는 상태만 볼 수 있어요.</span></div>` : `
          ${d.status === 'ok' ? `<button class="btn btn--ghost btn--block" data-action="devs.off" data-id="${d.id}">${ic('power-off')} 감지 끄기</button>` : ''}
          ${d.status === 'off' ? `<button class="btn btn--primary btn--lg btn--block" data-action="devs.on" data-id="${d.id}">감지 켜기</button>` : ''}`}
          <div class="btn-pair"><button class="btn btn--soft" data-action="devs.edit">${ic('pen')} ${LIVE ? '위치 이름 수정' : '이름·위치 수정'}</button><button class="btn btn--danger-ghost" data-action="devs.remove" data-id="${d.id}">${ic('trash')} 기기 삭제</button></div>
        </div>`
        : `<div class="notice">${ic('lock')}<span>이 집의 관리자만 설정을 바꿀 수 있어요. 상태는 그룹 가족 모두 볼 수 있어요.</span></div>`}`;
  }

  /* 실제 기기: 서버가 받은 신호 그대로 (마지막 신호, 연결 확인 신호, 연결 안 됨 이유와 확인할 것) */
  const PHONE_TIPS = {
    never: ['감지할 휴대폰에서 이 앱을 열어 연결 코드를 입력했는지 확인해 주세요.', '휴대폰이 와이파이나 데이터에 연결돼 있는지 확인해 주세요.'],
    offline: ['감지 휴대폰이 켜져 있고 충전기가 꽂혀 있는지 확인해 주세요.', "감지 휴대폰에서 이 앱의 감지 화면을 열어 '감지 중'인지 확인해 주세요.", '와이파이나 데이터 연결을 확인해 주세요.'],
    camera: ['감지 휴대폰에서 이 앱의 카메라 권한이 허용돼 있는지 확인해 주세요.', '다른 앱이 카메라를 쓰고 있지 않은지 확인해 주세요.']
  };
  const PC_TIPS = {
    never: ['감지 기기에서 연결 코드를 입력한 뒤 감지 프로그램이 켜져 있는지 확인해 주세요.', '기기가 와이파이에 연결돼 있는지 확인해 주세요.'],
    offline: ['기기 전원과 감지 프로그램이 켜져 있는지 확인해 주세요.', '와이파이 연결 상태를 확인해 주세요.'],
    camera: ['카메라가 기기에 제대로 연결돼 있는지 확인해 주세요.', '다른 프로그램이 카메라를 쓰고 있지 않은지 확인해 주세요.']
  };
  function liveDeviceInfo(d, t) {
    const tips = (d.type === 'pc' ? PC_TIPS : PHONE_TIPS)[d.problem];
    const row = (k, v) => `<div class="kv__row"><span class="kv__k">${k}</span><span class="kv__v">${v}</span></div>`;
    return `${d.status === 'off' ? `<p class="row__sub" style="margin-bottom:12px"><span data-ago="${d.since}">${UI.ago(t - d.since)}</span>부터 감지를 쉬고 있어요. 그 기기에서 감지를 켜기 전에는 이 기기의 낙상으로 알림이 가지 않아요.</p>` : ''}
      ${d.status === 'disconnected' ? `<div class="notice notice--warn" style="margin-bottom:14px">${ic('wrench')}<div><b>${esc(UI.DEVICE_PROBLEM[d.problem] || '연결되지 않았어요')}</b>${(tips || []).map((x, i) => `<br>${i + 1}. ${esc(x)}`).join('')}</div></div>` : ''}
      <div class="kv" style="margin-bottom:14px">
        ${row('마지막 신호', d.lastSeenAt ? `<span data-ago="${d.lastSeenAt}">${UI.ago(t - d.lastSeenAt)}</span>` : '아직 없음')}
        ${d.battery != null ? row('배터리', `${esc(d.battery)}%${d.charging ? ' · 충전 중' : ''}`) : ''}
        ${d.hot ? row('휴대폰 온도', '뜨거워요. 그늘진 곳으로 옮겨 주세요') : ''}
        ${d.lastTestAt ? row('연결 확인 신호', `${esc(UI.dateTime(d.lastTestAt))} 받음`) : ''}
        ${row('연결한 날', esc(UI.dateTime(d.createdAt)))}
      </div>`;
  }

  let devSheet = null, devEditing = null, devId = null;
  function openDevice(id) {
    devId = id; devEditing = null;
    const d = Sel.device(id); if (!d) return;
    devSheet = openSheet({
      title: '기기 상세', html: deviceHtml(d, null),
      refresh: api => { const x = Sel.device(devId); if (!x) { api.close(); return; } if (!devEditing) api.replace(deviceHtml(x, null)); },
      onClose: () => { devSheet = null; devId = null; }
    });
  }
  const redrawDev = () => { const d = Sel.device(devId); if (d && devSheet) devSheet.replace(deviceHtml(d, devEditing)); };
  on('dev.open', el => openDevice(el.dataset.id));

  async function reconnect(id, fromSheet) {
    const btn = document.querySelector(`[data-id="${id}"][data-action="${fromSheet ? 'devs.reconnect' : 'dev.reconnect'}"]`);
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner spinner--dark"></span> 연결하는 중'; }
    await new Promise(r => setTimeout(r, 1300));
    Act.updateDevice(id, { status: 'ok' });
    toast('다시 연결했어요', 'ok');
  }
  on('dev.reconnect', el => reconnect(el.dataset.id, false));
  on('devs.reconnect', el => reconnect(el.dataset.id, true));
  /* 실제 모드는 서버에 저장된 뒤에만 완료 안내 (실패하면 서버의 이유를 보여 줌). 시험 모드는 바로 끝남 */
  async function deviceCall(el, fn, done) {
    try { await UI.busy(el, fn); } catch (e) { UI.showError(e); return false; }
    if (done) toast(done[0], done[1]);
    return true;
  }
  on('dev.quick-on', el => deviceCall(el, () => Act.updateDevice(el.dataset.id, { status: 'ok' }), ['감지를 켰어요', 'ok']));
  on('devs.on', el => deviceCall(el, () => Act.updateDevice(el.dataset.id, { status: 'ok' }), ['감지를 켰어요', 'ok']));
  on('devs.off', async el => {
    const d0 = Sel.device(el.dataset.id);
    const ok = await UI.confirm({ title: '감지를 끌까요?', body: `끄면 ${d0 ? d0.location : '이 공간'}에서 넘어져도 가족에게 알림이 가지 않아요.`, ok: '감지 끄기', cancel: '취소', danger: true });
    if (ok) await deviceCall(el, () => Act.updateDevice(el.dataset.id, { status: 'off' }), ['감지를 껐어요']);
  });
  on('devs.edit', () => { const d = Sel.device(devId); devEditing = { type: d.type, location: d.location }; redrawDev(); });
  on('devs.cancel', () => { devEditing = null; redrawDev(); });
  on('devs.type', el => { devEditing.location = UI.val('devs-loc'); devEditing.type = el.dataset.type; redrawDev(); });
  on('devs.save', async el => {
    const loc = UI.val('devs-loc');
    if (!loc) { UI.setError('devs-loc', '위치 이름을 입력해 주세요.'); return; }
    try { await UI.busy(el, () => Act.updateDevice(devId, LIVE ? { location: loc } : { type: devEditing.type, location: loc })); }
    catch (e) { UI.showError(e, { location: 'devs-loc' }); return; }
    devEditing = null; redrawDev(); toast('저장했어요', 'ok');
  });
  on('devs.remove', async el => {
    const ok = await UI.confirm({ title: '기기를 삭제할까요?', body: LIVE ? '삭제하면 이 기기의 연결이 끊어져 더 이상 낙상을 감지하지 않아요. 다시 쓰려면 새 연결 코드로 연결해야 해요.' : '삭제하면 이 기기로는 더 이상 낙상을 감지하지 않아요.', ok: '삭제', cancel: '취소', danger: true });
    if (ok && await deviceCall(el, () => Act.removeDevice(el.dataset.id))) { closeSheet(); toast('기기를 삭제했어요'); }
  });

  /* ------------------------------------------------------------
   * S-02 낙상 이력 목록
   * ---------------------------------------------------------- */
  const filt = { home: 'all', person: 'all' };
  R.register('/history', () => {
    const me = Sel.me();
    const homes = Sel.homes(me.groupId);
    const targets = Sel.people(me.groupId).filter(p => p.isTarget);
    let list = Sel.history().filter(x => x.groupId === me.groupId);
    if (filt.home !== 'all') list = list.filter(x => x.homeId === filt.home);
    if (filt.person !== 'all') list = list.filter(x => (x.personIds || [x.personId]).includes(filt.person));
    let lastDate = '';
    const rows = list.map(x => {
      const dl = UI.dateLabel(x.detectedAt);
      const head = dl !== lastDate ? `<p class="hist-date">${dl}</p>` : ''; lastDate = dl;
      return head + `<div class="card" style="margin:0 18px 8px">${historyRow(x)}</div>`;
    }).join('');
    return `${UI.subHeader('낙상 이력')}
      ${FD.Record ? FD.Record.historyEntry(me) : ''}
      <div class="filter-bar" role="group" aria-label="집 필터" style="padding-top:12px;padding-bottom:4px">
        <button class="chip${filt.home === 'all' ? ' is-on' : ''}" data-action="hist.fh" data-v="all">전체 집</button>
        ${homes.map(h => `<button class="chip${filt.home === h.id ? ' is-on' : ''}" data-action="hist.fh" data-v="${h.id}">${esc(Sel.homeName(h, me))}</button>`).join('')}</div>
      <div class="filter-bar" role="group" aria-label="대상자 필터">
        <button class="chip${filt.person === 'all' ? ' is-on' : ''}" data-action="hist.fp" data-v="all">전체 대상자</button>
        ${targets.map(p => `<button class="chip${filt.person === p.id ? ' is-on' : ''}" data-action="hist.fp" data-v="${p.id}">${esc(p.name)}</button>`).join('')}</div>
      <div style="padding-bottom:30px">${rows || `<div class="empty" style="margin-top:30px">${ic('bell-slash')}해당하는 낙상 이력이 없어요</div>`}</div>`;
  }, { live: true, parent: '/' });
  on('hist.fh', el => { filt.home = el.dataset.v; R.go('/history'); });
  on('hist.fp', el => { filt.person = el.dataset.v; R.go('/history'); });

  /* ------------------------------------------------------------
   * S-03 낙상 이력 상세
   * ---------------------------------------------------------- */
  /* 사고 기록의 출혈 관련 약 한 줄: 본인 것, 그리고 미리 공유에 동의한 대상자 것만 (서버 medShare) */
  function medRows(x) {
    return Object.keys(x.medShare || {}).map(id => {
      const p = Sel.person(id); const line = FD.Meds.shareLine(x, id);
      return p && line ? `<div class="kv__row"><span class="kv__k">${esc(p.name)} 약</span><span class="kv__v">${esc(line)}</span></div>` : '';
    }).join('');
  }
  R.register('/history/:id', p => {
    const x = Sel.historyItem(p.id);
    if (!x) return `${UI.subHeader('낙상 이력')}<div class="empty" style="margin-top:60px">이력을 찾을 수 없어요</div>`;
    const h = Sel.home(x.homeId);
    const ids = x.personIds || [x.personId];
    const who = ids.map(i => Sel.person(i)).filter(Boolean).map(q => q.name).join('·');
    let ender = '';
    if (x.checkedBy) {
      const c = Sel.person(x.checkedBy);
      ender = `${esc(c ? c.name : '가족')}님이 ${UI.hm24(x.checkedAt)}에 확인${x.closedAt && x.closedBy === x.checkedBy ? ` → ${UI.hm24(x.closedAt)} 종료` : ''}`;
    } else if (x.result === 'self') {
      const c = Sel.person(x.closedBy); ender = `${esc(c ? c.name : '본인')}님이 ${UI.hm24(x.closedAt)}에 괜찮다고 응답하고 종료`;
    } else if (x.result === 'reported') {
      const c = Sel.person(x.reportedBy); ender = `${esc(c ? c.name : '가족')}님이 ${UI.hm24(x.reportedAt || x.closedAt)}에 모의 119에 신고`;
    } else if (x.result === 'auto_reported') {
      ender = `${UI.hm24(x.reportedAt || x.closedAt)}에 모의 119에 자동 신고`;
    }
    return `${UI.subHeader('낙상 이력')}
      <div class="page page--tight">
        ${UI.incidentPhoto(x, { all: true })}
        <div class="card card--pad" style="margin-top:14px"><div class="kv">
          <div class="kv__row"><span class="kv__k">감지 시각</span><span class="kv__v">${UI.dateTime(x.detectedAt)}</span></div>
          <div class="kv__row"><span class="kv__k">집 · 위치</span><span class="kv__v">${esc(h ? Sel.homeName(h) : '집')} · ${esc(x.location)}</span></div>
          <div class="kv__row"><span class="kv__k">대상자</span><span class="kv__v">${esc(who || '-')}</span></div>
          <div class="kv__row"><span class="kv__k">응답 방식</span><span class="kv__v">${UI.RESPONSE_LABEL[x.response] || '-'}</span></div>
          <div class="kv__row"><span class="kv__k">결과</span><span class="kv__v"><span class="tag ${x.result === 'self' ? 'tag--ok' : x.result === 'family' ? 'tag--info' : 'tag--stop'}">${resultLabel(x)}</span></span></div>
          ${ender ? `<div class="kv__row"><span class="kv__k">처리</span><span class="kv__v">${ender}</span></div>` : ''}
          ${medRows(x)}
        </div></div>
        ${x.injury && FD.Emergency && FD.Emergency.injurySummary ? `<div style="margin-top:14px">${FD.Emergency.injurySummary(x, { light: true })}</div>` : ''}
        ${FD.Followup ? FD.Followup.historySection(x) : ''}
        ${FD.Records ? FD.Records.historySections(x) : ''}
        <section class="section"><div class="section__head"><h2 class="section__title">진행 기록</h2></div>
          <div class="card card--pad"><ul class="timeline" style="margin:0">${(x.log || []).map((l, i, a) => `<li class="${i === a.length - 1 ? 'is-end' : ''}"><time>${UI.clock(l.at)}</time><p>${esc(l.text)}</p></li>`).join('')}</ul></div></section>
      </div>`;
  }, { parent: '/history' });

  FD.Home = { openDevice };
  FD.Sheets = FD.Sheets || {};
  FD.Sheets.device = openDevice;
})();
