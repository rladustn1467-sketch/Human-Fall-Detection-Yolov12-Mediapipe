/* ------------------------------------------------------------------
 * location.js — 가족 안심 위치 공유 (선택 기능, 서버 FD_LOCATION_SHARING=1 일 때만 보임)
 *
 * - 기본은 꺼짐. 각자 자기 공유만 켜고 끔 (다른 사람 것을 바꾸는 방법은 없음)
 * - 내 위치를 공유하는 가족끼리만 서로의 위치를 지도에서 봄 (같은 그룹인지는 서버가 확인)
 * - Android 앱: 휴대폰의 위치 서비스(LocationShare 플러그인, mobile/.../location/)가 보냄. 화면이 꺼져 있거나 다른 앱을
 *   써도 계속 보내고, 상단 알림으로 공유 중임을 보여 줌. 이 화면은 그때 위치를 보내지 않음 (두 번 보내지 않도록).
 *   앱을 다시 열면 켜 두었던 공유만 이어 감 (본인이 끄거나 로그아웃·탈퇴·그룹 나가기·내보내짐이면 다시 켜지 않음)
 * - 브라우저: 화면이 열려 있을 때만 이 화면이 위치를 보냄. 닫거나 다른 탭으로 가면 멈추고, 가족 지도에는 '업데이트 멈춤'
 * - 서버에는 사람마다 최신 위치 하나만 (이동 경로·과거 위치 없음). 끄거나 로그아웃·탈퇴·그룹 나가기 때 지워짐
 * - 낙상 감지 기기로 연결된 휴대폰에서는 켤 수 없음 (그 폰의 위치는 사람이 아니라 집의 위치)
 * - 공유하지 않아도 다른 기능은 모두 그대로
 * 화면: 설정 → '가족에게 내 위치 공유' (#/settings/location), 가족 탭 맨 위 '가족 위치' 요약 카드 → 가족 위치 지도
 *   (#/family/map), 구성원 화면 → '위치 보기' (#/family/map?focus=사람 id, 그 사람에게 맞춘 지도).
 *   하단 탭과 홈 화면에는 넣지 않음 (낙상 감지가 중심인 앱의 보조 기능, 2026-11-12 UI 결정)
 * ------------------------------------------------------------------ */
(function () {
  const FD = (window.FD = window.FD || {});
  const UI = FD.UI;
  const { esc, ic, on, toast } = UI;
  const { Sel } = FD.Store;
  const R = FD.Router;

  const SEND_EVERY_MS = 15000;       // 같은 자리에서는 15초마다 한 번
  const SEND_IF_MOVED_M = 30;        // 30m 넘게 움직이면 바로
  const MAP_REFRESH_MS = 15000;
  const FRESH_EVERY_MS = 30000;      // 보내는 동안 30초마다 새 위치를 직접 요청 (가만히 있으면 지켜보기만으로는 새 위치가 안 옴.
                                     // 위치·GPS 가 꺼지면 웹 화면은 오류 없이 예전 위치만 주므로 이 요청의 실패로 알아챔)
  const OLD_FIX_MS = 60000;          // 이보다 오래된(저장돼 있던) 위치는 보내지 않음
  // 25분 넘게 새 위치가 없으면 '업데이트 멈춤' (앱은 머무는 동안 10분마다 보냄 + 휴대폰 절전으로 늦어질 수 있는 시간)
  const STALE_MS = 25 * 60 * 1000;
  const LEAFLET = {
    css: 'https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css',
    cssSri: 'sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=',
    js: 'https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js',
    jsSri: 'sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo='
  };

  const enabled = () => !!(FD.MODE === 'live' && FD.Store.state && FD.Store.state.features
    && FD.Store.state.features.locationSharing && FD.API.locationStatus);
  /* Android 앱의 위치 서비스 (화면이 꺼져도 보냄). 있으면 이 화면은 위치를 보내지 않고 켜기·끄기만 맡김 */
  const nativeShare = () => {
    const cap = window.Capacitor;
    return !!(FD.MODE === 'live' && cap && cap.isNativePlatform && cap.isNativePlatform() && cap.nativePromise
      && (cap.PluginHeaders || []).some(p => p.name === 'LocationShare'));
  };
  const N = (method, opts) => window.Capacitor.nativePromise('LocationShare', method, opts || {});

  /* ---------------- 이 기기의 위치 보내기 ---------------- */
  const st = { status: null, watchId: null, problem: null, lastSent: 0, lastPos: null, sending: false, fixTs: 0,
    native: null };   // native: 휴대폰 위치 서비스의 상태 (Android 앱)
  let starting = false;   // 켜는 중에는 맞춰 보기(reconcile)를 하지 않음 (서버는 켜졌는데 휴대폰은 아직인 순간)

  /* 상태 받기. 여러 요청이 겹치면 가장 나중에 시작한 것만 씀 (끈 직후 먼저 출발한 '켜짐' 응답이 덮어쓰지 않도록) */
  let seq = 0;
  const setStatus = s => { seq++; st.status = s; };
  async function refreshStatus() {
    if (!enabled() || !Sel.me()) { setStatus(null); stopWatch(); return null; }
    const mine = ++seq;
    let s;
    try { s = await FD.API.locationStatus(); } catch (e) { return st.status; }
    if (mine !== seq) return st.status;
    st.status = s;
    if (nativeShare()) await reconcileNative(s);
    // 위치 권한이 거부된 기기: 공유가 아직 켜져 있으면(끄는 요청이 실패했던 경우) 다시 끔
    else if (st.problem === 'denied' && s.sharing && s.thisDevice) await stopForDenied();
    ensureWatch();
    updateScreen();
    return st.status;
  }

  /* 앱을 열거나 돌아왔을 때 휴대폰 서비스와 서버 상태를 맞춤 (판단은 휴대폰의 ResumeRule):
     켜 두었던 공유만 이어 가고, 끝난 공유(본인이 끔·로그아웃·탈퇴·나가기·내보내짐·권한 없음·감지 기기)는 다시 켜지 않음 */
  async function reconcileNative(s) {
    if (starting) return;
    try {
      st.native = await N('reconcile', { serverSharing: !!s.sharing, thisDevice: !!s.thisDevice });
    } catch (e) { return; }
    const a = st.native.action;
    if (a === 'END_AND_DELETE' || a === 'END_LOCAL') {
      if (st.native.location === 'denied' || st.native.notifications === false) st.problem = 'denied';
      if (s.thisDevice) { st.status = Object.assign({}, s, { sharing: false, thisDevice: false }); seq++; }
    }
  }

  async function stopForDenied() {
    stopWatch();
    try { setStatus(await FD.API.locationStop()); } catch (e) { /* 다음 확인 때 다시 */ }
  }

  const sharingHere = () => !!(st.status && st.status.sharing && st.status.thisDevice);
  const visible = () => document.visibilityState === 'visible' && !paused;
  let paused = false;   // Android 앱이 백그라운드로 감 (Capacitor App 플러그인)

  function ensureWatch() {
    if (nativeShare()) { stopWatch(); showPill(); return; }   // Android 앱: 휴대폰 서비스가 보냄
    if (sharingHere() && visible() && navigator.geolocation) startWatch();
    else stopWatch();
    showPill();
  }

  function startWatch() {
    if (st.watchId != null) return;
    // 시간 제한 없음: 가만히 있으면 새 위치가 늦게 와도 오류가 아님 (30초마다 직접 요청해서 확인)
    st.watchId = navigator.geolocation.watchPosition(onPosition, onPositionError, { enableHighAccuracy: true, maximumAge: 10000 });
  }

  function stopWatch() {
    if (st.watchId != null && navigator.geolocation) navigator.geolocation.clearWatch(st.watchId);
    st.watchId = null;
    showPill();
  }

  function meters(a, b) {
    const r = 6371000, rad = x => x * Math.PI / 180;
    const dLat = rad(b.lat - a.lat), dLng = rad(b.lng - a.lng);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
    return 2 * r * Math.asin(Math.sqrt(h));
  }

  async function onPosition(p) {
    const ts = p.timestamp || Date.now();
    if (Date.now() - ts > OLD_FIX_MS || ts <= st.fixTs) return;   // 저장돼 있던 예전 위치·같은 위치 반복: 새 위치가 아님
    st.fixTs = ts;
    st.lastP = p;
    if (st.problem) { st.problem = null; updateScreen(); }
    const pos = { lat: p.coords.latitude, lng: p.coords.longitude, accuracy: Math.round(p.coords.accuracy || 0),
      ageMs: Math.max(0, Math.min(600000, Date.now() - (p.timestamp || Date.now()))) };
    const moved = st.lastPos ? meters(st.lastPos, pos) : Infinity;
    if (st.sending || (Date.now() - st.lastSent < SEND_EVERY_MS && moved < SEND_IF_MOVED_M)) return;
    st.sending = true;
    try {
      const r = await FD.API.locationSend(pos);
      if (r && r.saved === false) {
        // 서버가 저장하지 않고 넘김 (바로 전 위치와 5초 안): 보낸 것으로 치지 않고 6초 뒤 이 위치를 다시 보냄
        clearTimeout(st.resend);
        st.resend = setTimeout(() => { if (st.watchId != null && st.lastP) { st.fixTs = 0; onPosition(st.lastP); } }, 6000);   // 그사이 온 더 새 위치
        return;
      }
      st.lastSent = Date.now();
      st.lastPos = pos;
      if (st.status) st.status.lastSentAt = Date.now();
    } catch (e) {
      // 401: 로그인이 풀림 / 409: 공유가 꺼졌거나 다른 기기로 옮겨 감 / 403·404: 이 연결에서는 쓸 수 없음
      if ([401, 403, 404, 409].includes(e.status)) { stopWatch(); refreshStatus(); }
    } finally { st.sending = false; }
    updateScreen();
  }

  async function onPositionError(err) {
    if (err.code === 1) {
      // 위치 권한 거부: 보낼 수 없으므로 공유를 끔 (서버의 위치도 지움). 본인이 다시 켤 수 있음
      st.problem = 'denied';
      await stopForDenied();
      toast('위치 권한이 꺼져 있어 위치 공유를 멈췄어요. 휴대폰 설정에서 이 앱의 위치 권한을 허용한 뒤 다시 켜 주세요.');
    } else {
      st.problem = 'unavailable';   // GPS(위치) 꺼짐·실내 등으로 위치를 못 찾음: 계속 기다림
    }
    updateScreen();
  }

  document.addEventListener('visibilitychange', () => {
    if (visible()) { refreshStatus(); refreshMapNow(); } else if (!nativeShare()) stopWatch();
  });
  /* 앱을 켤 때 한 번 확인 (공용 상태가 바뀔 때까지 기다리지 않음), 그 뒤 1분마다 (다른 기기로 옮겨 갔는지 등) */
  (function boot() {
    const t = setInterval(() => { if (FD.Store.state) { clearInterval(t); refreshStatus(); } }, 500);
    setInterval(() => { if (visible() && Sel.me()) refreshStatus(); }, 60000);
  })();
  let asking = false;
  setInterval(() => {
    if (st.watchId == null || asking || !navigator.geolocation) return;
    asking = true;
    navigator.geolocation.getCurrentPosition(p => { asking = false; onPosition(p); },
      e => { asking = false; if (st.watchId != null) onPositionError(e); },
      { enableHighAccuracy: true, maximumAge: 0, timeout: 20000 });
  }, FRESH_EVERY_MS);
  (function listenAppState() {
    const App = window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins.App;
    if (!App || !App.addListener) return;
    App.addListener('appStateChange', s => {
      paused = !s.isActive;
      if (paused) { if (!nativeShare()) stopWatch(); } else { refreshStatus(); refreshMapNow(); }
    });
  })();
  FD.Store.subscribe(kind => {
    if (kind === 'tick') return;
    const me = Sel.me();
    // 로그아웃·탈퇴·그룹에서 나감: 이 기기에서 보내던 것도 멈춤 (서버는 이미 지웠음)
    if (!me || !me.groupId) {
      // 로그아웃·탈퇴·그룹 나가기·내보내짐: 휴대폰 서비스도 끝냄 (서버는 이미 지움, 다시 켜지 않음)
      if (nativeShare() && (!st.native || st.native.wanted || st.native.running)) {
        N('stop', { server: false }).then(r => { st.native = r; showPill(); }).catch(() => {});
      }
      if (st.status || st.watchId != null) { setStatus(null); stopWatch(); }
    }
    else if (!st.status && enabled()) refreshStatus();
  });

  /* 공유 중이면 화면 아래에 항상 작은 표시 (본인이 공유 중임을 알도록) */
  function showPill() {
    let el = document.getElementById('loc-pill');
    const show = sharingHere();
    if (!show) { if (el) el.remove(); return; }
    if (!el) {
      el = document.createElement('button');
      el.id = 'loc-pill';
      el.className = 'loc-pill';
      el.dataset.action = 'loc.settings';
      document.body.appendChild(el);
    }
    const sending = nativeShare() ? !!(st.native && st.native.running) : st.watchId != null;
    el.innerHTML = `${ic('location-dot')} ${sending ? '가족에게 위치 공유 중' : '위치 공유 일시 멈춤'}`;
  }
  on('loc.settings', () => R.go('/settings/location'));
  on('loc.map', () => R.go('/family/map'));

  /* 이 휴대폰이 낙상 감지 기기로 연결돼 있는지 (Android 앱) */
  async function isDetectorPhone() {
    if (!UI.nativeDetector() || !FD.DeviceConnect) return false;
    const s = ((await FD.DeviceConnect.self.status()) || {}).s;
    return !!(s && s.paired);
  }

  const ago = ms => {
    if (!ms) return '';
    const m = Math.floor((Date.now() - ms) / 60000);
    if (m < 1) return '방금 전';
    if (m < 60) return `${m}분 전`;
    const d = new Date(ms);
    return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  };

  /* ---------------- 설정: 가족에게 내 위치 공유 ---------------- */
  const CONSENT = [
    ['location-dot', '켜면 이 휴대폰의 현재 위치를 우리 가족 그룹에서 위치를 공유하는 가족에게 보여 줘요.'],
    ['mobile-screen', () => nativeShare()
      ? '공유를 켠 동안에는 화면이 꺼져 있거나 다른 앱을 써도 위치를 보내요. 움직이는 동안은 3분마다, 한곳에 머무는 동안은 배터리를 아끼려고 10분마다 보내요. 그래서 머물다가 막 출발했을 때는 가족 지도에 최대 10분쯤 전 위치가 보일 수 있어요. 휴대폰 상단 알림에 공유 중임이 늘 보이고, 그 알림에서 바로 끌 수 있어요.'
      : '이 화면을 열어 둔 동안만 위치를 보내요. 닫으면 멈추고, 가족에게는 마지막 위치와 시각만 보여요.'],
    ['database', '서버에는 가장 최근 위치 하나만 남고, 이동 경로나 지난 위치는 저장하지 않아요.'],
    ['trash-can', '공유를 끄거나 로그아웃·회원 탈퇴·그룹 나가기를 하면 저장된 위치를 바로 지워요.'],
    ['user-lock', '다른 가족이 내 공유를 켜거나 끌 수 없어요. 언제든 직접 끌 수 있어요.'],
    ['shield-heart', '위치를 공유하지 않아도 낙상 감지와 알림은 그대로 쓸 수 있어요.']
  ];

  R.register('/settings/location', () => {
    if (!enabled()) return `${UI.subHeader('가족에게 내 위치 공유')}<div class="empty" style="margin-top:60px">이 서버에서는 위치 공유를 쓸 수 없어요</div>`;
    return {
      html: `${UI.subHeader('가족에게 내 위치 공유')}<div class="page" id="loc-settings"><div class="empty">${ic('circle-notch')} 불러오는 중</div></div>`,
      mount: () => refreshStatus().then(updateScreen)
    };
  }, { parent: '/settings' });

  function settingsHtml() {
    const s = st.status;
    if (!s) return `<div class="notice notice--warn">${ic('circle-exclamation')}<span>상태를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.</span></div>`;
    if (!s.inGroup) return `<div class="notice">${ic('circle-info')}<span>가족 그룹에 들어간 뒤 켤 수 있어요.</span></div>`;
    if (s.sharing && s.thisDevice) {
      const nv = nativeShare() ? (st.native || {}) : null;
      const P = nv ? NATIVE_PROBLEM[nv.problem] : (st.problem === 'unavailable' ? NATIVE_PROBLEM.gps_off : null);
      const problem = P ? `<div class="notice notice--warn" style="margin-top:12px">${ic(P[0])}<span>${P[1]}</span></div>` : '';
      const sent = (nv && nv.lastSentAt) || s.lastSentAt;
      const how = nv ? (!nv.running ? '이 휴대폰에서 보내고 있지 않아요'
        : nv.mode === 'STILL' ? '머무는 중이라 10분마다 보내요 (막 출발했다면 최대 10분쯤 늦게 반영돼요)'
        : '움직이는 중이라 3분마다 보내요') : '이 화면을 열어 둔 동안만 보내요';
      return `<div class="card loc-state loc-state--on">${ic('location-dot')}<div><strong>가족에게 위치를 공유하고 있어요</strong>
          <p>${sent ? `마지막으로 보낸 위치: ${ago(sent)}` : '첫 위치를 찾는 중이에요'} · ${how}${nv && nv.location === 'approximate' ? ' · 대략적 위치' : ''}</p></div></div>
        ${problem}
        <button class="btn btn--primary btn--lg btn--block" style="margin-top:16px" data-action="loc.map">${ic('map-location-dot')} 가족 위치 지도 보기</button>
        <button class="btn btn--lg btn--block" style="margin-top:10px" data-action="loc.stop">위치 공유 끄기</button>`;
    }
    const elsewhere = s.sharing ? `<div class="notice" style="margin-bottom:12px">${ic('circle-info')}<span>다른 기기에서 위치를 공유하고 있어요. 여기서 켜면 이 기기로 옮겨져요.</span></div>` : '';
    const denied = st.problem === 'denied' ? `<div class="notice notice--warn" style="margin-bottom:12px">${ic('location-crosshairs')}<span>위치${nativeShare() ? '·알림' : ''} 권한이 없어 공유를 멈췄어요. 휴대폰 설정 → 애플리케이션 → 이 앱 → 권한에서 허용해 주세요.</span></div>
      ${nativeShare() ? `<button class="btn btn--block" style="margin-bottom:12px" data-action="loc.appSettings">휴대폰 설정 열기</button>` : ''}` : '';
    const pendingNote = st.native && st.native.pendingDelete ? `<p class="row__sub" style="margin-bottom:12px">${ic('cloud-arrow-up')} 끄기는 됐어요. 인터넷이 연결되면 서버의 위치도 지워요.</p>` : '';
    return `${elsewhere}${denied}${pendingNote}
      <div class="card loc-consent"><h2>위치 공유 안내</h2>
        <ul>${CONSENT.map(([i, t]) => `<li>${ic(i)}<span>${typeof t === 'function' ? t() : t}</span></li>`).join('')}</ul>
        <label class="loc-agree"><input type="checkbox" id="loc-agree"> 위 내용을 확인했고, 내 위치를 가족에게 공유하는 데 동의해요</label>
      </div>
      <button class="btn btn--primary btn--lg btn--block" style="margin-top:16px" data-action="loc.start">위치 공유 켜기</button>
      ${s.sharing ? `<button class="btn btn--lg btn--block" style="margin-top:10px" data-action="loc.stop">위치 공유 끄기</button>` : ''}
      <p class="row__sub" style="margin-top:12px">켜면 휴대폰이 위치 권한을 물어봐요. '앱 사용 중에만 허용'을 눌러 주세요.${nativeShare() ? ' 알림 권한도 허용해 주세요 (공유 중임을 알림으로 보여 드려요).' : ''}</p>`;
  }
  const NATIVE_PROBLEM = {
    gps_off: ['satellite-dish', '휴대폰의 위치(GPS)가 꺼져 있어요. 켜면 다시 보내요. 가족에게는 마지막 위치가 보여요.'],
    searching: ['satellite-dish', '지금 위치를 찾는 중이에요. 실내에서는 조금 걸릴 수 있어요.'],
    network: ['wifi', '인터넷 연결을 기다리는 중이에요. 연결되면 최신 위치를 보내요.']
  };
  on('loc.appSettings', () => { if (nativeShare()) N('openSettings').catch(() => {}); });

  function updateScreen() {
    const box = document.getElementById('loc-settings');
    if (box) box.innerHTML = settingsHtml();
    showPill();
  }

  function firstPosition() {
    return new Promise(resolve => {
      navigator.geolocation.getCurrentPosition(p => resolve({ p }), e => resolve({ e }),
        { enableHighAccuracy: true, maximumAge: 10000, timeout: 30000 });
    });
  }

  on('loc.start', async el => {
    const agree = document.getElementById('loc-agree');
    if (!agree || !agree.checked) { toast('안내를 확인하고 동의에 체크해 주세요.'); return; }
    if (!window.isSecureContext || !navigator.geolocation) { toast('이 연결에서는 위치를 쓸 수 없어요. 보안 연결(HTTPS)로 접속해 주세요.'); return; }
    if (await isDetectorPhone()) { toast('이 휴대폰은 낙상 감지 기기로 연결되어 있어 위치 공유를 켤 수 없어요.'); return; }
    if (nativeShare()) { await startNative(el); updateScreen(); return; }
    await UI.busy(el, async () => {
      // 먼저 위치 권한을 받고(휴대폰이 물어봄) 위치를 찾은 뒤에 켬
      const r = await firstPosition();
      if (r.e) {
        st.problem = r.e.code === 1 ? 'denied' : 'unavailable';
        toast(r.e.code === 1 ? '위치 권한을 허용하지 않아 켜지 않았어요.'
          : '지금 위치를 찾지 못했어요. 휴대폰의 위치(GPS)가 켜져 있는지 확인한 뒤 다시 시도해 주세요.');
        updateScreen();
        return;
      }
      try {
        setStatus(await FD.API.locationStart());
      } catch (e) { UI.showError(e); return; }
      st.problem = null;
      st.lastSent = 0;
      st.lastPos = null;
      st.fixTs = 0;
      await onPosition(r.p);
      ensureWatch();
      toast('가족에게 위치 공유를 시작했어요.', 'ok');
    });
    updateScreen();
  });

  /* Android 앱: 권한(위치·알림) → 서버에서 켬 → 휴대폰 서비스 시작. 서비스가 못 켜지면 서버도 다시 끔 */
  async function startNative(el) {
    await UI.busy(el, async () => {
      let p;
      try { p = await N('prepare'); } catch (e) { toast('권한을 확인하지 못했어요. 다시 시도해 주세요.'); return; }
      st.native = p;
      if (p.detector) { toast('이 휴대폰은 낙상 감지 기기로 연결되어 있어 위치 공유를 켤 수 없어요.'); return; }
      if (p.location === 'denied') { st.problem = 'denied'; toast('위치 권한을 허용하지 않아 켜지 않았어요.'); return; }
      if (!p.notifications) { st.problem = 'denied'; toast('알림 권한이 있어야 켤 수 있어요. 공유 중임을 알림으로 늘 보여 드려요.'); return; }
      starting = true;
      try {
        setStatus(await FD.API.locationStart());
        try {
          st.native = await N('start');
        } catch (e) {
          try { setStatus(await FD.API.locationStop()); } catch (e2) { /* 다음 확인 때 정리 */ }
          toast(e && e.message ? e.message : '위치 공유를 시작하지 못했어요.');
          return;
        }
      } catch (e) { UI.showError(e); return; } finally { starting = false; }
      st.problem = null;
      toast('가족에게 위치 공유를 시작했어요. 화면이 꺼져 있어도 움직일 때 3분, 머물 때 10분마다 보내요.', 'ok');
    });
  }

  on('loc.stop', async el => {
    const ok = await UI.confirm({ title: '위치 공유를 끌까요?', body: '가족 지도에서 내 위치가 바로 사라지고, 저장된 위치도 지워요. 공유를 끄면 가족의 위치도 볼 수 없어요.', ok: '끄기', cancel: '취소' });
    if (!ok) return;
    if (nativeShare()) {
      // 휴대폰 서비스는 바로 멈추고(다시 켜지 않음), 서버 위치는 여기서 지움. 인터넷이 없으면 휴대폰이 연결될 때 다시 지움
      await UI.busy(el, async () => {
        try { st.native = await N('stop', { server: true }); } catch (e) { /* 아래 서버 끄기로 */ }
        try { setStatus(await FD.API.locationStop()); toast('위치 공유를 껐어요.'); }
        catch (e) {
          setStatus(Object.assign({}, st.status || {}, { sharing: false, thisDevice: false }));
          toast('위치 공유를 껐어요. 인터넷이 연결되면 서버의 위치도 지워요.');
        }
      });
      updateScreen();
      return;
    }
    try {
      await UI.busy(el, async () => { setStatus(await FD.API.locationStop()); });
    } catch (e) { UI.showError(e); return; }
    stopWatch();
    toast('위치 공유를 껐어요.');
    updateScreen();
  });

  /* ---------------- 가족 위치 지도 ---------------- */
  let leafletLoading = null;
  function loadLeaflet() {
    if (window.L) return Promise.resolve(window.L);
    if (leafletLoading) return leafletLoading;
    leafletLoading = new Promise((resolve, reject) => {
      const css = document.createElement('link');
      css.rel = 'stylesheet'; css.href = LEAFLET.css; css.integrity = LEAFLET.cssSri; css.crossOrigin = 'anonymous';
      document.head.appendChild(css);
      const s = document.createElement('script');
      s.src = LEAFLET.js; s.integrity = LEAFLET.jsSri; s.crossOrigin = 'anonymous';
      s.onload = () => (window.L ? resolve(window.L) : reject(new Error('leaflet')));
      s.onerror = () => { leafletLoading = null; reject(new Error('leaflet')); };
      document.head.appendChild(s);
    });
    return leafletLoading;
  }

  const map = { leaflet: null, markers: {}, timer: null, fitted: false };

  R.register('/family/map', () => {
    if (!enabled()) return `${UI.subHeader('가족 위치 지도')}<div class="empty" style="margin-top:60px">이 서버에서는 위치 공유를 쓸 수 없어요</div>`;
    return {
      html: `${UI.subHeader('가족 위치 지도', { right: `<button class="icon-btn" data-action="loc.settings" aria-label="내 위치 공유 설정">${ic('sliders')}</button>` })}<div class="page page--tight" id="loc-map-page"><div class="empty">${ic('circle-notch')} 불러오는 중</div></div>`,
      mount: () => { closeMap(); loadFamily(); }
    };
  }, { parent: '/family' });

  function closeMap() {
    if (map.timer) clearTimeout(map.timer);
    map.timer = null;
    if (map.leaflet) map.leaflet.remove();
    map.leaflet = null; map.markers = {}; map.fitted = false;
  }

  const onMapPage = () => R.path() === '/family/map';   // ?focus=... 는 R.path() 에서 빠짐
  /* 화면이 다시 켜지거나 앱으로 돌아오면 15초를 기다리지 않고 바로 최신 위치 */
  function refreshMapNow() {
    if (!onMapPage() || !document.getElementById('loc-map-page')) return;
    if (map.timer) clearTimeout(map.timer);
    map.timer = null;
    loadFamily();
  }

  async function loadFamily() {
    if (!onMapPage()) { closeMap(); return; }
    let data = null;
    try { data = await FD.API.familyLocations(); } catch (e) { data = { error: e }; }
    if (!onMapPage()) { closeMap(); return; }
    if (!data.error) setSummary(data);
    renderFamily(data);
    map.timer = setTimeout(() => { if (document.visibilityState === 'visible') loadFamily(); else map.timer = setTimeout(loadFamily, 2000); }, MAP_REFRESH_MS);
  }

  function personState(p) {
    if (p.lat == null) return { cls: 'wait', text: '위치를 기다리는 중' };
    const age = Date.now() - p.updatedAt;
    if (age > STALE_MS) return { cls: 'stale', text: `${ago(p.updatedAt)} · 업데이트 멈춤 (25분 넘게 새 위치가 없음: 앱이 닫혀 있거나 위치를 찾지 못함)` };
    return { cls: 'fresh', text: ago(p.updatedAt) };
  }

  function renderFamily(data) {
    const page = document.getElementById('loc-map-page');
    if (!page) return;
    if (data.error) {
      page.innerHTML = `<div class="notice notice--warn" style="margin-top:16px">${ic('circle-exclamation')}<span>${esc(data.error.message || '위치를 불러오지 못했어요.')}</span></div>`;
      return;
    }
    if (!data.sharing) {
      closeMap();
      page.innerHTML = `<div class="card loc-state" style="margin-top:16px">${ic('people-roof')}<div><strong>위치를 공유하는 가족끼리만 서로 볼 수 있어요</strong>
        <p>내 위치 공유를 켜면, 같은 가족 그룹에서 위치를 공유하는 가족이 지도에 보여요.</p></div></div>
        <button class="btn btn--primary btn--lg btn--block" style="margin-top:16px" data-action="loc.settings">내 위치 공유 설정</button>`;
      return;
    }
    if (!page.querySelector('#loc-map')) {
      page.innerHTML = `<div id="loc-map" class="loc-map" role="img" aria-label="가족 위치 지도"></div>
        <div class="card" style="margin-top:12px" id="loc-list"></div>
        <p class="row__sub" style="margin-top:10px">${ic('circle-info')} 휴대폰 앱은 움직이는 동안 3분, 한곳에 머무는 동안 10분마다 위치를 보내요. 그래서 막 출발한 가족은 최대 10분쯤 전 위치로 보일 수 있어요. 시각을 함께 확인해 주세요.</p>
        <p class="row__sub" style="margin-top:6px">위치를 공유하는 가족만 보여요. 다른 사람의 공유를 켜거나 끌 수 없어요. 지도 © OpenStreetMap 기여자</p>`;
    }
    const people = data.people;
    const avatar = p => UI.avatar(Sel.person(p.id) || { id: p.id, name: p.name });
    document.getElementById('loc-list').innerHTML = people.map(p => {
      const s = personState(p);
      const inner = `${avatar(p)}<span class="row__main"><span class="row__title">${esc(p.name)}${p.me ? ' <span class="tag tag--primary">나</span>' : ''}</span>
        <span class="row__sub">${esc(s.text)}${p.accuracy && s.cls !== 'wait' ? ` · 오차 약 ${p.accuracy}m` : ''}</span></span>`;
      // 위치가 있는 사람은 눌러서 지도에서 그 사람에게 이동
      return p.lat != null
        ? `<button class="row loc-row loc-row--${s.cls}" data-action="loc.focus" data-id="${esc(p.id)}" aria-label="${esc(p.name)} 위치로 지도 이동">${inner}${ic('location-crosshairs', 'chev')}</button>`
        : `<div class="row loc-row loc-row--${s.cls}">${inner}</div>`;
    }).join('') || `<div class="empty">아직 위치가 없어요</div>`;
    drawMap(people);
  }

  async function drawMap(people) {
    let L;
    try { L = await loadLeaflet(); } catch (e) {
      const el = document.getElementById('loc-map');
      if (el) el.innerHTML = `<div class="empty">${ic('map')} 지도를 불러오지 못했어요. 아래 목록에서 마지막 위치 시각을 확인해 주세요.</div>`;
      return;
    }
    const el = document.getElementById('loc-map');
    if (!el || !onMapPage()) return;
    if (!map.leaflet) {
      map.leaflet = L.map(el, { zoomControl: true, attributionControl: true }).setView([36.5, 127.8], 7);
      // OSM 타일 서버는 Referer 없는 요청을 막음(403 'Access blocked'). 서버의 Referrer-Policy: same-origin 때문에 안 보내지므로
      // 타일 요청에만 사이트 주소(도메인까지, 경로·# 빼고)를 보냄 (2026-12-03)
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, referrerPolicy: 'strict-origin',
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }).addTo(map.leaflet);
    }
    const shown = people.filter(p => p.lat != null);
    const ids = new Set(shown.map(p => p.id));
    Object.keys(map.markers).forEach(id => { if (!ids.has(id)) { map.markers[id].remove(); delete map.markers[id]; } });   // 공유를 끈 사람은 바로 사라짐
    shown.forEach(p => {
      const s = personState(p);
      const icon = L.divIcon({ className: '', iconSize: [40, 40], iconAnchor: [20, 20],
        html: `<span class="loc-marker loc-marker--${s.cls}">${esc(p.name.slice(0, 1))}</span>` });
      const label = `<strong>${esc(p.name)}</strong><br>${esc(s.text)}`;
      if (map.markers[p.id]) { map.markers[p.id].setLatLng([p.lat, p.lng]).setIcon(icon).setPopupContent(label); }
      else { map.markers[p.id] = L.marker([p.lat, p.lng], { icon, title: p.name }).bindPopup(label).addTo(map.leaflet); }
    });
    if (!map.fitted && shown.length) {
      map.fitted = true;
      const focus = shown.find(p => p.id === R.query().get('focus'));   // 구성원 화면의 '위치 보기'
      if (focus) { map.leaflet.setView([focus.lat, focus.lng], 16); map.markers[focus.id].openPopup(); }
      else if (shown.length === 1) map.leaflet.setView([shown[0].lat, shown[0].lng], 15);
      else map.leaflet.fitBounds(shown.map(p => [p.lat, p.lng]), { padding: [40, 40], maxZoom: 16 });
    }
  }

  on('loc.focus', el => {
    const m = map.markers[el.dataset.id];
    if (!m || !map.leaflet) return;
    map.leaflet.setView(m.getLatLng(), Math.max(map.leaflet.getZoom(), 16));
    m.openPopup();
    const box = document.getElementById('loc-map');
    if (box) box.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  window.addEventListener('hashchange', () => { if (!onMapPage()) closeMap(); });

  /* ---------------- 가족 탭 맨 위의 '가족 위치' 요약 ----------------
     지도 대신 한 줄 요약 (가족 탭을 열 때마다 지도 타일을 받지 않도록, 낙상 정보보다 눈에 띄지 않도록).
     위치 값은 화면에만 쓰고 저장하지 않음. 가족 탭은 5초마다 다시 그려지므로 서버에서 받는 것은 30초에 한 번 */
  const SUMMARY_EVERY_MS = 30000;
  const sum = { data: null, at: 0, loading: false };
  function setSummary(data) { sum.data = data; sum.at = Date.now(); }
  const others = () => (sum.data && sum.data.people || []).filter(p => !p.me);

  function cardInner() {
    const d = sum.data;
    let sub, extra = '';
    if (!d) sub = '불러오는 중이에요';
    else if (!d.sharing) sub = '내 위치를 공유하면, 공유하는 가족끼리 서로의 위치를 볼 수 있어요';
    else {
      const ps = others();
      const located = ps.filter(p => p.lat != null);
      const stale = located.filter(p => personState(p).cls === 'stale').length;
      if (!ps.length) sub = '나만 공유 중이에요 · 다른 가족이 공유하면 여기에 보여요';
      else {
        const newest = located.reduce((t, p) => Math.max(t, p.updatedAt || 0), 0);
        sub = `가족 ${ps.length}명 공유 중${newest ? ` · 가장 최근 ${ago(newest)}` : ''}${stale ? ` · ${stale}명 업데이트 멈춤` : ''}`;
        extra = `<span class="loc-avatars" aria-hidden="true">${ps.slice(0, 4).map(p => UI.avatar(Sel.person(p.id) || { id: p.id, name: p.name }, 'sm')).join('')}</span>`;
      }
    }
    return `<button class="row" data-action="loc.map"><span class="det-dev__ic">${ic('map-location-dot')}</span>
      <span class="row__main"><span class="row__title">가족 위치</span><span class="row__sub" style="display:block">${esc(sub)}</span></span>
      ${extra}${ic('chevron-right', 'chev')}</button>`;
  }

  async function loadSummary() {
    if (sum.loading || !enabled()) return;
    sum.loading = true;
    try { setSummary(await FD.API.familyLocations()); } catch (e) { sum.at = Date.now(); } finally { sum.loading = false; }
    const box = document.getElementById('loc-family-card');
    if (box) box.innerHTML = cardInner();
  }

  /** HTML of the summary card for the family tab ('' when the feature is off). Refreshes itself in the background. */
  function familyCard() {
    if (!enabled()) return '';
    if (Date.now() - sum.at > SUMMARY_EVERY_MS) setTimeout(loadSummary, 0);
    return `<div class="card loc-family-card" id="loc-family-card" aria-label="가족 위치">${cardInner()}</div>`;
  }

  /** The person shares a position the viewer can see (for '위치 보기' on a member's page). */
  const visibleTo = id => !!(sum.data && sum.data.sharing && (sum.data.people || []).some(p => p.id === id && p.lat != null));
  on('loc.member', el => R.go('/family/map?focus=' + encodeURIComponent(el.dataset.id)));

  FD.Location = { enabled, refreshStatus, status: () => st.status, problem: () => st.problem, watching: () => st.watchId != null,
    native: () => st.native, nativeShare, sharingHere, familyCard, visibleTo };
})();
