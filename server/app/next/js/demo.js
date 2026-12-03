/* ------------------------------------------------------------------
 * demo.js — 시연용 감지 기기와 실시간 보기 (실제로 연결하거나 영상을 보내지 않음)
 *
 *   시연 기기   홈캠·CCTV·안 쓰는 휴대폰·이 휴대폰(브라우저)을 단계별 연결 화면으로 '연결한 척' 함.
 *               실제 모드: 이 브라우저(localStorage)에만 보관하고 서버 기기 목록에 합쳐서 보여 줌
 *               (서버 상태는 5초마다 통째로 바뀌므로 따로 보관). 늘 '정상'으로 보임.
 *               시험 모드: 연결 화면만 이 파일의 것을 쓰고, 기기는 예시 데이터(Act.addDevice)에 저장.
 *               Android 앱 안의 '이 휴대폰'·'안 쓰는 휴대폰'은 지금처럼 실제로 연결 (devices.js).
 *   실시간 보기 감지 대상자가 허용한 가족만, 허용한 때(사고 중에만/항상)에 집 카메라의 '실시간 화면'을 봄.
 *               화면은 방 그림을 카메라 화면처럼 꾸민 가짜 영상. 영상은 어디에도 저장하지 않고,
 *               누가 언제 봤는지만 이 브라우저에 기록 (대상자가 설정 화면에서 봄).
 * 동의·시청 기록·허용 요청도 이 브라우저에만 보관 (시험 모드에서 사용자를 바꿔 가며 시연 가능).
 * ------------------------------------------------------------------ */
(function () {
  const FD = (window.FD = window.FD || {});
  const UI = FD.UI;
  const { esc, ic, on, field, val, setError, openSheet, closeSheet, toast } = UI;
  const { Sel, Act } = FD.Store;
  const R = FD.Router;
  const LIVE = FD.MODE === 'live';
  const KEY = 'fd.demo.v1';

  /* ---------------- 보관 ---------------- */
  const empty = () => ({ devices: [], consent: {}, views: [], requests: [] });
  function load() {
    try { return Object.assign(empty(), JSON.parse(localStorage.getItem(KEY) || '{}')); } catch (e) { return empty(); }
  }
  let db = load();
  function save() { try { localStorage.setItem(KEY, JSON.stringify(db)); } catch (e) { /* 저장 공간 없음: 화면만 */ } }
  const refresh = () => { if (R && R.refresh) R.refresh(); if (UI.refreshSheet) UI.refreshSheet(); };
  window.addEventListener('storage', e => { if (e.key === KEY) { db = load(); refresh(); } });   // 다른 탭(다른 사용자)과 맞춤
  const uid = p => p + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  const now = () => FD.Store.now();
  const wait = ms => new Promise(r => setTimeout(r, ms));

  /* ---------------- 시연 기기: 서버 기기 목록에 합쳐서 보여 줌 ---------------- */
  function view(d) {
    const t = now();
    return Object.assign({}, d, {
      demo: true, status: 'ok', problem: null, since: d.createdAt, lastSeenAt: t - 4000 - (d.createdAt % 9000),
      battery: d.type === 'phone' ? 82 + (d.createdAt % 15) : null, charging: d.type === 'phone'
    });
  }
  const demoDevices = homeId => (LIVE ? db.devices.filter(d => d.homeId === homeId).map(view) : []);
  const baseDevices = Sel.devices, baseDevice = Sel.device;
  Sel.devices = homeId => baseDevices(homeId).concat(demoDevices(homeId));
  Sel.device = id => baseDevice(id) || (LIVE && db.devices.some(d => d.id === id) ? view(db.devices.find(d => d.id === id)) : undefined);

  /* 홈캠·CCTV 자세 확인 (시연): 사고가 난 방에 카메라가 있으면 그 카메라가 누운 자세를 본 것처럼 기록을 더함.
     사고가 열려 있는 동안은 10초마다 '누운 자세 확인', 끝난 사고는 감지부터 본인 응답·종료까지를 확인된 구간으로.
     실제 영상 분석은 없음. 감지 폰이 보낸 기록이 있으면 함께 보여 줌 */
  const CAM_TYPES = ['homecam', 'cctv'];
  const postureCam = inc => Sel.devices(inc.homeId).find(d => CAM_TYPES.includes(d.type) && d.location === inc.location && (d.createdAt || 0) <= inc.detectedAt + 60000);
  const basePosture = Sel.posture;
  Sel.posture = inc => {
    const p = basePosture(inc);
    const cam = postureCam(inc);
    if (!cam) return p;
    const t = now();
    const open = !Sel.isTerminal(inc);
    const tick = Math.floor(t / 10000) * 10000;
    const end = open ? tick : Math.max(inc.detectedAt, inc.selfOkAt || inc.closedAt || inc.reportedAt || inc.detectedAt + 600000);
    const runs = ((p && p.lyingRuns) || []).concat([[inc.detectedAt, end]]).sort((a, b) => a[0] - b[0]);
    const merged = runs.reduce((acc, r) => {
      const last = acc[acc.length - 1];
      if (last && r[0] <= last[1] + 20000) last[1] = Math.max(last[1], r[1]); else acc.push(r.slice());
      return acc;
    }, []);
    const name = `${UI.DEVICE_TYPE[cam.type] || '카메라'}(${cam.location})`;
    return Object.assign({}, p || {}, {
      lyingRuns: merged, by: ((p && p.by) || []).concat([name]),
      current: open ? 'lying' : (p && p.current), currentAt: open ? tick : (p && p.currentAt), lastLyingAt: end, multi: false
    });
  };

  function addDevice(o) {
    const d = { id: uid('demo-'), homeId: o.homeId, type: o.type, location: o.location, model: o.model || '', via: o.via || '',
      ownerId: o.own ? Sel.meId() : null, createdAt: now() };
    db.devices.push(d); save(); refresh();
    return d;
  }
  function removeDevice(id) { db.devices = db.devices.filter(d => d.id !== id); save(); refresh(); }
  const isDemo = id => db.devices.some(d => d.id === id);
  const myPhone = me => (LIVE ? db.devices.find(d => d.ownerId === me.id && d.type === 'phone') : null);

  /* ---------------- 카메라처럼 보이는 가짜 화면 ---------------- */
  // 화면 잡티: 작은 무작위 점 이미지를 한 번 만들어 계속 움직임
  let GRAIN = '';
  try {
    const c = document.createElement('canvas'); c.width = c.height = 96;
    const x = c.getContext('2d'); const img = x.createImageData(96, 96);
    for (let i = 0; i < img.data.length; i += 4) { const v = Math.random() * 255; img.data[i] = img.data[i + 1] = img.data[i + 2] = v; img.data[i + 3] = 26; }
    x.putImageData(img, 0, 0); GRAIN = c.toDataURL();
  } catch (e) { GRAIN = ''; }

  const ROOM = {
    living: `
      <rect x="92" y="48" width="66" height="58" rx="2" fill="url(#win)"/><rect x="92" y="48" width="66" height="58" rx="2" fill="none" stroke="#f4f1ea" stroke-width="3"/>
      <line x1="125" y1="48" x2="125" y2="106" stroke="#f4f1ea" stroke-width="2"/><rect x="84" y="44" width="10" height="72" fill="#c9b9a2"/><rect x="156" y="44" width="10" height="72" fill="#c9b9a2"/>
      <rect x="232" y="70" width="104" height="10" rx="3" fill="#57493d"/>
      <rect x="196" y="112" width="148" height="34" rx="8" fill="#7d8ea3"/><rect x="190" y="98" width="160" height="26" rx="10" fill="#8a9bb0"/>
      <rect x="200" y="118" width="64" height="20" rx="6" fill="#95a6ba"/><rect x="272" y="118" width="64" height="20" rx="6" fill="#95a6ba"/>
      <rect x="186" y="110" width="14" height="40" rx="6" fill="#71839a"/><rect x="340" y="110" width="14" height="40" rx="6" fill="#71839a"/>
      <ellipse cx="250" cy="206" rx="120" ry="22" fill="#a7897a" opacity=".55"/>
      <rect x="150" y="196" width="96" height="10" rx="3" fill="#6b5442"/><rect x="158" y="206" width="6" height="18" fill="#5b4636"/><rect x="232" y="206" width="6" height="18" fill="#5b4636"/>
      <rect x="360" y="122" width="22" height="26" rx="4" fill="#8c6a50"/><circle cx="371" cy="110" r="16" fill="#5f8b62"/><circle cx="362" cy="100" r="10" fill="#6f9c71"/>`,
    bed: `
      <rect x="250" y="40" width="70" height="44" rx="3" fill="url(#win)" opacity=".9"/><rect x="250" y="40" width="70" height="44" rx="3" fill="none" stroke="#f4f1ea" stroke-width="3"/>
      <rect x="66" y="60" width="62" height="110" rx="3" fill="#b99f82"/><line x1="97" y1="62" x2="97" y2="168" stroke="#a48b70" stroke-width="2"/>
      <rect x="168" y="84" width="150" height="40" rx="10" fill="#8f7a66"/>
      <path d="M160 120 L330 120 L352 182 L140 182 Z" fill="#e8e2d8"/><path d="M150 140 L340 140 L356 184 L136 184 Z" fill="#b6c4d6"/>
      <rect x="180" y="104" width="56" height="20" rx="8" fill="#f5f2ec"/><rect x="250" y="104" width="56" height="20" rx="8" fill="#f5f2ec"/>
      <rect x="338" y="118" width="34" height="34" rx="3" fill="#8a6c52"/><path d="M346 96 L364 96 L360 112 L350 112 Z" fill="#f3d9a4"/><rect x="354" y="112" width="2" height="8" fill="#6b5442"/>
      <circle cx="355" cy="104" r="34" fill="#ffe7b0" opacity=".14"/>`,
    kitchen: `
      <rect x="66" y="44" width="250" height="40" rx="2" fill="#d7cfc3"/><line x1="128" y1="44" x2="128" y2="84" stroke="#c3baad" stroke-width="2"/><line x1="190" y1="44" x2="190" y2="84" stroke="#c3baad" stroke-width="2"/><line x1="252" y1="44" x2="252" y2="84" stroke="#c3baad" stroke-width="2"/>
      <rect x="66" y="118" width="250" height="46" fill="#cfc6b8"/><rect x="62" y="112" width="258" height="8" rx="2" fill="#efeae2"/>
      <rect x="150" y="104" width="44" height="10" rx="3" fill="#9aa4ae"/><rect x="230" y="98" width="30" height="16" rx="3" fill="#3c4248"/>
      <rect x="326" y="40" width="62" height="126" rx="5" fill="#e6e8ea"/><line x1="326" y1="96" x2="388" y2="96" stroke="#c9cdd1" stroke-width="2"/><rect x="332" y="68" width="3" height="18" fill="#9aa1a8"/><rect x="332" y="104" width="3" height="22" fill="#9aa1a8"/>
      <rect x="180" y="186" width="110" height="9" rx="3" fill="#8b6b52"/><rect x="190" y="195" width="6" height="26" fill="#6e5440"/><rect x="274" y="195" width="6" height="26" fill="#6e5440"/>`,
    entry: `
      <rect x="226" y="52" width="70" height="114" rx="3" fill="#7a6250"/><rect x="232" y="58" width="58" height="102" rx="2" fill="#8b7059"/><circle cx="282" cy="112" r="4" fill="#d9c38a"/>
      <rect x="110" y="120" width="86" height="46" rx="3" fill="#cbbba5"/><line x1="110" y1="143" x2="196" y2="143" stroke="#b8a68e" stroke-width="2"/>
      <rect x="130" y="70" width="40" height="3" fill="#6b5442"/><path d="M138 73 L138 96 Q144 104 150 96 L150 73" fill="#5f7a99"/>
      <rect x="226" y="176" width="82" height="16" rx="4" fill="#9c8574"/><path d="M120 190 l18 -4 l4 6 l-20 4z" fill="#3e3a36"/><path d="M146 194 l18 -4 l4 6 l-20 4z" fill="#3e3a36"/>`,
    bath: `
      <rect x="60" y="30" width="340" height="135" fill="url(#tile)"/>
      <rect x="196" y="118" width="170" height="46" rx="14" fill="#f1f3f4"/><rect x="204" y="112" width="154" height="12" rx="6" fill="#e3e7ea"/>
      <rect x="96" y="96" width="56" height="14" rx="6" fill="#f1f3f4"/><rect x="118" y="110" width="12" height="54" fill="#e3e7ea"/><rect x="104" y="50" width="40" height="36" rx="4" fill="#bcd2dc" stroke="#e9eef0" stroke-width="3"/>`,
    generic: `
      <rect x="250" y="46" width="76" height="56" rx="3" fill="url(#win)"/><rect x="250" y="46" width="76" height="56" rx="3" fill="none" stroke="#f4f1ea" stroke-width="3"/>
      <rect x="90" y="56" width="70" height="8" fill="#8c6a50"/><rect x="90" y="86" width="70" height="8" fill="#8c6a50"/><rect x="96" y="40" width="10" height="16" fill="#5f7a99"/><rect x="110" y="44" width="8" height="12" fill="#b46b55"/><rect x="128" y="72" width="12" height="14" fill="#6f9c71"/>
      <rect x="230" y="124" width="120" height="10" rx="3" fill="#8b6b52"/><rect x="238" y="134" width="6" height="32" fill="#6e5440"/><rect x="336" y="134" width="6" height="32" fill="#6e5440"/>
      <rect x="262" y="104" width="44" height="20" rx="3" fill="#3c4248"/><path d="M200 150 h30 v28 h-30z" fill="#5b6c80"/>`
  };
  function roomKind(loc) {
    loc = loc || '';
    if (/거실|리빙/.test(loc)) return 'living';
    if (/안방|침실|방/.test(loc) && !/작은방|공부/.test(loc)) return 'bed';
    if (/주방|부엌|식당/.test(loc)) return 'kitchen';
    if (/현관|입구|복도/.test(loc)) return 'entry';
    if (/욕실|화장실|목욕/.test(loc)) return 'bath';
    return 'generic';
  }
  // 사람: 서 있음 / 앉아 있음(거실 소파) / 누워 있음(사고 중)
  function person(pose, kind) {
    if (pose === 'lying') {
      return `<g class="cam__person"><ellipse cx="150" cy="214" rx="58" ry="7" fill="#000" opacity=".18"/>
        <rect x="104" y="196" width="78" height="18" rx="9" fill="#55688a"/><rect x="176" y="199" width="44" height="12" rx="6" fill="#3f4d63"/>
        <circle cx="94" cy="204" r="10" fill="#e2bb9c"/><path d="M86 198 q8 -8 16 -2" fill="#3a2a22"/><rect x="112" y="186" width="34" height="9" rx="4.5" fill="#55688a" transform="rotate(-18 112 186)"/></g>`;
    }
    if (pose === 'sit' && kind === 'living') {
      return `<g class="cam__person cam__person--breathe"><rect x="232" y="104" width="30" height="40" rx="12" fill="#5d6f8f"/><circle cx="247" cy="94" r="11" fill="#e2bb9c"/>
        <path d="M236 88 q11 -13 23 0 q-3 -7 -11 -8 q-8 0 -12 8z" fill="#3a2a22"/><rect x="236" y="138" width="40" height="11" rx="5.5" fill="#3f4d63"/><rect x="268" y="140" width="10" height="34" rx="5" fill="#3f4d63"/></g>`;
    }
    return `<g class="cam__person cam__person--sway"><ellipse cx="150" cy="222" rx="22" ry="5" fill="#000" opacity=".18"/>
      <rect x="138" y="160" width="10" height="60" rx="5" fill="#3f4d63"/><rect x="152" y="160" width="10" height="60" rx="5" fill="#3f4d63"/>
      <rect x="134" y="116" width="32" height="52" rx="12" fill="#5d6f8f"/><rect x="128" y="120" width="9" height="40" rx="4.5" fill="#55688a"/><rect x="163" y="120" width="9" height="40" rx="4.5" fill="#55688a"/>
      <circle cx="150" cy="104" r="12" fill="#e2bb9c"/><path d="M138 100 q12 -15 25 0 q-3 -8 -12 -9 q-9 0 -13 9z" fill="#3a2a22"/></g>`;
  }
  /* 카메라 화면 html. o: {location, type, pose, privacy, size: 'sm'|'md'|'lg', label} */
  function scene(o) {
    const kind = roomKind(o.location);
    const floor = kind === 'bath' ? '#d9dfe3' : kind === 'kitchen' ? '#cdbda8' : '#b48d68';
    const pose = o.pose || (kind === 'living' ? 'sit' : 'stand');
    const t = new Date(now());
    const ts = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')} ${t.toTimeString().slice(0, 8)}`;
    return `<div class="cam cam--${esc(o.type || 'homecam')} cam--${o.size || 'md'}${o.privacy ? ' cam--privacy' : ''}">
      <svg class="cam__svg" viewBox="0 0 400 250" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
        <defs>
          <linearGradient id="win" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#cfe3f2"/><stop offset="1" stop-color="#f4f8fb"/></linearGradient>
          <linearGradient id="wall" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#e6e0d6"/><stop offset="1" stop-color="#d3ccc0"/></linearGradient>
          <linearGradient id="flr" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${floor}"/><stop offset="1" stop-color="#8c6c50" stop-opacity=".9"/></linearGradient>
          <pattern id="tile" width="22" height="22" patternUnits="userSpaceOnUse"><rect width="22" height="22" fill="#e7ecee"/><path d="M22 0H0V22" fill="none" stroke="#d3dadd" stroke-width="1.5"/></pattern>
          <radialGradient id="light" cx=".35" cy=".25" r=".9"><stop offset="0" stop-color="#fff" stop-opacity=".28"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
        </defs>
        <g class="cam__bg">
          <rect width="400" height="250" fill="url(#wall)"/>
          <polygon points="0,0 400,0 400,30 60,30" fill="#efebe4"/>
          <polygon points="0,0 60,30 60,165 0,250" fill="#cbc3b6"/>
          <polygon points="0,250 60,165 400,165 400,250" fill="url(#flr)"/>
          ${kind === 'bath' ? '' : Array.from({ length: 7 }, (_, i) => `<line x1="${60 + i * 52}" y1="165" x2="${-40 + i * 78}" y2="250" stroke="#000" stroke-opacity=".06"/>`).join('')}
          <rect x="60" y="161" width="340" height="5" fill="#f1ece4"/>
          ${ROOM[kind]}
          <rect width="400" height="250" fill="url(#light)"/>
        </g>
        ${o.empty ? '' : person(pose, kind)}
      </svg>
      <div class="cam__grain" style="${GRAIN ? `background-image:url(${GRAIN})` : ''}"></div><div class="cam__vignette"></div>
      ${o.size === 'sm' ? '' : `<div class="cam__hud"><span class="cam__live"><i></i>LIVE</span><span class="cam__time" data-camtime>${ts}</span></div>
      <div class="cam__label">${esc(o.label || '')}</div>`}
      ${o.privacy ? '<div class="cam__pmark">개인정보 보호 화면</div>' : ''}
    </div>`;
  }
  // 화면의 시각을 1초마다 갱신 (영상이 흐르는 것처럼)
  setInterval(() => {
    const els = document.querySelectorAll('[data-camtime]');
    if (!els.length) return;
    const t = new Date(now());
    const ts = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')} ${t.toTimeString().slice(0, 8)}`;
    els.forEach(e => { e.textContent = ts; });
  }, 1000);

  /* ---------------- 단계별 연결 화면 (시트 안에서) ---------------- */
  const MODELS = {
    homecam: [{ name: 'Wi‑Fi 홈캠 C2 Pro', ip: '192.168.0.23', sig: '강함', bars: 3 }, { name: 'Wi‑Fi 홈캠 360', ip: '192.168.0.31', sig: '보통', bars: 2 }],
    phone: ['Galaxy A32', 'Galaxy S20', 'iPhone XR'],
    channels: ['현관', '거실', '주방', '주차장']
  };
  const STEPS = {
    homecam: ['홈캠과 연결', '영상 신호 받기', '사람 인식 준비', '낙상 감지 시작'],
    cctv: ['녹화기 채널 연결', '영상 신호 받기', '사람 인식 준비', '낙상 감지 시작'],
    phone: ['감지 휴대폰과 연결', '카메라 권한 확인', '배터리 절약 예외 확인', '낙상 감지 시작'],
    self: ['카메라 켜기', '화면 각도 확인', '백그라운드 감지 준비', '낙상 감지 시작']
  };
  const bars = n => `<span class="sig">${[1, 2, 3].map(i => `<i class="${i <= n ? 'on' : ''}"></i>`).join('')}</span>`;
  const loading = (t, s) => `<div class="dm-load"><div class="dm-radar"><i></i><i></i><i></i><span>${ic('wifi')}</span></div>
    <p class="dm-load__t">${t}</p>${s ? `<p class="row__sub" style="text-align:center;margin-top:6px">${s}</p>` : ''}</div>`;

  /* api: openSheet 결과. o: {type:'homecam'|'cctv'|'phone'|'self', location}. 성공하면 {type, location, model, via, own}, 닫으면 null */
  function connect(api, o) {
    return new Promise(resolve => {
      const alive = () => api.el && document.body.contains(api.el);
      let done = false;
      const finish = r => { if (!done) { done = true; resolve(r); } };
      const watch = setInterval(() => { if (!alive()) { clearInterval(watch); finish(null); } }, 400);
      const result = { type: o.type === 'self' ? 'phone' : o.type, location: o.location, own: o.type === 'self', model: '', via: '' };
      const title = `${o.type === 'self' ? '이 휴대폰' : UI.DEVICE_TYPE[o.type] || '기기'} · ${o.location}`;

      async function checklist(model) {
        const steps = STEPS[o.type] || STEPS.homecam;
        const html = k => `<p class="row__sub" style="text-align:center">${esc(title)}${model ? ` · ${esc(model)}` : ''}</p>
          <ul class="dm-steps">${steps.map((s, i) => `<li class="${i < k ? 'is-done' : i === k ? 'is-now' : ''}">
            <span class="dm-steps__ic">${i < k ? ic('check') : i === k ? '<span class="spinner spinner--dark"></span>' : ''}</span>${esc(s)}</li>`).join('')}</ul>`;
        for (let k = 0; k <= steps.length; k++) {
          if (!alive()) return;
          api.replace(html(k));
          if (k < steps.length) await wait(650 + Math.random() * 450);
        }
        await wait(350);
        if (!alive()) return;
        api.replace(`<div class="dm-ok">${scene({ location: o.location, type: result.type, size: 'md', label: title })}
          <p class="dm-ok__t">${ic('circle-check')} 연결됐어요</p>
          <p class="row__sub" style="text-align:center">${esc(title)}에서 낙상 감지를 시작했어요.</p></div>
          <div class="kv" style="margin:16px 0">
            ${model ? `<div class="kv__row"><span class="kv__k">기기</span><span class="kv__v">${esc(model)}</span></div>` : ''}
            <div class="kv__row"><span class="kv__k">연결</span><span class="kv__v">${esc(result.via)}</span></div>
            <div class="kv__row"><span class="kv__k">상태</span><span class="kv__v" style="color:var(--ok)">정상 · 방금 신호 받음</span></div>
          </div>
          <button class="btn btn--primary btn--lg btn--block" data-action="demo.done">완료</button>`);
        on('demo.done', () => { clearInterval(watch); finish(result); });
      }

      if (o.type === 'homecam') {
        api.replace(loading('같은 Wi‑Fi에서 홈캠을 찾고 있어요', '홈캠 전원이 켜져 있고, 이 휴대폰과 같은 Wi‑Fi에 연결돼 있어야 해요.'));
        wait(2300).then(() => {
          if (!alive()) return;
          const list = () => `<p class="label">찾은 홈캠 ${MODELS.homecam.length}대</p>
            <div class="stack">${MODELS.homecam.map((m, i) => `<button class="choice" data-action="demo.pick" data-i="${i}"><span class="choice__ic">${ic('video')}</span>
              <span style="flex:1"><span class="choice__t">${esc(m.name)}</span><span class="choice__s" style="display:block">${esc(m.ip)} · 신호 ${esc(m.sig)}</span></span>${bars(m.bars)}</button>`).join('')}</div>
            <button class="link-btn" style="margin-top:14px" data-action="demo.rescan">${ic('magnifying-glass')} 다시 찾기</button>
            <div class="notice" style="margin-top:12px">${ic('circle-info')}<span>목록에 없으면 홈캠 앱에서 'RTSP·ONVIF 사용'을 켠 뒤 다시 찾아 주세요.</span></div>`;
          api.replace(list());
          on('demo.rescan', () => { api.replace(loading('다시 찾고 있어요')); wait(1500).then(() => { if (alive()) api.replace(list()); }); });
          on('demo.pick', el => { const m = MODELS.homecam[+el.dataset.i]; result.model = m.name; result.via = `Wi‑Fi · ${m.ip}`; checklist(m.name); });
        });
      } else if (o.type === 'cctv') {
        const form = (err) => `${field({ id: 'dm-nvr', label: '녹화기(NVR) 주소', value: '192.168.0.100', maxlength: 40 })}
          ${field({ id: 'dm-code', label: '녹화기 앱의 6자리 연결 코드', placeholder: '예) 482913', maxlength: 6, inputmode: 'numeric' })}
          ${err ? `<p class="field__error" style="margin:-8px 0 12px">${esc(err)}</p>` : ''}
          <div class="notice">${ic('circle-info')}<span>녹화기 앱의 '외부 앱 연결'에서 연결 코드를 만들 수 있어요. 녹화기 비밀번호는 이 앱에 저장하지 않아요.</span></div>
          <button class="btn btn--primary btn--lg btn--block" style="margin-top:16px" data-action="demo.nvr">채널 불러오기</button>`;
        api.replace(form());
        on('demo.nvr', () => {
          const code = (document.getElementById('dm-code') || {}).value || '';
          if (!/^\d{6}$/.test(code.trim())) { setError('dm-code', '숫자 6자리를 입력해 주세요.'); return; }
          api.replace(loading('녹화기에서 채널을 불러오고 있어요'));
          wait(1700).then(() => {
            if (!alive()) return;
            const pick = MODELS.channels.findIndex(c => o.location.includes(c));
            api.replace(`<p class="label">채널을 골라 주세요</p>
              <div class="dm-ch">${MODELS.channels.map((c, i) => `<button class="dm-ch__item${i === pick ? ' is-on' : ''}" data-action="demo.ch" data-i="${i}">
                ${scene({ location: c, type: 'cctv', size: 'sm', empty: i === 3 })}<span>CH${i + 1} · ${esc(c)}</span></button>`).join('')}</div>`);
            on('demo.ch', el => { const i = +el.dataset.i; result.model = `녹화기 CH${i + 1}`; result.via = `녹화기 · ${(document.getElementById('dm-nvr') || {}).value || '192.168.0.100'}`; checklist(result.model); });
          });
        });
      } else if (o.type === 'phone') {
        const code = Array.from({ length: 6 }, () => 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'[Math.floor(Math.random() * 31)]).join('');
        const exp = now() + 10 * 60 * 1000;
        api.replace(`<p class="row__sub" style="text-align:center">${esc(title)}</p>
          <p class="label" style="margin:14px 0 8px;text-align:center">연결 코드</p>
          <div class="code-box" aria-label="연결 코드 ${code}">${code.split('').map(c => `<span>${c}</span>`).join('')}</div>
          <p class="expire" style="text-align:center;margin-top:10px">${ic('clock')} 남은 시간 <b data-cd="${exp}">--:--</b></p>
          <div class="dm-wait"><span class="spinner spinner--dark"></span> 감지 휴대폰에서 코드를 입력하기를 기다리고 있어요</div>
          <div class="notice" style="margin-top:14px">${ic('circle-info')}<span>감지 전용으로 쓸 휴대폰에 이 앱을 설치해 열고, 첫 화면 아래의 '감지용 휴대전화 연결하기'에서 이 코드를 입력해 주세요.</span></div>`);
        if (UI.tick) UI.tick(api.body());
        const model = MODELS.phone[Math.floor(Math.random() * MODELS.phone.length)];
        wait(5200).then(() => {
          if (!alive()) return;
          api.replace(`<div class="dm-ok"><p class="dm-ok__t" style="color:var(--primary)">${ic('mobile-screen')} ${esc(model)}에서 코드를 입력했어요</p></div>`);
          result.model = model; result.via = '연결 코드';
          wait(1100).then(() => alive() && checklist(model));
        });
      } else {   // self: 이 휴대폰 (브라우저)
        api.replace(`<div class="dm-perm"><div class="dm-perm__ic">${ic('camera')}</div>
          <p class="dm-perm__t">'낙상 지킴이'에서 카메라를<br>사용하도록 허용할까요?</p>
          <p class="row__sub" style="text-align:center">영상은 이 휴대폰 안에서 낙상 판단에만 쓰여요.</p>
          <div class="dm-perm__btns"><button data-action="demo.perm-yes">앱 사용 중에만 허용</button><button data-action="demo.perm-no">허용 안 함</button></div></div>`);
        on('demo.perm-no', () => { toast('카메라를 허용해야 이 휴대폰으로 감지할 수 있어요'); });
        on('demo.perm-yes', async () => {
          const checks = ['방이 충분히 밝아요', '사람의 온몸이 화면에 보여요', '휴대폰이 흔들리지 않아요'];
          const html = k => `<p class="label">사람이 잘 보이는지 확인할게요</p>
            <div class="dm-frame">${scene({ location: o.location, type: 'phone', size: 'md', label: '이 휴대폰 · 미리보기' })}<div class="dm-frame__guide"></div></div>
            <ul class="dm-steps dm-steps--compact">${checks.map((c, i) => `<li class="${i < k ? 'is-done' : i === k ? 'is-now' : ''}"><span class="dm-steps__ic">${i < k ? ic('check') : i === k ? '<span class="spinner spinner--dark"></span>' : ''}</span>${c}</li>`).join('')}</ul>
            <button class="btn btn--primary btn--lg btn--block"${k < checks.length ? ' disabled' : ''} data-action="demo.self-go">연결하고 감지 시작</button>`;
          for (let k = 0; k <= checks.length; k++) { if (!alive()) return; api.replace(html(k)); if (k < checks.length) await wait(800); }
          on('demo.self-go', () => { result.model = '이 휴대폰'; result.via = '로그인한 계정'; checklist(''); });
        });
      }
    });
  }

  /* ---------------- 실시간 보기: 동의와 권한 ---------------- */
  const consentOf = id => db.consent[id] || null;
  const activeIncident = homeId => Sel.activeIncidents().some(i => i.homeId === homeId);
  /* viewer 가 그 집 카메라를 볼 수 있는지. {ok, why, waiting:[대상자]} */
  function access(homeId, viewer) {
    viewer = viewer || Sel.me();
    const targets = Sel.targets(homeId).filter(t => t.id !== viewer.id);
    if (!targets.length) return Sel.isMine(homeId, viewer) ? { ok: true } : { ok: false, why: 'none', waiting: [] };
    const waiting = targets.filter(t => { const c = consentOf(t.id); return !(c && c.on && c.viewers.includes(viewer.id)); });
    if (waiting.length) return { ok: false, why: 'consent', waiting };
    const onlyIncident = targets.some(t => consentOf(t.id).scope === 'incident');
    if (onlyIncident && !activeIncident(homeId)) return { ok: false, why: 'incident', waiting: targets.filter(t => consentOf(t.id).scope === 'incident') };
    return { ok: true, privacyFirst: targets.some(t => consentOf(t.id).privacyFirst) };
  }

  let liveTimer = null;
  function openLive(deviceId) {
    const d = Sel.device(deviceId); if (!d) return;
    const me = Sel.me(); const h = Sel.home(d.homeId);
    const a = access(d.homeId, me);
    if (!a.ok) { lockedSheet(d, a); return; }
    const devs = Sel.devices(d.homeId);
    let cur = d, privacy = !!a.privacyFirst, sound = false, startedAt = now();
    const viewId = uid('v-');
    db.views.unshift({ id: viewId, viewerId: me.id, homeId: d.homeId, deviceId: d.id, deviceName: UI.deviceName(d), at: startedAt, secs: 0, live: true });
    db.views = db.views.slice(0, 40); save();
    const inc = Sel.activeIncidents().find(i => i.homeId === d.homeId);
    const watched = Sel.targets(d.homeId).filter(t => t.id !== me.id).map(t => t.name);
    const html = () => `<div class="live">
        <div class="live__head"><div><p class="live__t">${esc(UI.deviceName(cur))}</p><p class="live__s">${esc(Sel.homeName(h, me))} · <span data-livetime>00:00</span> 보는 중</p></div>
          <span class="live__q">${bars(3)} 원활</span></div>
        ${scene({ location: cur.location, type: cur.type, size: 'lg', privacy, pose: inc && inc.location === cur.location ? 'lying' : undefined, label: `${UI.DEVICE_TYPE[cur.type] || '카메라'} · ${cur.location}` })}
        ${devs.length > 1 ? `<div class="live__cams">${devs.map(x => `<button class="${x.id === cur.id ? 'is-on' : ''}" data-action="live.cam" data-id="${x.id}">${ic(UI.DEVICE_ICON[x.type] || 'video')} ${esc(x.location)}</button>`).join('')}</div>` : ''}
        <div class="live__ctrl">
          <button class="${privacy ? 'is-on' : ''}" data-action="live.privacy">${ic(privacy ? 'eye-slash' : 'user')}<span>${privacy ? '실루엣으로 보는 중' : '실루엣으로 보기'}</span></button>
          <button class="${sound ? 'is-on' : ''}" data-action="live.sound">${ic(sound ? 'radio' : 'bell-slash')}<span>${sound ? '소리 듣는 중' : '소리 끔'}</span></button>
          <button data-action="live.talk">${ic('phone')}<span>말하기</span></button>
        </div>
        <div class="live__note">${ic('lock')}<span>${watched.length ? `${esc(watched.join('·'))}님 휴대폰에 '가족이 보는 중'이 표시돼요. ` : ''}영상은 저장되지 않고, 누가 언제 봤는지만 기록돼요.</span></div>
        ${inc ? `<div class="live__inc">${ic('triangle-exclamation')}<span>낙상 사고 진행 중 · ${esc(inc.location)}</span></div>` : ''}
        <button class="btn btn--block live__close" data-action="live.close">보기 끝내기</button>
      </div>`;
    const api = openSheet({ title: '실시간 보기', html: html(), full: true,
      onMount: el => { el.closest('.sheet') && el.closest('.sheet').classList.add('sheet--live'); },
      onClose: () => {
        clearInterval(liveTimer); liveTimer = null;
        const v = db.views.find(x => x.id === viewId); if (v) { v.secs = Math.round((now() - startedAt) / 1000); v.live = false; save(); }
      } });
    const sheet = api.el && api.el.querySelector('.sheet'); if (sheet) sheet.classList.add('sheet--live');
    clearInterval(liveTimer);
    liveTimer = setInterval(() => {
      const s = Math.floor((now() - startedAt) / 1000);
      document.querySelectorAll('[data-livetime]').forEach(e => { e.textContent = `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; });
      const v = db.views.find(x => x.id === viewId); if (v) { v.secs = s; v.seenAt = now(); save(); }
    }, 1000);
    on('live.cam', el => { cur = Sel.device(el.dataset.id) || cur; api.replace(html()); });
    on('live.privacy', () => { privacy = !privacy; api.replace(html()); });
    on('live.sound', () => { sound = !sound; api.replace(html()); toast(sound ? '카메라 주변 소리를 듣고 있어요' : '소리를 껐어요'); });
    on('live.talk', () => toast(`${cur.location}의 카메라 스피커로 말하는 중이에요. 한 번 더 누르면 끝나요`));
    on('live.close', () => closeSheet());
  }

  function lockedSheet(d, a) {
    const me = Sel.me();
    const names = (a.waiting || []).map(t => t.name);
    const asked = (a.waiting || []).filter(t => db.requests.some(r => r.from === me.id && r.to === t.id && !r.answered));
    const body = a.why === 'incident'
      ? `<p class="dm-lock__t">사고가 났을 때만 볼 수 있어요</p><p class="row__sub" style="text-align:center">${esc(names.join('·'))}님이 실시간 보기를 '사고가 났을 때만'으로 허용했어요. 지금은 진행 중인 낙상 사고가 없어요.</p>`
      : a.why === 'none'
        ? `<p class="dm-lock__t">이 집에 연결된 가족만 볼 수 있어요</p>`
        : `<p class="dm-lock__t">${esc(names.join('·'))}님의 허용이 필요해요</p>
          <p class="row__sub" style="text-align:center">실시간 보기는 감지 대상자 본인이 허용한 가족만 쓸 수 있어요. 허용 요청을 보내면 ${esc(names.join('·'))}님에게 알림이 가요.</p>`;
    const api = openSheet({ title: '실시간 보기', html: `<div class="dm-lock"><div class="dm-lock__ic">${ic('lock')}</div>${body}</div>
      ${a.why === 'consent' ? (asked.length === names.length
        ? `<div class="notice" style="margin-top:16px">${ic('clock')}<span>허용 요청을 보냈어요. ${esc(names.join('·'))}님이 허용하면 볼 수 있어요.</span></div>`
        : `<button class="btn btn--primary btn--lg btn--block" style="margin-top:18px" data-action="live.ask">${ic('paper-plane')} 허용 요청 보내기</button>`) : ''}
      <button class="btn btn--ghost btn--block" style="margin-top:10px" data-action="sheet.close">닫기</button>` });
    on('live.ask', () => {
      (a.waiting || []).forEach(t => { if (!db.requests.some(r => r.from === me.id && r.to === t.id && !r.answered)) db.requests.push({ id: uid('rq-'), from: me.id, to: t.id, at: now() }); });
      save(); api.close(); toast(`${names.join('·')}님에게 허용 요청을 보냈어요`, 'ok');
    });
  }

  /* 기기 상세·사고 화면에 넣는 버튼 */
  function liveButton(d, cls) {
    const a = access(d.homeId);
    return `<button class="btn ${cls || 'btn--soft'} btn--block" data-action="live.open" data-id="${d.id}">${ic(a.ok ? 'video' : 'lock')} 실시간 보기${a.ok ? '' : a.why === 'incident' ? ' (사고 중에만)' : ' (허용 필요)'}</button>`;
  }
  function incidentButton(inc) {
    const devs = Sel.devices(inc.homeId);
    if (!devs.length) return '';
    const d = devs.find(x => x.location === inc.location) || devs[0];
    return `<button class="btn btn--call" style="margin-top:12px;width:100%" data-action="live.open" data-id="${d.id}">${ic('video')} ${esc(d.location)} 실시간으로 보기</button>`;
  }
  on('live.open', el => openLive(el.dataset.id));

  /* 대상자 홈: 가족이 지금 보고 있으면 알려 줌 (시청 중 신호가 10초 안에 온 것만) */
  function watchingBanner(me) {
    if (!me || !me.isTarget) return '';
    const t = now();
    const v = db.views.find(x => x.live && x.viewerId !== me.id && me.homeIds.includes(x.homeId) && t - (x.seenAt || x.at) < 10000);
    if (!v) return '';
    const who = Sel.person(v.viewerId);
    return `<button class="watch-banner" data-action="liveview.settings">${ic('video')}<span><b>${esc(who ? who.name : '가족')}님이 실시간으로 보는 중</b><br><small>${esc(v.deviceName)} · 내가 허용한 실시간 보기</small></span>${ic('chevron-right', 'chev')}</button>`;
  }
  setInterval(() => { if (R.path && R.path() === '/' && Sel.me() && Sel.me().isTarget) { db = load(); R.refresh(); } }, 5000);

  /* ---------------- 설정: 실시간 보기 허용 (대상자 본인만) ---------------- */
  const CONSENT = [
    ['video', '집에 연결된 카메라의 지금 화면을, 내가 고른 가족이 휴대폰으로 볼 수 있어요.'],
    ['clock', "'사고가 났을 때만'을 고르면 낙상 사고가 진행 중일 때만 볼 수 있어요."],
    ['eye-slash', '영상은 저장·녹화되지 않아요. 누가 언제 얼마나 봤는지만 기록되고, 나는 그 기록을 볼 수 있어요.'],
    ['bell', "가족이 보기 시작하면 내 휴대폰에 '가족이 보는 중'이 표시돼요."],
    ['user-lock', '다른 가족이 대신 허용하거나 끌 수 없어요. 언제든 직접 끌 수 있고, 끄면 바로 볼 수 없게 돼요.'],
    ['shield-halved', '허용하지 않아도 낙상 감지와 알림은 똑같이 동작해요.']
  ];
  let draft = null;
  const redraw = () => R.go(R.path());   // 이 화면은 자동 갱신 화면이 아니라 직접 다시 그림
  R.register('/settings/liveview', () => {
    const me = Sel.me();
    const fam = Sel.people(me.groupId).filter(p => p.id !== me.id);
    const c = consentOf(me.id);
    if (!me.isTarget) {
      const targets = Sel.people(me.groupId).filter(p => p.isTarget && p.id !== me.id);
      return `${sub('실시간 영상 보기')}<div class="page page--tight">
        <p class="page-sub" style="margin:0 2px 16px">실시간 보기는 감지 대상자 본인이 허용해요. 허용받은 가족만, 허용한 때에 볼 수 있어요.</p>
        <div class="card">${targets.length ? targets.map(t => { const x = consentOf(t.id); const okMe = x && x.on && x.viewers.includes(me.id);
          return `<div class="row">${UI.avatar(t)}<span class="row__main"><span class="row__title">${esc(t.name)}</span><span class="row__sub" style="display:block">${okMe ? (x.scope === 'always' ? '나에게 허용 · 항상' : '나에게 허용 · 사고가 났을 때만') : '아직 나에게 허용하지 않았어요'}</span></span>
            <span class="tag ${okMe ? 'tag--ok' : ''}">${okMe ? '허용' : '미허용'}</span></div>`; }).join('') : '<div class="empty">그룹에 감지 대상자가 없어요</div>'}</div>
        <p class="row__sub" style="margin:14px 4px 0">기기 상세 화면의 '실시간 보기'에서 허용 요청을 보낼 수 있어요.</p></div>`;
    }
    if (!draft || draft.who !== me.id) draft = { who: me.id, viewers: c ? c.viewers.slice() : [], scope: c ? c.scope : 'incident', privacyFirst: c ? !!c.privacyFirst : true };
    const reqs = db.requests.filter(r => r.to === me.id && !r.answered);
    const views = db.views.filter(v => v.viewerId !== me.id && me.homeIds.includes(v.homeId)).slice(0, 8);
    const pickHtml = `<div class="card">${fam.length ? fam.map(p => `<label class="row" style="cursor:pointer">${UI.avatar(p)}<span class="row__main"><span class="row__title">${esc(p.name)}</span><span class="row__sub" style="display:block">${esc(p.name)}님의 휴대폰</span></span>
        <input type="checkbox" class="dm-check" data-action="lv.viewer" data-id="${p.id}" ${draft.viewers.includes(p.id) ? 'checked' : ''}></label>`).join('') : '<div class="empty">그룹에 다른 가족이 없어요</div>'}</div>`;
    const scopeHtml = `<div class="segmented"><button type="button" class="${draft.scope === 'incident' ? 'is-on' : ''}" data-action="lv.scope" data-v="incident">사고가 났을 때만</button><button type="button" class="${draft.scope === 'always' ? 'is-on' : ''}" data-action="lv.scope" data-v="always">항상</button></div>
      <label class="check" style="margin-top:12px"><input type="checkbox" class="dm-check" data-action="lv.pf" ${draft.privacyFirst ? 'checked' : ''}><span>처음에는 사람을 실루엣으로 가려서 보여 주기</span></label>`;
    return `${sub('실시간 영상 보기')}<div class="page page--tight">
      ${reqs.length ? `<div class="card card--pad" style="margin-bottom:16px">${reqs.map(r => { const p = Sel.person(r.from); return `<div style="display:flex;gap:12px;align-items:center">${UI.avatar(p)}<span style="flex:1"><b>${esc(p ? p.name : '가족')}님</b>이 실시간 보기 허용을 요청했어요<br><small class="muted">${esc(UI.dateTime(r.at))}</small></span></div>
        <div class="btn-pair" style="margin-top:12px"><button class="btn btn--ghost" data-action="lv.deny" data-id="${r.id}">거절</button><button class="btn btn--primary" data-action="lv.allow" data-id="${r.id}">허용</button></div>`; }).join('<hr class="hr">')}</div>` : ''}
      ${c && c.on ? `
        <div class="lv-on">${ic('video')}<div><b>실시간 보기를 허용하고 있어요</b><br><small>${c.viewers.length}명 · ${c.scope === 'always' ? '항상' : '사고가 났을 때만'} · ${esc(UI.dateTime(c.agreedAt))}부터</small></div></div>
        <div class="section"><div class="section__head"><h2 class="section__title">볼 수 있는 가족</h2></div>${pickHtml}</div>
        <div class="section"><div class="section__head"><h2 class="section__title">볼 수 있는 때</h2></div>${scopeHtml}</div>
        <button class="btn btn--primary btn--lg btn--block" style="margin-top:20px" data-action="lv.save">변경 저장</button>
        <div class="section"><div class="section__head"><h2 class="section__title">시청 기록</h2></div>
          <div class="card">${views.length ? views.map(v => { const p = Sel.person(v.viewerId); return `<div class="row">${UI.avatar(p)}<span class="row__main"><span class="row__title">${esc(p ? p.name : '가족')}님 · ${esc(v.deviceName)}</span>
            <span class="row__sub" style="display:block">${esc(UI.dateTime(v.at))} · ${v.live && now() - (v.seenAt || v.at) < 10000 ? '지금 보는 중' : `${Math.max(1, Math.round((v.secs || 0) / 60))}분`}</span></span></div>`; }).join('') : '<div class="empty">아직 본 가족이 없어요</div>'}</div></div>
        <button class="btn btn--danger-ghost btn--block" style="margin-top:22px" data-action="lv.off">실시간 보기 허용 끄기</button>`
      : `
        <div class="card card--pad"><ul class="lv-list">${CONSENT.map(([i, t]) => `<li>${ic(i)}<span>${esc(t)}</span></li>`).join('')}</ul></div>
        <div class="section"><div class="section__head"><h2 class="section__title">볼 수 있는 가족</h2></div>${pickHtml}</div>
        <div class="section"><div class="section__head"><h2 class="section__title">볼 수 있는 때</h2></div>${scopeHtml}</div>
        <label class="check" style="margin-top:22px"><input type="checkbox" class="dm-check" id="lv-agree" data-action="lv.agree" ${draft.agree ? 'checked' : ''}><span>위 내용을 확인했고, 내가 고른 가족이 집 카메라 화면을 실시간으로 보는 데 동의해요</span></label>
        <button class="btn btn--primary btn--lg btn--block" style="margin-top:16px" data-action="lv.start">허용하기</button>`}
    </div>`;
  }, { tab: 'settings', parent: '/settings' });
  const sub = t => UI.subHeader(t);
  on('liveview.settings', () => R.go('/settings/liveview'));
  on('lv.viewer', el => { const id = el.dataset.id; draft.viewers = el.checked ? Array.from(new Set(draft.viewers.concat(id))) : draft.viewers.filter(x => x !== id); });
  on('lv.scope', el => { draft.scope = el.dataset.v; redraw(); });
  on('lv.pf', el => { draft.privacyFirst = el.checked; });
  on('lv.agree', el => { draft.agree = el.checked; });
  on('lv.start', () => {
    if (!draft.agree) { toast('안내를 확인하고 동의에 체크해 주세요.'); return; }
    if (!draft.viewers.length) { toast('볼 수 있는 가족을 한 명 이상 골라 주세요.'); return; }
    db.consent[Sel.meId()] = { on: true, viewers: draft.viewers.slice(), scope: draft.scope, privacyFirst: draft.privacyFirst, agreedAt: now() };
    db.requests.forEach(r => { if (r.to === Sel.meId() && draft.viewers.includes(r.from)) r.answered = 'allow'; });
    save(); redraw(); toast('실시간 보기를 허용했어요', 'ok');
  });
  on('lv.save', () => {
    if (!draft.viewers.length) { toast('볼 수 있는 가족을 한 명 이상 골라 주세요. 아무도 없으면 허용을 꺼 주세요.'); return; }
    Object.assign(db.consent[Sel.meId()], { viewers: draft.viewers.slice(), scope: draft.scope, privacyFirst: draft.privacyFirst });
    save(); redraw(); toast('저장했어요', 'ok');
  });
  on('lv.off', async () => {
    const ok = await UI.confirm({ title: '실시간 보기 허용을 끌까요?', body: '끄면 지금 보고 있는 가족도 바로 볼 수 없게 돼요. 낙상 감지와 알림은 그대로예요.', ok: '끄기', cancel: '취소', danger: true });
    if (!ok) return;
    delete db.consent[Sel.meId()]; draft = null; save(); redraw(); toast('실시간 보기 허용을 껐어요');
  });
  const answer = (id, how) => {
    const r = db.requests.find(x => x.id === id); if (!r) return;
    r.answered = how;
    if (how === 'allow') {
      const me = Sel.meId();
      const c = db.consent[me] || { on: true, viewers: [], scope: 'incident', privacyFirst: true, agreedAt: now() };
      if (!c.viewers.includes(r.from)) c.viewers.push(r.from);
      db.consent[me] = c; draft = null;
    }
    save(); redraw();
    const p = Sel.person(r.from);
    toast(how === 'allow' ? `${p ? p.name : '가족'}님에게 실시간 보기를 허용했어요` : '요청을 거절했어요', how === 'allow' ? 'ok' : undefined);
  };
  on('lv.allow', el => answer(el.dataset.id, 'allow'));
  on('lv.deny', el => answer(el.dataset.id, 'deny'));

  /* 설정 목록의 한 줄 */
  function settingsRow(me) {
    const c = consentOf(me.id);
    const pending = db.requests.filter(r => r.to === me.id && !r.answered).length;
    const s = me.isTarget
      ? (c && c.on ? `허용 중 · ${c.viewers.length}명 · ${c.scope === 'always' ? '항상' : '사고가 났을 때만'}` : '꺼짐 · 허용한 가족만 집 카메라를 볼 수 있어요')
      : '가족이 허용하면 집 카메라를 볼 수 있어요';
    return `<button class="row" data-action="liveview.settings"><span class="det-dev__ic">${ic('video')}</span><span class="row__main"><span class="row__title">실시간 영상 보기${pending ? ` <span class="tag tag--stop">요청 ${pending}</span>` : ''}</span>
      <span class="row__sub" style="display:block">${esc(s)}</span></span>${ic('chevron-right', 'chev')}</button>`;
  }

  /* 시연 기기 상세 (실제 모드): 서버 기기가 아니므로 이 브라우저에서 이름 바꾸기·연결 해제만 */
  function deviceInfo(d) {
    const row = (k, v) => `<div class="kv__row"><span class="kv__k">${k}</span><span class="kv__v">${v}</span></div>`;
    return `<div class="kv" style="margin-bottom:14px">
      ${row('마지막 신호', '방금')}
      ${d.model ? row('기기', esc(d.model)) : ''}
      ${d.via ? row('연결', esc(d.via)) : ''}
      ${d.battery != null ? row('배터리', `${d.battery}% · 충전 중`) : ''}
      ${row('연결한 날', esc(UI.dateTime(d.createdAt)))}
    </div>`;
  }
  on('demo.remove', async el => {
    const ok = await UI.confirm({ title: '기기 연결을 해제할까요?', body: '해제하면 이 기기로는 더 이상 낙상을 감지하지 않아요.', ok: '해제', cancel: '취소', danger: true });
    if (ok) { removeDevice(el.dataset.id); closeSheet(); toast('기기 연결을 해제했어요'); }
  });

  FD.Demo = { scene, connect, addDevice, removeDevice, isDemo, myPhone, access, openLive, liveButton, incidentButton, watchingBanner, settingsRow, deviceInfo };
})();
