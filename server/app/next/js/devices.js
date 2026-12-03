/* ------------------------------------------------------------------
 * devices.js — 감지 기기 연결 (실제 모드). 처음 설정 4단계, 홈·집 상세의 '기기 추가', 설정·홈의
 * '이 휴대폰으로 감지하기'가 모두 이 흐름을 씀 (서버 devices.py: 연결 코드 → 기기가 코드를 보내 연결)
 *
 *   이 휴대폰       Android 앱 안에서만 (UI.nativeDetector). 위치를 고른 뒤 휴대폰의 짧은 테스트 화면(배터리 제한 안내 →
 *                   사람이 잘 보이는지)을 거쳐, 통과하거나 '확인 건너뛰고 연결하기'를 고르면 그때 연결 코드를 받아
 *                   화면 없이 바로 연결 (코드는 보이지 않음, 서버가 그 집에 연결된 가족인지 다시 확인). '나중에 연결할게요'는
 *                   연결하지 않음. 처음 설정 4단계에서는 어느 쪽이든 설정을 마치고 홈으로 (홈의 '이 휴대폰' 카드에서 다시 연결).
 *                   테스트 화면이 없는 예전 앱은 예전처럼 감지 화면에서 바로 연결
 *   안 쓰는 휴대폰  연결 코드를 보여 주고, 그 휴대폰의 첫 화면(로그인 화면) 아래 '감지용 휴대전화 연결하기'에서 입력
 *   개발용 (서버 FD_DEV_DEVICES=1 일 때만, state.features.devDevices):
 *     PC 감지 프로그램  개발·시험 도구. 연결 코드를 PC 프로그램의 '연결 코드 입력'에 입력
 *   시연 (demo.js): 홈캠·CCTV는 늘, '이 휴대폰'·'안 쓰는 휴대폰'은 Android 앱 밖(브라우저·시험 모드)에서
 *     단계별 연결 화면으로 연결한 척만 함 (서버에 연결하지 않음). 실제 모드는 이 브라우저에만 보관, 시험 모드는 예시 데이터에 추가.
 * 실제 연결 코드의 '연결됐어요'는 서버 상태에 그 기기가 나타났을 때만 보여 줌.
 * ------------------------------------------------------------------ */
(function () {
  const FD = (window.FD = window.FD || {});
  const UI = FD.UI;
  const { esc, ic, on, field, setError, val, openSheet, closeSheet } = UI;
  const { Sel, Act } = FD.Store;
  const R = FD.Router;
  const LOCS = ['안방', '거실', '현관', '주방', '작은방'];
  const LIVE = FD.MODE === 'live';
  // 시연으로 연결하는 방식: 홈캠·CCTV는 늘, 휴대폰은 Android 앱 밖에서 (앱 안에서는 실제로 연결)
  const isDemoKind = key => key === 'homecam' || key === 'cctv' || ((key === 'self' || key === 'phone') && !UI.nativeDetector());

  const devFeatures = () => !!(FD.Store.state && FD.Store.state.features && FD.Store.state.features.devDevices);

  /* 고를 수 있는 연결 방식 (지금 이 화면에서 실제로 쓸 수 있는 것만) */
  function kinds() {
    const out = [];
    out.push({ key: 'self', icon: 'mobile-screen', t: '이 휴대폰으로 감지하기', s: '지금 쓰는 이 휴대폰을 연결 코드 없이 짧은 확인 뒤 바로 연결해요' });
    out.push({ key: 'phone', icon: 'mobile-retro', t: '안 쓰는 휴대폰', s: '안 쓰는 휴대폰을 집 안에 세워 두고 감지 전용으로 써요' });
    out.push({ key: 'homecam', icon: 'video', t: '홈캠', s: '집에 설치된 Wi‑Fi 홈캠을 찾아서 연결해요' });
    out.push({ key: 'cctv', icon: 'camera', t: 'CCTV', s: '녹화기(NVR)에 연결된 CCTV 채널을 골라 연결해요' });
    if (devFeatures()) out.push({ key: 'pc', icon: 'desktop', t: 'PC 감지 프로그램 (개발용)', s: '시험 서버에서만 보이는 개발·시험 도구예요' });
    return out;
  }
  const kindOf = key => kinds().find(k => k.key === key);
  const kindName = key => ({ self: '이 휴대폰', phone: '안 쓰는 휴대폰', homecam: '홈캠', cctv: 'CCTV', pc: 'PC 감지 프로그램' })[key] || '기기';

  /* 연결 방식 목록 (처음 설정 4단계는 화면에 바로, 기기 추가는 시트에). flow: 처음 설정 흐름(ob·enable)이면 그 이름 */
  function choicesHtml(homeId, flow) {
    return kinds().map(k => `<button class="choice" data-action="dc.pick" data-kind="${k.key}" data-home="${esc(homeId)}"${flow ? ` data-flow="${esc(flow)}"` : ''}>
      <span class="choice__ic">${ic(k.icon)}</span><span><span class="choice__t">${esc(k.t)}</span><span class="choice__s" style="display:block">${esc(k.s)}</span></span></button>`).join('');
  }
  function openChooser(homeId) {
    if (homeId && !Sel.isHomeAdmin(homeId)) { UI.toast('이 집의 관리자만 기기를 추가할 수 있어요. 관리자에게 부탁해 주세요.'); return; }   // 기기 추가는 그 집의 관리자만
    openSheet({ title: '감지 기기 추가', html: `<div class="stack">${choicesHtml(homeId)}</div>` });
  }
  on('dc.pick', el => start(el.dataset.kind, el.dataset.home, el.dataset.flow));

  function start(key, homeId, flow) {
    if (!kindOf(key)) return;
    if (key === 'self') { Self.start(homeId, flow); return; }
    if (homeId && !Sel.isHomeAdmin(homeId)) { UI.toast('이 집의 관리자만 기기를 추가할 수 있어요. 관리자에게 부탁해 주세요.'); return; }
    locationSheet(key, [homeId]);
  }

  /* 위치 고르기 (+ '이 휴대폰'은 연결된 집이 여럿이면 집도) */
  function locationSheet(key, homeIds, flow) {
    const me = Sel.me();
    const test = key === 'self' && Self.canTest();   // 연결 전 테스트 화면이 있는 앱
    const demo = isDemoKind(key);
    const homes = homeIds.map(id => Sel.home(id)).filter(Boolean);
    if (!homes.length) return;
    let hid = homes[0].id;
    const self = key === 'self';
    const html = () => `
      ${self ? `<p class="row__sub" style="margin-bottom:16px">이 휴대폰의 카메라로 낙상을 감지해요. 로그인한 계정으로 바로 연결돼서 연결 코드를 입력하지 않아도 돼요.</p>` : ''}
      ${homes.length > 1 ? `<div class="label">감지할 집</div>
      <div class="segmented" style="margin-bottom:16px">${homes.map(h => `<button type="button" class="${h.id === hid ? 'is-on' : ''}" data-action="dc.home" data-id="${h.id}">${esc(Sel.homeName(h, me))}</button>`).join('')}</div>` : ''}
      ${field({ id: 'dc-loc', label: self ? '휴대폰을 둘 위치' : '위치 이름', placeholder: '예) 안방, 거실', maxlength: 20, value: (document.getElementById('dc-loc') && document.getElementById('dc-loc').value) || '', onenter: 'dc.submit' })}
      <div class="chips" style="margin:-6px 0 18px">${LOCS.map(l => `<button type="button" class="chip" data-action="dc.loc" data-loc="${l}">${l}</button>`).join('')}</div>
      ${self ? `<div class="notice">${ic('circle-info')}<span>${test
        ? '다음 화면에서 배터리 제한을 풀고, 카메라 앞에 사람이 잘 보이는지 한 번 확인한 뒤 연결해요. 감지하는 동안에는 휴대폰을 세워 두고 충전기를 꽂아 두세요.'
        : '감지하는 동안에는 휴대폰을 낙상을 볼 수 있는 곳에 세워 두고 충전기를 꽂아 두세요. 다음 화면에서 카메라 권한을 허용하면 감지를 시작해요.'}</span></div>` : ''}
      <button class="btn btn--primary btn--lg btn--block" style="margin-top:16px" data-action="dc.submit">${test || (demo && self) || key === 'cctv' ? '다음' : key === 'homecam' ? '홈캠 찾기' : self ? '연결하고 감지 시작' : '연결 코드 받기'}</button>`;
    const api = openSheet({ title: self ? '이 휴대폰으로 감지하기' : `${kindName(key)} 추가`, html: html() });
    on('dc.home', el => { hid = el.dataset.id; api.replace(html()); });
    on('dc.loc', el => { document.getElementById('dc-loc').value = el.dataset.loc; setError('dc-loc', ''); });
    on('dc.submit', async el => {
      const location = val('dc-loc');
      if (!location) { setError('dc-loc', '위치 이름을 입력해 주세요.'); return; }
      if (demo) {   // 시연: 단계별 연결 화면 (서버에 연결하지 않음)
        const r = await FD.Demo.connect(api, { type: key, location });
        if (!r) return;
        if (LIVE) FD.Demo.addDevice(Object.assign({ homeId: hid }, r));
        else if (r.own) Act.phoneCamera(Sel.meId(), true);
        else Act.addDevice(hid, { type: r.type, location: r.location }, Sel.meId());
        closeSheet();
        if (self) Self.finish(flow, 'connected');
        else UI.toast(`${UI.DEVICE_TYPE[r.type] || '기기'} · ${location} 연결됐어요`, 'ok');
        return;
      }
      if (test) { closeSheet(); await Self.testAndConnect(hid, location, flow); return; }
      let p;
      try {
        p = await UI.busy(el, () => Act.startDevicePairing(hid, { type: self ? 'phone' : key, location, own: self }));
      } catch (e) { UI.showError(e, { location: 'dc-loc' }); return; }
      if (self) { closeSheet(); await Self.open({ mode: 'self', code: p.code, signedIn: true }); return; }
      codeSheet(hid, p);
    });
  }

  /* 연결 코드 (10분, 한 번). 기기가 코드를 보내 연결되면 서버 상태에 나타나고, 그때만 '연결됐어요' */
  const PAIR_WHERE = {
    pc: "PC 감지 프로그램에서 '연결 코드 입력' 버튼을 누르고 이 코드를 입력해 주세요.",
    phone: "감지 전용으로 쓸 휴대폰에 이 앱을 설치해 열고, 첫 화면 아래의 '감지용 휴대전화 연결하기'에서 이 코드를 입력해 주세요. 그 휴대폰은 로그인하지 않아도 돼요."
  };
  function codeSheet(homeId, p) {
    const startedAt = p.expiresAt - 10 * 60 * 1000;
    const joined = () => Sel.devices(homeId).find(d => d.createdAt >= startedAt && d.type === p.type && d.location === p.location);
    const html = () => {
      const d = joined();
      if (d) {
        return `<div class="empty" style="padding-top:8px">${ic('circle-check')}<p style="margin-top:10px;font-weight:800;color:var(--ink)">${esc(UI.deviceName(d))} 연결됐어요</p>
          <p class="row__sub" style="margin-top:6px">${d.status === 'ok' ? '상태 신호를 받고 있어요.' : esc(UI.DEVICE_PROBLEM[d.problem] || '')}</p></div>
          <button class="btn btn--primary btn--lg btn--block" data-action="sheet.close">확인</button>`;
      }
      const left = p.expiresAt - FD.Store.now();
      return `<p class="row__sub" style="text-align:center">${esc(UI.DEVICE_TYPE[p.type])} · ${esc(p.location)}</p>
        <p class="label" style="margin:14px 0 8px;text-align:center">연결 코드</p>
        <div class="code-box" aria-label="연결 코드 ${esc(p.code)}">${p.code.split('').map(c => `<span>${esc(c)}</span>`).join('')}</div>
        <p class="expire" style="text-align:center;margin-top:10px">${ic('clock')} ${left > 0 ? `남은 시간 <b data-cd="${p.expiresAt}">--:--</b>` : '코드가 만료됐어요. 새 코드를 받아 주세요.'}</p>
        <div class="notice" style="margin-top:14px">${ic('circle-info')}<span>${esc(PAIR_WHERE[p.type] || '감지 기기에서 이 연결 코드를 입력해 주세요.')} 코드는 10분 동안 한 번만 쓸 수 있고, 연결되면 이 집의 감지 기기 목록에 나타나요.</span></div>
        <button class="btn btn--ghost btn--block" style="margin-top:14px" data-action="sheet.close">닫기</button>`;
    };
    openSheet({ title: '감지 기기 추가', html: html(), onMount: b => UI.tick(b), refresh: a => { a.replace(html()); UI.tick(a.body()); } });
  }

  /* ---- 이 휴대폰 (Android 앱의 Detector 플러그인) ---- */
  const N = (method, opts) => window.Capacitor.nativePromise('Detector', method, opts || {});
  const nativeMethods = () => {
    const h = ((window.Capacitor && window.Capacitor.PluginHeaders) || []).find(p => p.name === 'Detector');
    return h && h.methods ? h.methods.map(m => m.name) : [];
  };
  const Self = {
    last: null,   // 마지막으로 휴대폰이 알려 준 연결 상태 (홈 카드 표시용)
    async status() {
      if (!UI.nativeDetector()) return null;
      let s = null;
      try { s = await window.Capacitor.nativePromise('Detector', 'status', {}); } catch (e) { s = null; }
      const changed = JSON.stringify(s) !== JSON.stringify(Self.last);
      Self.last = s;
      return { s, changed };
    },
    async open(opts) {
      try { await window.Capacitor.nativePromise('Detector', 'open', opts || {}); return true; } catch (e) { UI.toast('감지 화면을 열지 못했어요'); return false; }
    },
    /* 로그아웃 전에: 이 휴대폰이 '이 휴대폰으로 감지하기'로 연결돼 있으면 감지를 멈춤 (카메라·감지 서비스 종료,
       서버에도 '꺼짐', 이 휴대폰에서 다시 켤 때까지 유지). 연결 코드로 연결한 감지 전용 휴대폰은 그대로.
       결과 {self, stopped, serverUpdated} (Android 앱이 아니면 self: false) */
    async stopForLogout() {
      if (!UI.nativeDetector()) return { self: false };
      try { return await window.Capacitor.nativePromise('Detector', 'stopForLogout', {}); } catch (e) { return { self: true, stopped: false }; }
    },
    /* 탈퇴한 뒤: '이 휴대폰'이면 서버의 이 기기 기록을 지우고(기기 토큰) 이 휴대폰의 연결도 해제 → 다른 계정이 다시 연결 가능.
       연결 코드로 연결한 감지 전용 휴대폰은 그대로. 결과 {self, removed} */
    async unpairAfterWithdraw() {
      if (!UI.nativeDetector()) return { self: false };
      try { return await window.Capacitor.nativePromise('Detector', 'unpairAfterWithdraw', {}); } catch (e) { return { self: true, removed: false }; }
    },
    /* 감지 전용 기기 화면 (로그인 전 첫 화면에서): 연결 코드 입력 */
    openDedicated() { return Self.open({ mode: 'dedicated' }); },
    /* 연결 전 테스트 화면이 있는 앱인지 (서버의 웹 화면은 예전 앱에서도 열리므로 확인) */
    canTest() {
      const m = nativeMethods();
      return UI.nativeDetector() && m.includes('setup') && m.includes('pairSelf');
    },
    /* 테스트 화면 → 결과에 따라 연결·나중에·그대로 머묾 */
    async testAndConnect(homeId, location, flow) {
      let r;
      try { r = await N('setup', { for: flow === 'ob' ? 'signup' : 'home' }); } catch (e) { UI.toast('확인 화면을 열지 못했어요. 다시 시도해 주세요.'); return; }
      if (r && r.result === 'later') { Self.finish(flow, 'later'); return; }
      if (!r || r.result !== 'ready') return;   // 첫 단계에서 뒤로: 고르던 화면에 그대로 머묾
      await Self.connectNow(homeId, location, flow);
    },
    /* 테스트가 끝난 뒤에 연결 코드를 받아 바로 연결 (코드가 10분 안에 쓰이도록) */
    async connectNow(homeId, location, flow) {
      const api = openSheet({ title: '이 휴대폰 연결', html: `<div class="empty"><span class="spinner spinner--dark" style="width:30px;height:30px"></span>
        <p style="margin-top:14px;font-weight:700;color:var(--ink)">이 휴대폰을 연결하는 중…</p></div>` });
      let err = null;
      try {
        const p = await Act.startDevicePairing(homeId, { type: 'phone', location, own: true });
        const res = await N('pairSelf', { code: p.code });
        if (!res || !res.ok) err = (res && res.error) || '연결하지 못했어요.';
      } catch (e) {
        err = FD.ApiError && e instanceof FD.ApiError ? e.message : '연결하지 못했어요. 인터넷 연결을 확인해 주세요.';
      }
      if (!err) { closeSheet(); await Self.status(); Self.finish(flow, 'connected'); return; }
      api.replace(`<div class="notice" style="color:var(--stop)">${ic('circle-exclamation')}<span>${esc(err)}</span></div>
        <button class="btn btn--primary btn--lg btn--block" style="margin-top:16px" data-action="self.retry">다시 시도</button>
        <button class="btn btn--ghost btn--block" style="margin-top:10px" data-action="self.later">나중에 연결할게요</button>`);
      on('self.retry', () => Self.connectNow(homeId, location, flow));
      on('self.later', () => { closeSheet(); Self.finish(flow, 'later'); });
    },
    /* 끝난 뒤: 처음 설정이면 설정을 마치고 홈으로, 홈·설정에서 열었으면 알림만 */
    finish(flow, outcome) {
      if ((flow === 'ob' || flow === 'enable') && FD.Onboarding && FD.Onboarding.finishWithPhone) {
        FD.Onboarding.finishWithPhone(flow, outcome);
        return;
      }
      if (outcome === 'connected') UI.toast('이 휴대폰으로 감지를 시작했어요', 'ok');
      else UI.toast("홈 화면의 '이 휴대폰으로 감지하기'에서 언제든 연결할 수 있어요");
      if (R && R.path() === '/') R.refresh();
    },
    /* 이미 연결돼 있으면 감지 상태 화면만, 아니면 위치(와 집)를 고른 뒤 연결 */
    async start(homeId, flow) {
      const r = await Self.status();
      if (r && r.s && r.s.paired) { await Self.open({ signedIn: !!Sel.me() }); return; }   // 로그인한 앱에서 엶 (로그아웃으로 멈춘 감지를 다시 켤 수 있음)
      const me = Sel.me();
      const linked = homeId ? [homeId] : me.homeIds.slice();
      if (!linked.length) {
        UI.toast(me.isTarget ? '먼저 감지할 집에 연결해 주세요. 가족 탭에서 집을 열면 연결할 수 있어요.'
          : "이 휴대폰으로 감지하려면 먼저 홈 화면에서 '낙상 감지 켜기'를 눌러 집을 등록해 주세요.");
        return;
      }
      locationSheet('self', linked, flow);   // 자기 휴대폰은 그 집에 연결된 구성원도 연결 (공기계 추가는 관리자만)
    }
  };

  FD.DeviceConnect = { kinds, choicesHtml, openChooser, start, self: Self };
})();
