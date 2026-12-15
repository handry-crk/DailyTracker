/* CRK Daily Tracker — frontend (vanilla JS, mobile-first) */
(() => {
'use strict';
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtN = n => (n == null || n === '') ? '–' : Number(n).toLocaleString('id-ID');
const DAYS = ['Senin','Selasa','Rabu','Kamis','Jumat','Sabtu','Minggu'], DAYS_S = ['Sen','Sel','Rab','Kam','Jum','Sab','Min'];
const MON = ['Januari','Februari','Maret','April','Mei','Juni','Juli','Agustus','September','Oktober','November','Desember'], MON_S = ['Jan','Feb','Mar','Apr','Mei','Jun','Jul','Agu','Sep','Okt','Nov','Des'];
const pd = iso => { const [y,m,d] = iso.split('-').map(Number); return new Date(Date.UTC(y, m-1, d, 12)); };
const fmtID = (iso, short) => { if (!iso) return ''; const d = pd(iso); const w = (d.getUTCDay()+6)%7; return short ? `${DAYS_S[w]} ${d.getUTCDate()} ${MON_S[d.getUTCMonth()]}` : `${DAYS[w]}, ${d.getUTCDate()} ${MON[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };
const hhmm = ts => { if (!ts) return ''; const d = new Date(ts); return d.toLocaleTimeString('id-ID', {hour:'2-digit', minute:'2-digit', timeZone:'Asia/Jakarta'}).replace(':', '.'); };
const lines = t => String(t || '').split('\n').map(s => s.trim()).filter(Boolean);
const STATUS = {ontrack:'On track', delay:'Delay', blocked:'Blocked'};
const CAP = {longgar:'Longgar', pas:'Pas', padat:'Padat', overload:'Overload'};

const S = { token: localStorage.getItem('dt_token') || '', meta: null, state: null, date: null, rankDays: 30, mineDays: 30, editing: null, es: null, timer: null, cap: null, filter: '' };

// ---------------------------------------------------------------- api
async function api(path, opt = {}) {
  const h = {'Content-Type': 'application/json'};
  if (S.token) h.Authorization = 'Bearer ' + S.token;
  const r = await fetch('/api' + path, Object.assign({headers: h}, opt, opt.body && typeof opt.body !== 'string' ? {body: JSON.stringify(opt.body)} : {}));
  const ct = r.headers.get('content-type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) { const e = new Error((data && data.error) || ('Gagal (' + r.status + ')')); e.status = r.status; throw e; }
  return data;
}
function toast(msg, bad) { const t = $('#toast'); t.textContent = msg; t.className = 'toast' + (bad ? ' bad' : ''); clearTimeout(t._t); t._t = setTimeout(() => t.classList.add('hidden'), bad ? 5000 : 3000); }
function showErr(el, msg) { el.textContent = msg; el.classList.toggle('hidden', !msg); }

// ---------------------------------------------------------------- push notifications (Web Push, no third party)
const PUSH = { supported: 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window, reg: null, sub: null };
async function initSw() {
  if (!('serviceWorker' in navigator)) return;
  try { PUSH.reg = await navigator.serviceWorker.register('/sw.js', {scope: '/'}); PUSH.sub = await PUSH.reg.pushManager.getSubscription(); } catch (e) { PUSH.supported = false; }
}
function b64ToU8(b) { const s = (b + '='.repeat((4 - b.length % 4) % 4)).replace(/-/g, '+').replace(/_/g, '/'); const r = atob(s); return Uint8Array.from([...r].map(c => c.charCodeAt(0))); }
async function enablePush() {
  if (!PUSH.supported || !PUSH.reg) return toast('Browser ini tidak mendukung notifikasi. Di iPhone: Bagikan → Tambahkan ke Layar Utama, lalu buka dari ikon itu.', true);
  const perm = await Notification.requestPermission();
  if (perm !== 'granted') return toast('Izin notifikasi ditolak. Aktifkan lewat pengaturan situs di browser.', true);
  try {
    const {publicKey} = await api('/push/vapid');
    PUSH.sub = await PUSH.reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64ToU8(publicKey)});
    await api('/push/subscribe', {method:'POST', body:{subscription: PUSH.sub.toJSON()}});
    toast('Pengingat aktif di perangkat ini'); renderPushCards(); load();
  } catch (e) { toast('Gagal mengaktifkan: ' + e.message, true); }
}
async function disablePush() {
  try { if (PUSH.sub) { await api('/push/subscribe', {method:'DELETE', body:{endpoint: PUSH.sub.endpoint}}); await PUSH.sub.unsubscribe(); PUSH.sub = null; } toast('Pengingat dimatikan di perangkat ini'); renderPushCards(); load(); } catch (e) { toast(e.message, true); }
}
function renderPushCards() {
  const st = S.state; if (!st || isHr()) return;
  const ios = /iPhone|iPad/.test(navigator.userAgent) && !window.matchMedia('(display-mode: standalone)').matches && !navigator.standalone;
  const mine = (st.pushCounts || {})[A().id] || 0;
  let html = '';
  if (!isMember()) html = '';
  else if (PUSH.sub) html = `<span class="ico">🔔</span><div class="grow"><b>Pengingat HP aktif di perangkat ini</b><span class="tiny">Pengingat ${(st.settings.preReminderTime || '20:00').replace(':', '.')} bila belum mengisi, pengingat pagi, dan rekap untuk Leader — tanpa email/WA.</span></div><button class="btn sm ghost" id="pushTest" type="button">Kirim uji</button><button class="btn sm ghost" id="pushOff" type="button">Matikan</button>`;
  else if (!PUSH.supported || ios) html = `<span class="ico">📲</span><div class="grow"><b>Aktifkan pengingat di HP</b><span class="tiny">${ios ? 'iPhone: ketuk Bagikan → <b>Tambahkan ke Layar Utama</b>, buka app dari ikon itu, lalu tekan Aktifkan.' : 'Browser ini belum mendukung notifikasi; gunakan Chrome di Android atau tambahkan ke layar utama.'}</span></div>`;
  else html = `<span class="ico">🔕</span><div class="grow"><b>Pengingat HP belum aktif${mine ? ' di perangkat ini' : ''}</b><span class="tiny">Dapat pengingat ${(st.settings.preReminderTime || '20:00').replace(':', '.')} bila belum mengisi — gratis, tanpa nomor WA. ${mine ? 'Sudah aktif di ' + mine + ' perangkat lain.' : ''}</span></div><button class="btn sm" id="pushOn" type="button">Aktifkan pengingat</button>`;
  const card = (!isMember() || (!mustReport() && !priv())) ? '' : html;
  $('#pushCardForm').innerHTML = mustReport() ? card : ''; $('#pushCardStatus').innerHTML = priv() ? card : '';
  $$('#pushOn').forEach(b => b.onclick = enablePush); $$('#pushOff').forEach(b => b.onclick = disablePush);
  $$('#pushTest').forEach(b => b.onclick = async () => { try { await api('/push/test', {method:'POST'}); toast('Notifikasi uji dikirim'); } catch (e) { toast(e.message, true); } });
  // late banner on the form
  const filled = st.reports.some(r => r.memberId === A().id && r.date === st.today);
  const late = mustReport() && !filled && st.isWorkday && st.settings.preReminderTime && st.now >= st.settings.preReminderTime;
  $('#lateBanner').classList.toggle('hidden', !late);
  $('#lateBanner').textContent = late ? (st.now >= st.settings.deadline ? `Batas ${st.settings.deadline.replace(':', '.')} sudah lewat — laporan hari ini tetap bisa diisi hari ini, tetapi tercatat terlambat.` : `Belum mengisi laporan hari ini — batas ${st.settings.deadline.replace(':', '.')} WIB.`) : '';
}
// WA copy-paste texts (panel)
$$('[data-wa]').forEach(b => b.onclick = async () => { try { const t = await api('/texts'); const txt = t[b.dataset.wa]; $('#waText').value = txt; $('#waText').classList.remove('hidden'); $('#waActions').classList.remove('hidden'); $('#waOpen').href = 'https://wa.me/?text=' + encodeURIComponent(txt); $$('[data-wa]').forEach(x => x.classList.toggle('on', x === b)); } catch (e) { toast(e.message, true); } });
$('#waCopy').onclick = async () => { try { await navigator.clipboard.writeText($('#waText').value); toast('Tersalin — tempel ke grup WhatsApp'); } catch (e) { $('#waText').select(); document.execCommand('copy'); toast('Tersalin'); } };

// ---------------------------------------------------------------- login quotes
const QUOTES = [
  ['Brand yang kuat itu kayak cimol: kenyal di luar, konsisten di dalam.', 'Filsafat cimol'],
  ['Konten yang bagus tidak perlu kuah banyak — cukup pedas di poin pentingnya.', 'Dapur konten'],
  ['Engagement rendah? Mungkin captionnya kurang bojot.', 'Diagnosa tim socmed'],
  ['Laporan harian: 5 menit hari ini, 0 menit panik saat rekap bulanan.', 'Matematika sederhana'],
  ['Pelanggan tidak membeli cimol. Mereka membeli alasan untuk jajan jam 4 sore.', 'Insight jajan'],
  ['KPI itu bukan untuk ditakuti — ia cuma cimol yang belum digoreng.', 'KOL Lead, mungkin'],
  ['Brief yang jelas menghemat tiga revisi dan satu persahabatan.', 'Creative Production'],
  ['Kalau semua on track, cek lagi: mungkin ada yang belum lapor.', 'Hukum dashboard'],
  ['Marketing tanpa data itu seperti cimol tanpa bumbu: tetap bisa dimakan, tapi kenapa?', 'Analis dadakan'],
  ['Tren datang dan pergi. Yang tinggal adalah pelanggan yang ingat rasanya.', 'Brand strategist'],
  ['Satu posting viral tidak membangun brand. Tiga ratus posting konsisten, iya.', 'Kalender konten'],
  ['Blocker yang ditulis hari ini adalah meeting yang tidak perlu besok.', 'Hukum blocker'],
  ['Reach itu angka. Antrean di gerobak itu bukti.', 'Channel development'],
  ['Pelanggan setia itu dibuat dari janji kecil yang ditepati setiap hari.', 'CRM'],
  ['Promo bagus menjawab "kenapa sekarang", bukan cuma "berapa diskonnya".', 'Promo & Partnership'],
  ['Jawab chat dalam 5 menit, dapat review bintang lima; jawab besok, dapat cerita di grup.', 'Customer Service'],
  ['Iklan terbaik adalah bumbu: tidak terlihat, tapi semua nanya resepnya.', 'Advertiser'],
  ['Hari ini padat? Catat "Padat". Leader tidak bisa menata yang tidak ditulis.', 'Pengingat ramah'],
  ['Marketplace itu rak toko 24 jam; foto produknya adalah lampu etalasenya.', 'Marketplace'],
  ['Event sukses = 30% booth, 70% orang yang tersenyum di belakang booth.', 'Tim Event'],
];
function startQuotes() {
  const el = $('#quoteText'), tag = $('#quoteTag'); if (!el) return;
  let i = Math.floor(Math.random() * QUOTES.length);
  const show = () => { el.classList.remove('out'); el.textContent = QUOTES[i][0]; tag.textContent = '— ' + QUOTES[i][1]; };
  show();
  clearInterval(S.quoteTimer);
  S.quoteTimer = setInterval(() => { el.classList.add('out'); setTimeout(() => { i = (i + 1) % QUOTES.length; show(); }, 350); }, 7000);
}

// ---------------------------------------------------------------- mobile stacked tables
// Marks a table so CSS can render each row as a card on phones: header texts become data-labels.
function stackify(tbl, opts = {}) {
  if (!tbl) return; tbl.classList.add('stack');
  const rows = Array.from(tbl.rows); if (!rows.length) return;
  const head = Array.from(rows[0].cells).map(c => c.textContent.trim());
  rows[0].classList.add('hdr');
  const hdr = opts.header != null ? opts.header : 0;
  rows.slice(1).forEach(tr => Array.from(tr.cells).forEach((td, i) => {
    td.setAttribute('data-label', head[i] || '');
    if (i === hdr && opts.first !== 'label') td.classList.add('nolabel');
    if ((opts.full || []).includes(i)) td.classList.add('full');
    if ((opts.half || []).includes(i)) td.classList.add('half');
  }));
}
function stackAll() { $$('#attention table').forEach(t => stackify(t, {full: [1]})); $$('#ranking table').forEach(t => stackify(t, {header: 1, half: [4, 5, 6, 7]})); $$('#wlaSummary table').forEach(t => stackify(t, {full: [4]})); stackify($('#memberTable')); }

// ---------------------------------------------------------------- boot
async function boot() {
  initSw();
  S.meta = await api('/meta');
  $('#appName').textContent = S.meta.appName || 'Daily Tracker';
  fillLogin();
  if (S.token) {
    try { await load(); showApp(); connect(); return; } catch (e) { if (e.status === 401) { S.token = ''; localStorage.removeItem('dt_token'); } else { toast(e.message, true); } }
  }
  showLogin();
}
function showLogin() { startQuotes(); if (S.meta) $('#hdrDate').textContent = fmtID(S.meta.today); $('#live').classList.add('hidden'); $('#viewLogin').classList.remove('hidden'); $('#viewApp').classList.add('hidden'); $('#userBox').classList.add('hidden'); $('#fab').classList.add('hidden'); }
function showApp() { clearInterval(S.quoteTimer); $('#live').classList.remove('hidden'); $('#viewLogin').classList.add('hidden'); $('#viewApp').classList.remove('hidden'); }

function fillLogin() {
  const sel = $('#loginMember'); sel.innerHTML = '<option value="">Pilih nama…</option>' + S.meta.members.map(m => `<option value="${esc(m.id)}" data-np="${m.needsPin ? 1 : 0}">${esc(m.name)} — ${esc(m.role)}</option>`).join('');
  $('#regRole').innerHTML = S.meta.roles.map(r => `<option>${esc(r)}</option>`).join('');
  sel.onchange = () => { const np = sel.selectedOptions[0] && sel.selectedOptions[0].dataset.np === '1'; $('#loginPinHint').textContent = np ? 'PIN belum dibuat/direset — PIN yang Anda ketik sekarang menjadi PIN baru Anda' : '4–6 digit'; };
}
$('#tabLogin').onclick = () => { $('#tabLogin').classList.add('on'); $('#tabReg').classList.remove('on'); $('#formLogin').classList.remove('hidden'); $('#formReg').classList.add('hidden'); };
$('#tabReg').onclick = () => { $('#tabReg').classList.add('on'); $('#tabLogin').classList.remove('on'); $('#formReg').classList.remove('hidden'); $('#formLogin').classList.add('hidden'); };
$('#btnPanelPin').onclick = () => { $('#formPanel').classList.toggle('hidden'); $('#formHr').classList.add('hidden'); };
$('#btnHrPin').onclick = () => { $('#formHr').classList.toggle('hidden'); $('#formPanel').classList.add('hidden'); };
$('#formHr').onsubmit = async e => { e.preventDefault(); showErr($('#hrErr'), ''); try { const r = await api('/auth/hr-login', {method:'POST', body:{pin: $('#hrPin').value}}); await afterAuth(r.token); } catch (err) { showErr($('#hrErr'), err.message); } };

async function afterAuth(token) { S.token = token; localStorage.setItem('dt_token', token); await load(); showApp(); connect(); window.scrollTo(0, 0); }
$('#formLogin').onsubmit = async e => { e.preventDefault(); showErr($('#loginErr'), ''); try { const r = await api('/auth/login', {method:'POST', body:{memberId: $('#loginMember').value, pin: $('#loginPin').value}}); if (r.pinCreated) toast('PIN baru tersimpan. Selamat datang!'); await afterAuth(r.token); } catch (err) { showErr($('#loginErr'), err.message); } };
$('#formReg').onsubmit = async e => { e.preventDefault(); showErr($('#regErr'), ''); try { const r = await api('/auth/register', {method:'POST', body:{name: $('#regName').value, role: $('#regRole').value, email: $('#regEmail').value, pin: $('#regPin').value}}); await afterAuth(r.token); toast('Pendaftaran berhasil'); } catch (err) { showErr($('#regErr'), err.message); } };
$('#formPanel').onsubmit = async e => { e.preventDefault(); showErr($('#panelErr'), ''); try { const r = await api('/auth/panel-login', {method:'POST', body:{pin: $('#panelPin').value}}); await afterAuth(r.token); } catch (err) { showErr($('#panelErr'), err.message); } };
$('#btnView').onclick = async () => { const r = await api('/auth/view', {method:'POST'}); await afterAuth(r.token); };
$('#btnLogout').onclick = () => { S.token = ''; localStorage.removeItem('dt_token'); if (S.es) S.es.close(); location.reload(); };

// ---------------------------------------------------------------- realtime
function connect() {
  if (S.es) S.es.close();
  try {
    S.es = new EventSource('/api/events');
    S.es.onopen = () => setLive(true);
    S.es.addEventListener('changed', () => refresh());
    S.es.onerror = () => setLive(false);
  } catch (e) { setLive(false); }
  clearInterval(S.timer);
  S.timer = setInterval(() => { if (!document.hidden) refresh(); }, 60000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
}
function setLive(on) { const l = $('#live'); l.classList.toggle('off', !on); $('#liveTxt').textContent = on ? 'LIVE ' + new Date().toLocaleTimeString('id-ID', {hour:'2-digit', minute:'2-digit'}).replace(':', '.') : 'offline'; }
let loading = false;
async function refresh() { if (loading) return; loading = true; try { await load(); setLive(true); } catch (e) { if (e.status === 401) { localStorage.removeItem('dt_token'); location.reload(); } } finally { loading = false; } }

// ---------------------------------------------------------------- load + render
async function load() {
  const st = await api('/state' + (S.date && S.date !== (S.state && S.state.today) ? '?date=' + S.date : ''));
  S.state = st; if (!S.date) S.date = st.today;
  render();
}
const A = () => S.state.actor;
const priv = () => ['leader','manager','panel'].includes(A().kind);
const isMember = () => ['member','leader','manager'].includes(A().kind);
const isHr = () => A().kind === 'hr';
const wlaReader = () => priv() || isHr();
const me = () => S.state.team.find(m => m.id === A().id);
const mustReport = () => isMember() && me() && me().mustReport;

function render() {
  const st = S.state, a = A();
  $('#hdrDate').textContent = window.innerWidth < 720 ? fmtID(st.today, true) : fmtID(st.today) + ' (hari ini)';
  $('#hdrDeadline').textContent = st.settings.deadline.replace(':', '.');
  $('#appName').textContent = st.settings.appName || 'Daily Tracker';
  $('#userBox').classList.remove('hidden');
  $('#userName').textContent = a.name || 'Pengunjung';
  $('#userRole').textContent = a.role || (a.kind === 'panel' ? 'PIN panel' : 'Lihat saja');
  const sections = $('#sections');
  sections.className = 'sections ' + (priv() ? 'role-lead' : 'role-member');
  const show = (id, on) => $('#' + id).classList.toggle('hidden', !on);
  if (isHr()) { ['sec-form','sec-status','sec-blockers','sec-mine','sec-team','sec-grid','sec-trends','sec-ranking','sec-workload','sec-panel','sec-welcome'].forEach(id => $('#' + id).classList.add('hidden')); $('#sec-wla').classList.remove('hidden'); $('#sec-guide').classList.remove('hidden'); $('#userRole').textContent = 'HR · hanya WLA'; }
  show('sec-form', mustReport());
  show('sec-mine', mustReport());
  show('sec-panel', priv());
  show('sec-direksi', dkCan());
  show('sec-workload', priv() || mustReport());
  show('sec-wla', wlaReader() || mustReport());
  const mineToday = st.reports.find(r => r.memberId === a.id && r.date === st.today);
  const recent = mustReport() && !st.grid.rows.some(r => r.memberId === a.id && r.cells.includes('filled'));
  show('sec-welcome', recent && !localStorage.getItem('dt_welcome_' + a.id));
  renderNav();
  if (!S.section) S.section = (location.hash.startsWith('#sec-') ? location.hash.slice(1) : '') || localStorage.getItem('dt_section_' + (a.id || a.kind)) || '';
  if (location.hash.startsWith('#sec-')) history.replaceState(null, '', location.pathname);
  showSection(S.section || (isHr() ? 'sec-wla' : priv() ? 'sec-status' : mustReport() ? 'sec-form' : 'sec-status'));
  renderForm(); renderStatus(); renderBlockers(); renderTeam(); renderGrid(); renderTrends(); if (!isHr()) renderRanking(); renderWorkload();
  if (mustReport()) loadMine();
  if (priv()) renderPanel();
  renderWla(); renderSelfAlert(); renderNews(); if (priv()) renderAnn(); renderPushCards(); renderLeaveRequests(); stackAll();
}
// ----- Report Direksi (menu standar crkgroup.app): dimuat saat dibuka, tidak ikut refresh otomatis supaya catatan yang sedang diketik tidak hilang
const DK = { month: null, idx: 0, all: false, d: null };
const dkCan = () => ['manager','panel'].includes(A().kind);
const dkShift = (m, n) => { const d = new Date(Date.UTC(+m.slice(0, 4), +m.slice(5) - 1 + n, 1)); return d.toISOString().slice(0, 7); };
const dkLabel = m => MON[+m.slice(5) - 1] + ' ' + m.slice(0, 4);
const dkNum = (v, d = 1) => Number(v).toLocaleString('id-ID', {maximumFractionDigits: d});
const dkVal = (m, x) => { const v = x === undefined ? m.value : x; return v == null ? '–' : m.unit === '%' ? dkNum(v) + '%' : dkNum(v, 0); };
function dkSub(m, prevLabel) {
  if (m.value == null) return `<span class="tiny muted">${m.agg === 'last' && !DK.d.isCurrent ? 'Hanya untuk bulan berjalan' : 'Belum ada data'}</span>`;
  if (m.agg === 'last' && m.prev == null) return `<span class="tiny muted">Posisi saat ini</span>`;
  if (m.prev == null) return `<span class="tiny muted">${prevLabel}: belum ada data</span>`;
  if (m.partial || m.unit !== '%') return `<span class="tiny muted">${prevLabel}: ${dkVal(m, m.prev)}${m.partial ? ' (sebulan penuh)' : ''}</span>`;
  const diff = m.value - m.prev;
  if (Math.abs(diff) < 0.05) return `<span class="tiny muted">Sama dengan ${prevLabel}</span>`;
  return `<span class="tiny b" style="color:var(--${diff > 0 ? 'ok' : 'brand'})">${diff > 0 ? '▲ Naik' : '▼ Turun'} ${dkNum(Math.abs(diff))} poin <span class="muted" style="font-weight:500">vs ${prevLabel} (${dkVal(m, m.prev)})</span></span>`;
}
const dkSlide = (n, kicker, ttl, body) => `<div class="dk-slide${DK.all || DK.idx === n - 1 ? ' on' : ''}" data-slide="${n}"><div class="dk-head"><div><div class="dk-kick">${kicker}</div><h3>${ttl}</h3></div><span class="tiny muted">${n} / 6</span></div>${body}</div>`;
async function dkLoad() {
  if (!DK.month) DK.month = S.state.today.slice(0, 7);
  let d; try { d = DK.d = await api('/direksi/report?month=' + DK.month); } catch (e) { $('#dkRoot').innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  const M = Object.fromEntries(d.metrics.map(m => [m.key, m])), prevLabel = dkLabel(d.prevMonth);
  const big = k => { const m = M[k]; return `<div class="dk-big"><div class="k">${esc(m.label)}</div><div class="v${m.better === 'down' && m.value > 0 && m.agg === 'last' ? ' bad' : ''}">${dkVal(m)}</div>${dkSub(m, prevLabel)}</div>`; };
  const maxD = Math.max(1, ...d.days.map(x => x.reports));
  const trend = d.days.length ? `<div class="dk-bars" role="img" aria-label="Laporan terisi per hari">${d.days.map(x => `<div title="${fmtID(x.date, true)}: ${x.reports} laporan"><i style="height:${x.reports ? Math.max(3, Math.round(x.reports / maxD * 100)) : 0}%"></i></div>`).join('')}</div>
    <div class="dk-axis"><span>${fmtID(d.days[0].date, true)}</span><span>${fmtID(d.days[d.days.length - 1].date, true)}</span></div>
    <p class="small muted" style="margin:10px 0 0">Jumlah laporan harian yang terisi per tanggal. Hari tanpa batang: tidak ada laporan (akhir pekan, libur, atau tidak ada yang mengisi). Tertinggi ${maxD} laporan dalam sehari dari ${dkVal(M.members)} anggota wajib lapor.</p>` : `<p class="muted small">Belum ada hari yang dinilai di bulan ini.</p>`;
  const pcell = v => `<td class="r${v < 60 ? ' bad' : ''}">${dkNum(v)}%</td>`;
  const members = d.members.length ? `<div class="scroll"><table class="tbl dk-tbl"><tr><th>Nama</th><th class="dk-sm">Job function</th><th class="r">Terisi</th><th class="r">Kepatuhan</th><th class="r dk-sm">Tepat waktu</th><th class="r">Terlewat</th></tr>${d.members.map(r => `<tr><td><b>${esc(r.name)}</b><div class="tiny muted dk-mo">${esc(r.role)}</div></td><td class="dk-sm">${esc(r.role)}</td><td class="r">${r.filled} / ${r.due}</td>${pcell(r.pct)}<td class="r dk-sm">${dkNum(r.onTimePct)}%</td><td class="r">${r.missed}</td></tr>`).join('')}</table></div><p class="tiny muted" style="margin:8px 0 0">Diurutkan dari kepatuhan terendah. Merah: di bawah 60%. Hari cuti dan hari sebelum bergabung tidak dihitung.</p>` : `<p class="muted small">Belum ada anggota dengan hari wajib lapor di bulan ini.</p>`;
  const roles = d.roles.length ? d.roles.map(g => `<div class="dk-row"><span><b>${esc(g.role)}</b> <span class="muted tiny">${g.members} orang · ${g.filled} / ${g.due}</span></span><div class="dk-track"><i style="width:${g.pct}%;background:var(--${g.pct < 60 ? 'brand' : 'ok'})"></i></div><b class="${g.pct < 60 ? 'bad' : ''}">${dkNum(g.pct)}%</b></div>`).join('') : `<p class="muted small">Belum ada data.</p>`;
  const att = d.attention.length ? `<ul class="dk-att">${d.attention.map(a => `<li class="${a.level}"><div><b>${esc(a.title)}</b><span class="tiny muted">${a.level === 'bad' ? 'Perlu tindakan' : 'Perlu dicek'}</span></div>${esc(a.detail)}</li>`).join('')}</ul>${d.needCount > d.attention.length ? `<p class="tiny muted" style="margin:8px 0 0">Ditampilkan ${d.attention.length} dari ${d.needCount} anggota; daftar lengkap ada di menu Hari ini.</p>` : ''}` : `<p class="small">${d.isCurrent ? 'Tidak ada anggota yang perlu perhatian saat ini.' : 'Daftar ini hanya tersedia untuk bulan berjalan.'}</p>`;
  const note = (k, label, hint) => `<label class="f">${label}<textarea id="note-${k}" class="dk-noprint" maxlength="4000" rows="6" placeholder="${hint}">${esc(d.notes[k] || '')}</textarea><div class="dk-print">${esc(d.notes[k] || '–')}</div></label>`;
  $('#dkBar').innerHTML = `<span class="dk-pill"><button type="button" data-dk="month" data-n="-1" aria-label="Bulan sebelumnya">‹</button><b>${dkLabel(d.month)}</b><button type="button" data-dk="month" data-n="1" aria-label="Bulan berikutnya">›</button></span>
    <span class="dk-pill"><button type="button" data-dk="go" data-n="-1" aria-label="Slide sebelumnya">‹</button><span class="tiny" id="dkPos"></span><button type="button" data-dk="go" data-n="1" aria-label="Slide berikutnya">›</button></span>
    <button type="button" class="btn sec" data-dk="all">${DK.all ? 'Mode slide' : 'Lihat semua'}</button><button type="button" class="btn sec dk-wide" data-dk="full">Layar penuh</button><button type="button" class="btn" data-dk="print">Cetak / PDF</button>`;
  $('#dkRoot').innerHTML =
    dkSlide(1, 'CRK Group · Daily Tracker', 'Ringkasan Periode', `<p class="dk-tags"><span>Periode: ${dkLabel(d.month)}</span><span>Pembanding: ${prevLabel}</span><span>Data per ${d.today.split('-').reverse().join('/')}</span>${d.isCurrent ? '<span>Bulan berjalan</span>' : ''}</p>
      <div class="dk-tiles" id="direksi-tiles">${['reportPct', 'onTimePct', 'reportsFilled', 'reportsMissed', 'needAttention', 'openBlockers'].map(big).join('')}</div>
      <p class="small muted" style="margin:12px 0 0">Kepatuhan = laporan terisi dibanding hari wajib lapor seluruh tim (${dkVal(M.members)} anggota). Laporan berstatus delay atau blocked: <b style="color:var(--ink)">${dkVal(M.delayBlocked)}</b>.</p>`) +
    dkSlide(2, 'Tren', 'Laporan Terisi per Hari', trend) +
    dkSlide(3, 'Rincian', 'Kepatuhan per Anggota', members) +
    dkSlide(4, 'Rincian', 'Kepatuhan per Job Function', roles) +
    dkSlide(5, 'Tindak lanjut', 'Perlu Perhatian', att) +
    dkSlide(6, 'Penutup', 'Catatan & Keputusan Meeting', `<div class="dk-notes">${note('highlights', 'Sorotan', 'Hal utama yang disampaikan ke direksi')}${note('issues', 'Kendala', 'Hambatan dan support yang dibutuhkan')}${note('decisions', 'Keputusan', 'Keputusan direksi, pemilik, dan tenggat')}</div>
      <div class="dk-foot"><span class="tiny muted">${d.notes.updatedAt ? 'Terakhir disimpan ' + new Date(d.notes.updatedAt).toLocaleString('id-ID', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}) + ' oleh ' + esc(d.notes.updatedBy) + '.' : 'Belum ada catatan untuk bulan ini.'}</span><button type="button" class="btn dk-noprint" data-dk="save">Simpan catatan</button></div>`);
  $('#dkDots').innerHTML = [0, 1, 2, 3, 4, 5].map(i => `<button type="button" data-dk="dot" data-i="${i}" aria-label="Slide ${i + 1}"></button>`).join('');
  dkShow();
}
function dkShow() {
  $$('.dk-slide').forEach(el => el.classList.toggle('on', DK.all || +el.dataset.slide === DK.idx + 1));
  $$('#dkDots button').forEach((b, i) => b.classList.toggle('on', i === DK.idx)); $('#dkDots').classList.toggle('hidden', DK.all);
  const p = $('#dkPos'); if (p) p.textContent = DK.all ? 'semua' : (DK.idx + 1) + ' / 6';
  const g = $$('[data-dk="go"]'); if (g.length) { g[0].disabled = DK.all || DK.idx === 0; g[1].disabled = DK.all || DK.idx === 5; }
}
document.addEventListener('click', async e => {
  const el = e.target.closest('[data-dk]'); if (!el) return;
  const k = el.dataset.dk;
  if (k === 'month') { DK.month = dkShift(DK.month, +el.dataset.n); DK.idx = 0; await dkLoad(); }
  else if (k === 'go') { DK.idx = Math.max(0, Math.min(5, DK.idx + (+el.dataset.n))); dkShow(); }
  else if (k === 'dot') { DK.idx = +el.dataset.i; dkShow(); }
  else if (k === 'all') { DK.all = !DK.all; el.textContent = DK.all ? 'Mode slide' : 'Lihat semua'; dkShow(); }
  else if (k === 'full') { try { document.fullscreenElement ? document.exitFullscreen() : $('#sec-direksi').requestFullscreen(); } catch (_) { toast('Browser ini tidak mendukung layar penuh', true); } }
  else if (k === 'print') { document.body.classList.add('dk-printing'); window.print(); }
  else if (k === 'save') { try { await api('/direksi/notes?month=' + DK.month, {method: 'PUT', body: {highlights: $('#note-highlights').value, issues: $('#note-issues').value, decisions: $('#note-decisions').value}}); toast('Catatan meeting tersimpan'); await dkLoad(); } catch (err) { toast(err.message, true); } }
});
window.addEventListener('afterprint', () => document.body.classList.remove('dk-printing'));
document.addEventListener('keydown', e => {
  if (!S.state || S.section !== 'sec-direksi' || DK.all || ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;
  const n = ['ArrowRight', 'PageDown'].includes(e.key) ? 1 : ['ArrowLeft', 'PageUp'].includes(e.key) ? -1 : 0;
  if (n) { e.preventDefault(); DK.idx = Math.max(0, Math.min(5, DK.idx + n)); dkShow(); }
});
const NAV_ITEMS = [['sec-form','Isi laporan'],['sec-status','Hari ini'],['sec-blockers','Blocker'],['sec-mine','Laporan saya'],['sec-team','Tim'],['sec-grid','7 hari'],['sec-trends','Tren'],['sec-ranking','Peringkat'],['sec-workload','Beban kerja'],['sec-direksi','Report Direksi'],['sec-wla','WLA HR'],['sec-guide','Panduan'],['sec-panel','Panel']];
const available = id => !$('#' + id).classList.contains('hidden');
function renderNav() {
  $('#nav').innerHTML = NAV_ITEMS.filter(([id]) => available(id)).map(([id, t]) => `<button type="button" data-id="${id}" class="${id === S.section ? 'on' : ''}">${t}</button>`).join('');
  $$('#nav button').forEach(b => b.onclick = () => showSection(b.dataset.id, true));
}
// one section at a time: switch only via the header nav (no scroll-spy)
function showSection(id, scrollTop) {
  if (!available(id)) id = (isHr() ? 'sec-wla' : priv() ? 'sec-status' : mustReport() ? 'sec-form' : 'sec-status');
  S.section = id; localStorage.setItem('dt_section_' + (A().id || A().kind), id);
  try { if (window.CRKNotif) window.CRKNotif.view('/' + id); } catch (e) { /* log aktivitas opsional */ }
  $$('.sections > .sec').forEach(el => el.classList.toggle('off', el.id !== id && !(id === 'sec-form' && el.id === 'sec-welcome')));
  $$('#nav button').forEach(b => b.classList.toggle('on', b.dataset.id === id));
  if (scrollTop) window.scrollTo({top: 0, behavior: 'smooth'});
  if (id === 'sec-guide') { if (isHr()) openGuideTab('wla'); const on = $('#guideTabs button.on'); if (on && on.dataset.tab === 'mulai') animateSteps(); }
  if (id === 'sec-direksi' && !DK.d) dkLoad();
  updateFab();
}
function updateFab() { const st = S.state; if (!st) return; const filled = st.reports.some(r => r.memberId === A().id && r.date === st.today); $('#fab').classList.toggle('hidden', !(mustReport() && st.isWorkday && !filled && !S.editing && S.section !== 'sec-form' && window.innerWidth < 720)); }
$('#btnWelcomeClose').onclick = () => { localStorage.setItem('dt_welcome_' + A().id, '1'); $('#sec-welcome').classList.add('hidden'); };

// ----- form
function renderForm() {
  if (!mustReport()) return;
  const st = S.state, m = me();
  const editing = S.editing;
  const date = editing ? editing.date : st.today;
  $('#formTitle').firstChild.textContent = editing ? `Edit laporan ${fmtID(date)} ` : 'Isi laporan hari ini ';
  $('#formDate').textContent = editing ? '' : fmtID(st.today);
  $('#fSubmit').textContent = editing ? 'Simpan perbaikan' : (st.reports.some(r => r.memberId === m.id && r.date === st.today) ? 'Perbarui laporan hari ini' : 'Kirim laporan');
  $('#fCancel').classList.toggle('hidden', !editing);
  const kp = st.myKpis || [];
  $('#fKpiWrap').classList.toggle('hidden', !kp.length);
  if ($('#fKpis').dataset.role !== m.role) {
    $('#fKpis').innerHTML = kp.map(k => `<label class="f">${esc(k.label)}<input type="text" inputmode="numeric" data-kpi="${esc(k.key)}" placeholder="–"></label>`).join('');
    $('#fKpis').dataset.role = m.role;
  }
  const progs = st.settings.programs || [];
  $('#fProgramWrap').classList.toggle('hidden', !progs.length);
  $('#fProgram').innerHTML = '<option value="">—</option>' + progs.map(p => `<option>${esc(p)}</option>`).join('');
  if (!editing && !$('#formReport').dataset.dirty) {
    const mine = st.reports.find(r => r.memberId === m.id && r.date === st.today);
    if (mine) fillForm(mine); else $('#fCode').value = (st.nextCode || '') + ' (berikutnya)';
  }
}
function fillForm(r) {
  $('#fStatus').value = r.status; $('#fActivity').value = r.activity || ''; $('#fMetrics').value = r.metrics || ''; $('#fBlocker').value = r.blocker || ''; $('#fTomorrow').value = r.tomorrow || '';
  $('#fHours').value = r.hours == null ? '' : r.hours; $('#fProgram').value = r.program || ''; $('#fCode').value = r.code || '';
  $$('#fKpis input').forEach(i => { const v = (r.kpi || {})[i.dataset.kpi]; i.value = v == null ? '' : fmtN(v); });
  setCap(r.capacity || null);
}
function setCap(v) { S.cap = v; $$('#fCaps button').forEach(b => b.classList.toggle('on', b.dataset.v === v)); }
$$('#fCaps button').forEach(b => b.onclick = () => setCap(S.cap === b.dataset.v ? null : b.dataset.v));
$('#formReport').addEventListener('input', () => { $('#formReport').dataset.dirty = '1'; });
$('#formReport').onsubmit = async e => {
  e.preventDefault(); showErr($('#fErr'), '');
  const kpi = {}; $$('#fKpis input').forEach(i => kpi[i.dataset.kpi] = i.value);
  const body = { date: S.editing ? S.editing.date : S.state.today, status: $('#fStatus').value, activity: $('#fActivity').value, kpi, metrics: $('#fMetrics').value, blocker: $('#fBlocker').value, tomorrow: $('#fTomorrow').value, capacity: S.cap, hours: $('#fHours').value, program: $('#fProgram').value };
  $('#fSubmit').disabled = true;
  try {
    const r = await api('/reports', {method:'POST', body});
    toast((r.edited ? 'Perbaikan tersimpan · ' : 'Laporan terkirim · ') + r.report.code);
    delete $('#formReport').dataset.dirty; S.editing = null; await load();
  } catch (err) { showErr($('#fErr'), err.message); } finally { $('#fSubmit').disabled = false; }
};
$('#fCancel').onclick = () => { S.editing = null; delete $('#formReport').dataset.dirty; $('#formReport').reset(); setCap(null); render(); };
function startEdit(r) { S.editing = {date: r.date}; delete $('#formReport').dataset.dirty; showSection('sec-form', true); renderForm(); fillForm(r); }
$('#fab').onclick = () => showSection('sec-form', true);

// ----- status
function renderStatus() {
  const st = S.state, s = st.status;
  $('#statusDate').textContent = fmtID(st.today);
  const visitor = !isMember() && !priv();
  if (!st.isWorkday) {
    $('#statusTiles').innerHTML = `<div class="tile" style="grid-column:1/-1"><div class="n" style="font-size:1.2rem">Bukan hari kerja</div><div class="l">${fmtID(st.today)}</div><div class="s">Tidak ada laporan yang ditagih hari ini. ${s.filled ? s.filled + ' anggota tetap mengisi.' : ''}</div></div>`;
    $('#statusChips').innerHTML = s.filledMembers.length ? `<div class="chips">${s.filledMembers.map(m => `<span class="chip ok">${esc(m.name)}</span>`).join('')}</div>` : '';
    $('#statusLine').textContent = ''; renderAttention(); return;
  }
  const alarm = st.settings.preReminderTime ? st.now >= st.settings.preReminderTime : st.now >= st.settings.deadline;
  const tiles = [
    [s.filled, 'Sudah mengisi', `dari ${s.total} anggota wajib lapor`, 'ok'],
    [s.missing, 'Belum mengisi', s.missing ? (alarm ? 'kejar sebelum batas' : 'batas ' + st.settings.deadline.replace(':', '.') + ' WIB') : 'semua sudah 🎉', s.missing ? (alarm ? 'warn' : '') : 'ok'],
    [s.ontrack, 'On track', '', 'ok'],
    [s.delayBlocked, 'Delay / Blocked', s.delayBlocked ? 'perlu perhatian Leader' : '', s.delayBlocked ? 'warn' : '']];
  $('#statusTiles').innerHTML = tiles.map(([n, l, sub, cls]) => `<div class="tile ${cls}"><div class="n">${n}</div><div class="l">${l}</div><div class="s">${esc(sub)}</div></div>`).join('');
  $('#statusChips').innerHTML = visitor ? '<p class="small muted">Masuk untuk melihat nama anggota.</p>' : `<div class="chips">${s.missingMembers.map(m => `<span class="chip ${alarm ? 'bad' : ''}">${esc(m.name)}</span>`).join('')}${s.onLeave.map(m => `<span class="chip lv">${esc(m.name)} · cuti</span>`).join('')}${s.filledMembers.map(m => `<span class="chip ok">${esc(m.name)}</span>`).join('')}</div>`;
  const pct = s.total ? Math.round(100 * s.filled / s.total) : 0;
  renderAttention();
  $('#statusLine').textContent = s.total ? `${pct}% tim sudah melapor hari ini${st.now >= st.settings.deadline ? ' — batas waktu sudah lewat' : ' — batas ' + st.settings.deadline.replace(':', '.') + ' WIB'}.` : 'Belum ada anggota wajib lapor.';
}

function ago(ts) { if (!ts) return 'belum pernah (sistem baru)'; const d = Math.round((Date.now() - new Date(ts)) / 864e5); if (d <= 0) return 'hari ini'; if (d === 1) return 'kemarin'; return d + ' hari lalu'; }
function renderAttention() {
  const el = $('#attention'); const att = S.state.attention;
  if (!priv() || !att) { el.classList.add('hidden'); return; }
  el.classList.remove('hidden');
  const p = att.params;
  if (!att.rows.length) { el.innerHTML = `<div class="note">✅ Tidak ada anggota yang perlu perhatian (ambang: &lt; ${p.lowPct}% terisi, ${p.missStreak} hari berturut tidak lapor, tidak buka app ≥ ${p.inactiveDays} hari).</div>`; return; }
  el.innerHTML = `<h3 class="small b" style="margin:0 0 6px">🚩 Perlu perhatian <span class="muted" style="font-weight:500">— ${att.rows.length} anggota · peringatan otomatis ke Leader &amp; Manager setiap hari kerja</span></h3><div class="scroll"><table class="tbl"><tr><th>Nama</th><th>Alasan</th><th>7 hari</th><th>30 hari</th><th>Terakhir aktif</th><th>Pengingat HP</th><th></th></tr>${att.rows.map(r => `<tr><td><b>${esc(r.name)}</b><div class="tiny muted">${esc(r.role)}</div></td><td class="small">${r.reasons.map(x => `<div>• ${esc(x)}</div>`).join('')}</td><td>${r.pct7 == null ? '–' : r.pct7 + '%'}</td><td>${r.pct30 == null ? '–' : r.pct30 + '%'}</td><td class="small">${ago(r.lastSeenAt)}</td><td>${r.push ? '🔔' : '🔕'}</td><td><button class="btn sm ghost" data-window="${esc(r.memberId)}" type="button">3 hari</button></td></tr>`).join('')}</table></div>`;
  $$('#attention table').forEach(t => stackify(t, {full: [1]}));
}

// ----- blockers
function renderBlockers() {
  const st = S.state, names = Object.fromEntries(st.team.map(m => [m.id, m.name]));
  const open = st.blockersOpen || [];
  $('#blockerCount').textContent = open.length ? `${open.length} tiket` : '';
  const age = b => Math.round((pd(st.today) - pd(b.openedDate)) / 864e5);
  $('#blockerList').innerHTML = open.length ? open.map(b => { const d = age(b), old = d >= 3; const can = priv() || b.memberId === A().id;
    return `<div class="blk ${old ? 'old' : ''}"><div class="row spread"><b>${esc(names[b.memberId] || b.memberId)}</b><span class="age ${old ? 'old' : ''}">${d} hari</span></div><div>${esc(b.text)}</div><div class="row" style="margin-top:6px"><span class="tiny muted">sejak ${fmtID(b.openedDate, true)}</span>${can ? `<button class="btn sm sec" data-resolve="${b.id}" type="button">Selesai</button>` : ''}</div></div>`; }).join('')
    : (isMember() || priv() ? '<p class="muted small">Tidak ada blocker terbuka 👍</p>' : '<p class="muted small">Masuk untuk melihat blocker.</p>');
  $$('[data-resolve]').forEach(b => b.onclick = async () => { const note = prompt('Catatan penyelesaian (opsional):') ?? null; if (note === null) return; try { await api(`/blockers/${b.dataset.resolve}/resolve`, {method:'POST', body:{note}}); toast('Blocker ditandai selesai'); load(); } catch (e) { toast(e.message, true); } });
  const done = st.blockersDone || [];
  $('#blockerDoneWrap').classList.toggle('hidden', !done.length);
  $('#blockerDone').innerHTML = done.map(b => `<div class="blk" style="border-left-color:var(--ok)"><div class="row spread"><b>${esc(names[b.memberId] || '')}</b><span class="tiny muted">selesai ${esc((b.resolvedAt || '').slice(0, 10))} · ${esc(b.resolvedBy || '')}</span></div><div>${esc(b.text)}</div>${b.note ? `<div class="small muted">Catatan: ${esc(b.note)}</div>` : ''}${priv() ? `<button class="btn sm ghost" data-reopen="${b.id}" type="button" style="margin-top:6px">Buka lagi</button>` : ''}</div>`).join('');
  $$('[data-reopen]').forEach(b => b.onclick = async () => { try { await api(`/blockers/${b.dataset.reopen}/reopen`, {method:'POST'}); load(); } catch (e) { toast(e.message, true); } });
}

// ----- team reports + date bar
function reportCard(r, opts = {}) {
  const st = S.state, mine = r.memberId === A().id;
  const canEdit = mine && mustReport() && !opts.archive && r.date >= addDays(st.today, -(st.settings.editWindowDays || 3));
  const kpis = Object.entries(r.kpi || {}).map(([k, v]) => `<span class="pill g">${esc(S.meta.kpiLabels[k] || k)}: <b>${fmtN(v)}</b></span>`).join(' ');
  return `<div class="rep ${mine ? 'me' : ''}"><div class="top"><span class="nm">${esc(r.name)}</span><span class="tiny muted">${esc(r.role)}</span><span class="code">${esc(r.code || '')}</span><span class="pill ${r.status}">${STATUS[r.status] || r.status}</span>${r.capacity ? `<span class="pill g">${CAP[r.capacity]}</span>` : ''}${r.hours != null ? `<span class="pill g">${fmtN(r.hours)} jam</span>` : ''}<span class="tiny muted" style="margin-left:auto">${hhmm(r.submittedAt)}${r.editedAt ? ' · diedit' : ''}</span></div>
    <ul>${lines(r.activity).map(l => `<li>${esc(l)}</li>`).join('')}</ul>
    ${kpis ? `<div class="chips">${kpis}</div>` : ''}${r.metrics ? `<div class="small muted">${esc(r.metrics)}</div>` : ''}
    ${r.program ? `<div class="lbl">Program</div><div class="small">${esc(r.program)}</div>` : ''}
    ${r.blocker ? `<div class="lbl">Blocker</div><div class="small" style="color:var(--bad)">${esc(r.blocker)}</div>` : ''}
    ${r.tomorrow ? `<div class="lbl">Rencana besok</div><ul class="small">${lines(r.tomorrow).map(l => `<li>${esc(l)}</li>`).join('')}</ul>` : ''}
    <div class="row" style="margin-top:6px">${canEdit ? `<button class="btn sm ghost" data-edit="${esc(r.id)}" type="button">Edit</button>` : ''}${priv() ? `<button class="btn sm ghost" data-window="${esc(r.memberId)}" type="button">3 hari terakhir</button>` : ''}</div></div>`;
}
function addDays(iso, n) { const d = pd(iso); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
function renderTeam() {
  const st = S.state, archive = st.date !== st.today;
  $('#teamDate').textContent = fmtID(st.date);
  const bar = $('#dateBar'); bar.classList.toggle('hidden', !priv());
  if (priv()) {
    bar.innerHTML = st.quickDates.map(q => `<button type="button" data-date="${q.date}" class="${q.date === st.date ? 'on' : ''}">${q.label}<small>${esc(q.sub)}</small></button>`).join('') + `<input type="date" id="datePick" max="${st.today}" value="${st.date}" aria-label="Tanggal lain">`;
    $$('#dateBar button').forEach(b => b.onclick = () => setDate(b.dataset.date));
    $('#datePick').onchange = e => { if (e.target.value) setDate(e.target.value); };
  }
  $('#teamBanner').classList.toggle('hidden', !archive);
  $('#teamBanner').textContent = archive ? `Laporan tanggal ${fmtID(st.date)} (arsip, hanya dibaca)` : '';
  $('#btnTeamCsv').classList.toggle('hidden', !priv());
  $('#btnTeamCsv').onclick = () => download(`/api/export?from=${st.date}&to=${st.date}`);
  const roles = Array.from(new Set(st.team.filter(m => m.active && m.mustReport).map(m => m.role))).sort();
  const f = $('#teamFilter'); const cur = S.filter; f.innerHTML = '<option value="">Semua fungsi</option>' + roles.map(r => `<option ${r === cur ? 'selected' : ''}>${esc(r)}</option>`).join(''); f.onchange = () => { S.filter = f.value; renderTeam(); };
  const reps = st.reports.filter(r => !S.filter || r.role === S.filter);
  let html = reps.map(r => reportCard(r, {archive})).join('');
  if (isMember() || priv()) {
    const status = archive ? st.statusForDate : st.status;
    const filledIds = new Set(st.reports.map(r => r.memberId));
    const missing = st.team.filter(m => m.active && m.mustReport && !filledIds.has(m.id) && (!S.filter || m.role === S.filter));
    const leaveIds = new Set((status ? status.onLeave : []).map(m => m.id));
    html += missing.map(m => { const joinedAfter = (m.createdAt || '').slice(0, 10) > st.date; const lbl = leaveIds.has(m.id) ? 'Cuti / izin' : joinedAfter ? 'Belum bergabung' : (archive || st.now >= st.settings.deadline ? 'Tidak lapor' : 'Belum mengisi');
      return `<div class="rep empty"><div class="top"><span class="nm">${esc(m.name)}</span><span class="tiny">${esc(m.role)}</span><span class="pill g" style="margin-left:auto">${lbl}</span>${priv() ? `<button class="btn sm ghost" data-window="${esc(m.id)}" type="button">3 hari terakhir</button>` : ''}</div></div>`; }).join('');
  } else if (!reps.length) html = '<p class="muted small">Masuk untuk melihat laporan tim.</p>';
  if (!st.isWorkday && !reps.length) html = '<p class="muted small">Bukan hari kerja.</p>' + html;
  $('#teamList').innerHTML = html || '<p class="muted small">Belum ada laporan untuk tanggal ini.</p>';
}
async function setDate(d) { S.date = d; try { await load(); } catch (e) { toast(e.message, true); S.date = S.state.today; } }

// ----- member 3-day drawer
async function openWindow(mid) {
  let w; try { w = await api(`/members/${mid}/window?days=3`); } catch (e) { return toast(e.message, true); }
  const cols = w.columns.map(c => { const r = c.report; const stLbl = {leave:'Cuti / izin', na:'Belum bergabung', pending:'Belum mengisi', missed:'Tidak lapor'}[c.state];
    return `<div class="col"><h4>${esc(c.label)} ${c.date === S.state.today ? '<span class="pill red">hari ini</span>' : ''}</h4>${r ? `<div class="row"><span class="code">${esc(r.code)}</span><span class="pill ${r.status}">${STATUS[r.status]}</span>${r.capacity ? `<span class="pill g">${CAP[r.capacity]}</span>` : ''}<span class="tiny muted">${hhmm(r.submittedAt)}</span></div><ul class="small">${lines(r.activity).map(l => `<li>${esc(l)}</li>`).join('')}</ul>${r.blocker ? `<div class="small" style="color:var(--bad)">Blocker: ${esc(r.blocker)}</div>` : ''}${r.tomorrow ? `<div class="lbl">Rencana besok</div><ul class="plan">${(c.plan.length ? c.plan : lines(r.tomorrow).map(t => ({text:t}))).map(p => `<li class="${p.done === true ? 'ok' : p.done === false ? 'no' : ''}">${esc(p.text)}</li>`).join('')}</ul>` : ''}` : `<p class="muted small">${stLbl || '—'}</p>`}</div>`; }).join('');
  openDrawer(`<div class="row spread"><h2>${esc(w.member.name)} <span class="sub">${esc(w.member.role)}</span></h2><button class="btn sm ghost" id="drawerClose" type="button">Tutup</button></div><p class="small muted">Tiga hari kerja terakhir. ✓ rencana muncul di laporan hari berikutnya · ⚠ tidak muncul. <b>Rencana terlaksana ${w.planDone}/${w.planTotal}</b></p><div class="cols3">${cols}</div>`);
}
function openDrawer(html) { $('#drawer').innerHTML = `<div class="drawer-bg" id="drawerBg"><div class="drawer">${html}</div></div>`; $('#drawerBg').onclick = e => { if (e.target.id === 'drawerBg') closeDrawer(); }; const c = $('#drawerClose'); if (c) c.onclick = closeDrawer; document.body.style.overflow = 'hidden'; }
function closeDrawer() { $('#drawer').innerHTML = ''; document.body.style.overflow = ''; }

// ----- grid 7
function renderGrid() {
  const g = S.state.grid;
  const rows = g.rows.filter(r => !S.filter || S.state.team.find(m => m.id === r.memberId && m.role === S.filter));
  const el = $('#grid7'); if (!g.rows.length) { el.innerHTML = '<p class="muted small">Masuk untuk melihat kedisiplinan per anggota.</p>'; el.style.display = 'block'; return; } el.style.display = 'grid'; el.style.gridTemplateColumns = `minmax(110px,170px) repeat(7,34px) 60px`;
  el.innerHTML = `<div></div>${g.days.map(d => `<div class="hd">${fmtID(d, true).slice(0, 3)}<br>${d.slice(8)}</div>`).join('')}<div class="hd">hari</div>` +
    rows.map((r, i) => `<div class="nm ${r.memberId === A().id ? 'red' : ''} ${i % 2 ? 'alt' : ''}">${esc(r.name)}</div>${r.cells.map(c => `<div class="dot ${c} ${i % 2 ? 'alt' : ''}" title="${c}"></div>`).join('')}<div class="tiny muted ${i % 2 ? 'alt' : ''}" style="text-align:center">${r.filled}/${r.due}</div>`).join('');
}

// ----- trends
function renderTrends() {
  const t = S.state.trends, mobile = window.innerWidth < 720, wk = mobile ? t.weeks.slice(-4) : t.weeks, off = t.weeks.length - wk.length;
  if (!t.rows.length) { $('#trends').innerHTML = '<p class="muted small">Belum ada data KPI.</p>'; return; }
  const cur = wk.length - 1;
  let h = `<table class="tbl trend"><tr><th>Fungsi</th><th>KPI</th>${wk.map((w, i) => `<th class="${i === cur ? 'cur' : ''}" style="text-align:right">${i === cur ? 'Minggu ini' : w.slice(5)}</th>`).join('')}</tr>`;
  for (const r of t.rows) {
    const first = r.reports.findIndex(v => v > 0);   // weeks before the function's first report are shown as "–"
    const cell = (v, i, bold) => { const gi = i + off; return `<td class="${i === cur ? 'cur' : ''}" style="text-align:right;${bold ? 'font-weight:700' : ''}">${first >= 0 && gi < first ? '<span class="muted">–</span>' : fmtN(v)}</td>`; };
    h += `<tr><td><b>${esc(r.role)}</b></td><td class="klabel">Laporan</td>${r.reports.slice(off).map((v, i) => cell(v, i, false)).join('')}</tr>`;
    for (const k of r.kpis) h += `<tr><td></td><td class="klabel">${esc(k.label)}</td>${k.values.slice(off).map((v, i) => cell(v, i, i === cur)).join('')}</tr>`;
  }
  $('#trends').innerHTML = h + '</table>';
}

// ----- ranking
async function renderRanking() {
  let data; try { data = await api('/ranking?days=' + S.rankDays); } catch (e) { return; }
  const rows = data.ranking, ranked = rows.filter(r => !r.isNew), fresh = rows.filter(r => r.isNew);
  const f = Object.assign({k: 10, minDays: 10, recentBoost: 1.5, recentDays: 7, fadeDays: 30}, S.state.settings.fair || {});
  $('#rankNote').classList.remove('hidden');
  $('#rankNote').innerHTML = (data.limited ? 'Anggota melihat 3 teratas dan posisi sendiri; peringkat lengkap untuk Leader &amp; Manager. ' : '') + `<b>Skor</b> = % hari kerja terisi, ${f.recentDays} hari terakhir berbobot ${f.recentBoost}×, diredam ke rata-rata tim selama ${f.fadeDays} hari pertama. Hari pendaftaran tidak dihitung. Anggota &lt; ${f.minDays} hari dinilai masuk blok Pendatang baru.` + (data.scoreStartDate ? ` Dihitung sejak ${fmtID(data.scoreStartDate, true)}.` : '');
  if (!rows.length) { $('#ranking').innerHTML = `<p class="muted small">${(!isMember() && !priv()) ? 'Masuk untuk melihat peringkat.' : 'Belum ada data.'}</p>`; return; }
  const row = (r, showRank) => `<tr class="${r.memberId === A().id ? 'me' : ''}"><td class="hide-m"><b>${showRank ? r.rank : '–'}</b></td><td><span class="only-m b" style="color:var(--brand)">#${showRank ? r.rank : '–'} </span><b>${esc(r.name)}</b>${r.memberId === A().id ? ' <span class="tiny red">(Anda)</span>' : ''}<div class="tiny muted">${esc(r.role)}${r.isNew ? ' · <span class="pill delay" style="font-size:.65rem">Baru</span>' : ''}</div></td><td><div class="bar"><i style="width:${r.pct}%"></i></div><span class="tiny">${r.filled} dari ${r.due} hari dinilai</span></td><td><b>${r.score}</b><div class="tiny muted">${r.pct}% terisi</div></td><td>${r.onTimePct}%</td><td><span class="pill ${r.streak >= 5 ? 'ontrack' : 'g'}">${r.streak}🔥</span></td><td>${r.avgTime ? r.avgTime.replace(':', '.') : '–'}</td><td>${r.missed}</td></tr>`;
  const head = `<tr><th>#</th><th>Nama</th><th>Terisi</th><th>Skor</th><th>Tepat waktu</th><th>Streak</th><th>Rata-rata kirim</th><th>Terlewat</th></tr>`;
  let h = `<table class="tbl">${head}${ranked.map(r => row(r, true)).join('')}</table>`;
  if (fresh.length) h += `<div class="small b" style="margin:12px 0 4px">Pendatang baru <span class="muted" style="font-weight:500">— belum cukup data (&lt; ${f.minDays} hari dinilai); masuk peringkat otomatis setelah cukup</span></div><table class="tbl">${head}${fresh.map(r => row(r, false)).join('')}</table>`;
  $('#ranking').innerHTML = h; $$('#ranking table').forEach(t => stackify(t, {header: 1, half: [4, 5, 6, 7]}));
}
$$('[data-rdays]').forEach(b => b.onclick = () => { S.rankDays = +b.dataset.rdays; $$('[data-rdays]').forEach(x => x.classList.toggle('on', x === b)); renderRanking(); });

// ----- workload
function renderWorkload() {
  const w = S.state.workload; if (!w) return;
  const cls = l => ({Longgar:'L', Seimbang:'S', Padat:'P', Overload:'O'}[l] || '');
  if (w.summary) {
    const s = w.summary;
    $('#workloadSummary').innerHTML = `<div class="tiles"><div class="tile"><div class="n">${s.teamAvg ?? '–'}</div><div class="l">Rata-rata tim</div><div class="s">${s.teamAvgPrev != null ? 'minggu lalu ' + s.teamAvgPrev : ''}</div></div><div class="tile"><div class="n" style="color:var(--bad)">${s.counts.Overload}</div><div class="l">Overload</div><div class="s">${s.counts.Padat} padat</div></div><div class="tile ok"><div class="n">${s.counts.Seimbang}</div><div class="l">Seimbang</div><div class="s">${s.counts.Longgar} longgar</div></div><div class="tile"><div class="n" style="font-size:1rem;line-height:1.3">${s.attention.length ? s.attention.map(a => esc(a.name)).join(', ') : '—'}</div><div class="l">Perlu perhatian</div><div class="s">${s.available.length ? 'Kapasitas tersedia: ' + s.available.map(a => esc(a.name)).join(', ') : ''}</div></div></div>`;
  } else $('#workloadSummary').innerHTML = '<p class="small muted">Skor beban kerja Anda per minggu. Isi kapasitas & jam kerja setiap hari agar akurat.</p>';
  const rows = w.rows.filter(r => !S.filter || r.role === S.filter);
  $('#heatmap').innerHTML = `<tr><th>Nama</th>${w.weeks.map((k, i) => `<th style="text-align:center">${k.slice(5)}</th>`).join('')}</tr>` + rows.map(r => `<tr><td><b>${esc(r.name)}</b><div class="tiny muted">${esc(r.role)}${r.overloadStreak >= 2 ? ' · <span class="red b">' + r.overloadStreak + ' mgg padat+</span>' : ''}</div></td>${r.cells.map((c, i) => `<td class="c ${cls(c.label)} ${i === r.cells.length - 1 ? 'cur' : ''}" data-wl="${esc(r.memberId)}|${i}">${c.score == null ? '·' : c.score + (c.estimasi ? '<i class="tiny"> est.</i>' : '')}</td>`).join('')}</tr>`).join('');
  $$('[data-wl]').forEach(td => td.onclick = () => { const [mid, i] = td.dataset.wl.split('|'); const r = w.rows.find(x => x.memberId === mid); const c = r.cells[+i]; if (c.score == null) return;
    const sg = c.signals || {}; const L = {perceived:'Kapasitas (dasar)', hours:'Jam kerja', delay:'Delay/Blocked', late:'Kirim malam', relItems:'Volume vs median fungsi', carryover:'Rencana terbawa'};
    openDrawer(`<div class="row spread"><h2>${esc(r.name)} <span class="sub">${esc(c.week)}</span></h2><button class="btn sm ghost" id="drawerClose" type="button">Tutup</button></div><div class="tiles"><div class="tile"><div class="n">${c.score}</div><div class="l">${c.label}${c.estimasi ? ' (estimasi)' : ''}</div><div class="s">${c.n} laporan · kapasitas diisi ${c.capacityDays || 0} hari${c.avgHours != null ? ' · rata-rata ' + c.avgHours + ' jam' : ''}</div></div></div><table class="tbl"><tr><th>Sinyal</th><th style="text-align:right">Poin</th></tr>${Object.entries(sg).map(([k, v]) => `<tr><td>${L[k] || k}</td><td style="text-align:right"><b>${v}</b></td></tr>`).join('')}${c.penalty ? `<tr><td>Blocker terbuka &gt; 3 hari</td><td style="text-align:right"><b>+${c.penalty}</b></td></tr>` : ''}</table><p class="small muted" style="margin-top:10px">Skor = dasar kapasitas (Longgar 15 · Pas 40 · Padat 65 · Overload 90; 40 bila tidak diisi) + sinyal laporan. Tindak lanjuti dengan percakapan, bukan otomatis.</p>`); });
}

// ----- mine
async function loadMine() {
  let d; try { d = await api('/reports/mine?days=' + S.mineDays); } catch (e) { return; }
  const s = d.stats || {};
  $('#mineTiles').innerHTML = [[`${s.filled || 0}/${s.due || 0}`, 'Hari terisi'], [(s.pct || 0) + '%', 'Kedisiplinan'], [(s.onTimePct || 0) + '%', 'Tepat waktu'], [(s.streak || 0) + '🔥', 'Streak'], [s.delayBlocked || 0, 'Delay / Blocked'], [d.leaveDays, 'Hari cuti']].concat(d.kpiTotals.map(k => [fmtN(k.value), k.label])).map(([n, l]) => `<div class="tile"><div class="n" style="font-size:1.3rem">${n}</div><div class="l">${esc(l)}</div></div>`).join('');
  $('#mineList').innerHTML = d.reports.length ? d.reports.map(r => reportCard(r)).join('') : '<p class="muted small">Belum ada laporan.</p>';
  S.mine = d.reports;
}
$$('#sec-mine [data-days]').forEach(b => b.onclick = () => { S.mineDays = +b.dataset.days; $$('#sec-mine [data-days]').forEach(x => x.classList.toggle('on', x === b)); loadMine(); });
$('#btnMyCsv').onclick = () => { const t = S.state.today; download(`/api/export?from=${addDays(t, -(S.mineDays - 1))}&to=${t}`); };
async function download(url) { try { const r = await fetch(url, {headers:{Authorization:'Bearer ' + S.token}}); if (!r.ok) throw new Error('Gagal mengunduh'); const b = await r.blob(); const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = (r.headers.get('content-disposition') || '').match(/filename="([^"]+)"/)?.[1] || 'export'; a.click(); } catch (e) { toast(e.message, true); } }

// ----- panel
function renderPanel() {
  const st = S.state, s = st.settings;
  if (!$('#formSettings').dataset.dirty) {
    $('#sDeadline').value = s.deadline; $('#sPre').value = s.preReminderTime || ''; $('#sAdmin').value = s.adminReminderTime || ''; $('#sTeam').value = s.teamReminderTime || ''; $('#sWeekDay').value = s.weeklyRecapDay; $('#sWeekTime').value = s.weeklyRecapTime || ''; $('#sAdminEmail').value = s.adminEmail || ''; $('#sPrograms').value = (s.programs || []).join('\n');
    $('#hrHint').textContent = (s.hrEnabled ? 'Akses HR AKTIF. ' : 'Akses HR belum diatur. ') + 'HR masuk dari halaman depan → "Akses HR (WLA)": hanya melihat & mengunduh WLA. Kosongkan bila tidak diubah.';
    const al = Object.assign({lowPct: 60, missStreak: 3, inactiveDays: 5, time: '09:00'}, s.alerts || {}); $('#alTime').value = al.time || ''; $('#alLow').value = al.lowPct; $('#alStreak').value = al.missStreak; $('#alInactive').value = al.inactiveDays;
    const fr = Object.assign({k: 10, minDays: 10, recentBoost: 1.5, recentDays: 7, skipJoinDay: true, fadeDays: 30}, s.fair || {}); $('#fMinDays').value = fr.minDays; $('#fK').value = fr.k; $('#fFade').value = fr.fadeDays; $('#fBoost').value = fr.recentBoost; $('#fRecent').value = fr.recentDays; $('#fSkip').value = fr.skipJoinDay ? '1' : '0';
    $('#sWorkDays').innerHTML = DAYS.map((d, i) => `<label class="chip"><input type="checkbox" value="${i + 1}" ${(s.workDays || []).includes(i + 1) ? 'checked' : ''}> ${d.slice(0, 3)}</label>`).join('');
  }
  $('#rsDate').value = $('#rsDate').value || st.today; $('#rsInfo').textContent = s.scoreStartDate ? `Penilaian saat ini dihitung sejak ${fmtID(s.scoreStartDate)}.` : 'Penilaian dihitung sejak tanggal bergabung masing-masing anggota.';
  const opts = st.team.filter(m => m.active).map(m => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join('');
  $('#xMember').innerHTML = '<option value="">Semua anggota</option>' + opts; $('#lMember').innerHTML = '<option value="">Anggota…</option>' + opts;
  $('#lType').innerHTML = S.meta.leaveTypes.map(t => `<option>${t}</option>`).join('');
  if (!$('#xFrom').value) { $('#xFrom').value = addDays(st.today, -29); $('#xTo').value = st.today; }
  const names = Object.fromEntries(st.team.map(m => [m.id, m.name]));
  $('#leaveList').innerHTML = (st.leaves || []).filter(l => l.to >= addDays(st.today, -30)).sort((a, b) => b.from.localeCompare(a.from)).map(l => `<div class="row small" style="border-bottom:1px solid var(--line);padding:4px 0"><b>${esc(names[l.memberId] || l.memberId)}</b> ${esc(l.type)} ${fmtID(l.from, true)}${l.to !== l.from ? ' – ' + fmtID(l.to, true) : ''} ${l.note ? '<span class="muted">· ' + esc(l.note) + '</span>' : ''}<button class="btn sm ghost" data-delleave="${l.id}" type="button" style="margin-left:auto">Hapus</button></div>`).join('') || '<p class="muted small">Tidak ada cuti/izin 30 hari terakhir.</p>';
  $$('[data-delleave]').forEach(b => b.onclick = async () => { if (!confirm('Hapus entri cuti ini?')) return; try { await api('/leaves/' + b.dataset.delleave, {method:'DELETE'}); load(); } catch (e) { toast(e.message, true); } });
  renderMemberTable();
  $('#reminderLogs').innerHTML = ((st.reminderLogs || []).map(l => `<div class="log">${esc(l.date)} · ${esc(l.slot)} · ${l.count} email${l.manual ? ' (manual)' : ''}</div>`).join('') || '<div class="log">belum ada</div>');
  $('#auditLogs').innerHTML = ((st.auditLogs || []).map(l => `<div class="log">${esc((l.at || '').slice(0, 16).replace('T', ' '))} · ${esc(l.actor)} · ${esc(l.action)}: ${esc(l.detail)}</div>`).join('') || '<div class="log">belum ada</div>');
}
// panel tabs
$$('#panelTabs button').forEach(b => b.onclick = () => { $$('#panelTabs button').forEach(x => x.classList.toggle('on', x === b)); $$('.ptab').forEach(t => t.classList.toggle('hidden', t.dataset.ptab !== b.dataset.ptab)); localStorage.setItem('dt_ptab', b.dataset.ptab); });
(() => { const t = localStorage.getItem('dt_ptab'); if (t) { const b = $(`#panelTabs button[data-ptab=${t}]`); if (b) b.click(); } })();
// member table + edit drawer
function renderMemberTable() {
  const st = S.state, q = ($('#memberSearch').value || '').toLowerCase(), showInactive = $('#memberInactive').checked;
  let team = st.team.filter(m => (showInactive || m.active) && (!q || m.name.toLowerCase().includes(q) || m.role.toLowerCase().includes(q)));
  team.sort((a, b) => (a.active === b.active ? a.name.localeCompare(b.name) : a.active ? -1 : 1));
  $('#memberCount').textContent = `${st.team.filter(m => m.active).length} aktif · ${st.team.filter(m => !m.active).length} nonaktif`;
  const kindPill = m => m.kind === 'leader' ? '<span class="pill red">Leader</span>' : m.kind === 'manager' ? '<span class="pill red">Manager</span>' : '<span class="pill g">Anggota</span>';
  $('#memberTable').innerHTML = `<tr><th>Nama</th><th>Fungsi</th><th>Peran</th><th>Lapor</th><th>PIN</th><th>Pengingat HP</th><th>Terakhir aktif</th></tr>` + team.map(m => `<tr class="mrow ${m.active ? '' : 'inactive'}" data-mid="${esc(m.id)}"><td><b>${esc(m.name)}</b>${m.active ? '' : ' <span class="pill blocked">Nonaktif</span>'}<div class="tiny muted">${esc(m.email || '')}</div></td><td class="small">${esc(m.role)}</td><td>${kindPill(m)}</td><td class="small">${m.mustReport ? 'Wajib' : 'Pantau'}</td><td class="small">${m.needsPin ? '<span class="pill delay">belum dibuat</span>' : 'ok'}</td><td>${(st.pushCounts || {})[m.id] ? '🔔 aktif' : '<span class="muted">🔕 belum</span>'}</td><td class="small">${ago(m.lastSeenAt || m.lastLoginAt)}</td></tr>`).join('');
  $$('#memberTable tr.mrow').forEach(tr => tr.onclick = () => openMemberDrawer(tr.dataset.mid)); stackify($('#memberTable'));
}
$('#formDomain').onsubmit = async e => { e.preventDefault(); const a = $('#domFrom').value.trim(), b = $('#domTo').value.trim(); if (!confirm(`Ganti semua email @${a} menjadi @${b}?`)) return; try { const r = await api('/members/replace-email-domain', {method:'POST', body:{from: a, to: b}}); toast(`${r.changed} email diganti`); load(); } catch (err) { toast(err.message, true); } };
$('#memberSearch').oninput = renderMemberTable; $('#memberInactive').onchange = renderMemberTable;
function openMemberDrawer(mid) {
  const st = S.state, m = st.team.find(x => x.id === mid); if (!m) return;
  openDrawer(`<div class="row spread"><h2>${esc(m.name)} <span class="sub">${esc(m.role)}</span></h2><button class="btn sm ghost" id="drawerClose" type="button">Tutup</button></div>
    <div class="mdrawer"><div class="grid2"><label class="f">Nama<input id="mdName" type="text" value="${esc(m.name)}"></label><label class="f">Job function<select id="mdRole">${S.meta.roles.map(r => `<option ${r === m.role ? 'selected' : ''}>${esc(r)}</option>`).join('')}</select></label><label class="f">Email<input id="mdEmail" type="email" value="${esc(m.email || '')}"></label><label class="f">No. WhatsApp<span class="h">opsional, catatan saja</span><input id="mdPhone" type="text" value="${esc(m.phone || '')}"></label><label class="f">Mulai dihitung<span class="h">hari pertama wajib lapor</span><input id="mdStart" type="date" value="${esc(m.startDate || (m.createdAt || '').slice(0, 10))}"></label></div>
    <div class="row" style="margin-top:12px"><button class="btn" id="mdSave" type="button">Simpan</button></div>
    <h3 class="small b" style="margin-top:18px">Status</h3>
    <div class="chips" style="margin-top:6px"><span class="chip">${m.kind === 'leader' ? 'Leader' : m.kind === 'manager' ? 'Manager' : 'Anggota'} (dari job function)</span><span class="chip">${m.mustReport ? 'Wajib lapor' : 'Pantau saja'}</span><span class="chip">${m.active ? 'Aktif' : 'Nonaktif'}</span><span class="chip">${m.needsPin ? 'PIN belum dibuat' : 'PIN ada'}</span><span class="chip">${(st.pushCounts || {})[m.id] ? '🔔 pengingat HP aktif' : '🔕 pengingat HP belum aktif'}</span><span class="chip">Terakhir aktif: ${ago(m.lastSeenAt || m.lastLoginAt)}</span><span class="chip">Bergabung ${esc((m.createdAt || '').slice(0, 10))}${m.addedBy ? ' · ditambahkan ' + esc(m.addedBy) : ''}</span></div>
    <div class="row" style="margin-top:12px"><button class="btn sm ghost" id="mdMust" type="button">${m.mustReport ? 'Jadikan pantau saja' : 'Jadikan wajib lapor'}</button><button class="btn sm ghost" id="mdActive" type="button">${m.active ? 'Nonaktifkan' : 'Aktifkan'}</button><button class="btn sm ghost" id="mdPin" type="button">Reset PIN</button><button class="btn sm ghost" id="mdWindow" type="button">Lihat 3 hari terakhir</button></div>
    <p class="tiny muted" style="margin-top:10px">Reset PIN: PIN yang diketik anggota saat masuk berikutnya menjadi PIN barunya. Nonaktif: tidak bisa masuk, tidak dihitung, data tetap tersimpan.</p></div>`);
  const act = async body => { try { await api('/members/' + mid, {method:'PUT', body}); toast('Tersimpan'); closeDrawer(); load(); } catch (e) { toast(e.message, true); } };
  const origStart = m.startDate || (m.createdAt || '').slice(0, 10);
  $('#mdSave').onclick = () => act({name: $('#mdName').value, role: $('#mdRole').value, email: $('#mdEmail').value, phone: $('#mdPhone').value, ...($('#mdStart').value && $('#mdStart').value !== origStart ? {startDate: $('#mdStart').value} : {})});
  $('#mdMust').onclick = () => act({mustReport: !m.mustReport});
  $('#mdActive').onclick = () => { if (confirm(`${m.active ? 'Nonaktifkan' : 'Aktifkan'} ${m.name}?`)) act({active: !m.active}); };
  $('#mdPin').onclick = () => { if (confirm(`Reset PIN ${m.name}?`)) act({resetPin: true}); };
  $('#mdWindow').onclick = () => { closeDrawer(); openWindow(mid); };
}
function appUrl() { return (S.meta && S.meta.publicUrl) || 'https://dailytracker.crkgroup.app'; }
function memberInvite(m, hasPin) {
  const st = S.state.settings || {}, start = m.startDate || S.state.today;
  return `Halo ${m.name}! 👋\nKamu sudah didaftarkan di *CRK Daily Tracker* tim Marketing & Branding.\n\n1. Buka ${appUrl()}\n2. Pilih nama *${m.name}*\n3. ${hasPin ? 'Masukkan PIN awal (dikirim terpisah)' : 'Buat PIN 4–6 angka — PIN yang kamu ketik pertama kali jadi PIN kamu, simpan baik-baik'}\n\nLaporan harian mulai *${fmtID(start)}*, batas isi tiap hari kerja jam *${st.deadline || '21:00'} WIB*. Cara mengisi ada di menu *Panduan*. Aktifkan juga "Pengingat di HP" supaya tidak lupa 🙏`;
}
function openAddMember(prefill) {
  const st = S.state, today = S.state.today, dom = (() => { const c = {}; st.team.forEach(m => { const d = (m.email || '').split('@')[1]; if (d) c[d] = (c[d] || 0) + 1; }); return Object.entries(c).sort((a, b) => b[1] - a[1])[0]?.[0] || 'citarasakuliner.com'; })();
  const pf = prefill || {};
  openDrawer(`<div class="row spread"><h2>Tambah anggota</h2><button class="btn sm ghost" id="drawerClose" type="button">Tutup</button></div>
    <form id="formAddMember" class="mdrawer" autocomplete="off">
      <div class="grid2">
        <label class="f">Nama lengkap<span class="h">seperti yang dipakai di tim</span><input id="amName" type="text" required minlength="2" value="${esc(pf.name || '')}"></label>
        <label class="f">Job function<span class="h">menentukan peran & KPI</span><select id="amRole" required><option value="">— pilih —</option>${S.meta.roles.map(r => `<option ${r === pf.role ? 'selected' : ''}>${esc(r)}</option>`).join('')}</select></label>
        <label class="f">Email kantor<span class="h">opsional</span><input id="amEmail" type="email" placeholder="nama@${esc(dom)}"></label>
        <label class="f">No. WhatsApp<span class="h">opsional, catatan saja</span><input id="amPhone" type="text" inputmode="tel" placeholder="08…"></label>
        <label class="f">Mulai dihitung<span class="h">hari pertama wajib lapor</span><input id="amStart" type="date" value="${pf.startDate || today}" min="${addDays(today, -31)}" max="${addDays(today, 90)}"></label>
        <label class="f">PIN awal<span class="h">opsional — kosongkan agar anggota membuat sendiri</span><input id="amPin" type="text" inputmode="numeric" pattern="\\d{4,6}" maxlength="6" placeholder="kosong = dibuat sendiri"></label>
      </div>
      <div class="chips" id="amKind" style="margin-top:10px"></div>
      <p class="err hidden" id="amErr"></p>
      <div class="row" style="margin-top:12px"><button class="btn" type="submit">Tambah</button><span class="tiny muted">Tercatat di riwayat. Laporan sebelum tanggal mulai tidak dihitung bolong.</span></div>
    </form>`);
  const kind = () => { const r = $('#amRole').value; const k = !r ? '' : (S.meta.leaderRoles || []).includes(r) ? 'Leader — lapor + akses Panel' : (S.meta.managerRoles || []).includes(r) ? 'Manager — pantau saja, tidak wajib lapor' : 'Anggota — wajib lapor harian'; $('#amKind').innerHTML = k ? `<span class="chip">${esc(k)}</span>` : ''; };
  $('#amRole').onchange = kind; kind();
  $('#amEmail').onblur = e => { const v = e.target.value.trim(); if (v && !v.includes('@')) e.target.value = v + '@' + dom; };
  setTimeout(() => $('#amName').focus(), 50);
  $('#formAddMember').onsubmit = async e => { e.preventDefault(); showErr($('#amErr'), '');
    const pin = $('#amPin').value.trim();
    const body = {name: $('#amName').value, role: $('#amRole').value, email: $('#amEmail').value, phone: $('#amPhone').value, startDate: $('#amStart').value, pin};
    try { const m = await api('/members', {method:'POST', body}); load(); showAdded(m, !!pin); }
    catch (err) { showErr($('#amErr'), err.message); } };
}
function showAdded(m, hasPin) {
  const txt = memberInvite(m, hasPin);
  openDrawer(`<div class="row spread"><h2>✅ ${esc(m.name)} ditambahkan</h2><button class="btn sm ghost" id="drawerClose" type="button">Tutup</button></div>
    <div class="mdrawer"><p class="small">${esc(m.role)} · mulai dihitung ${esc(fmtID(m.startDate))} · ${hasPin ? 'PIN awal sudah diatur — kirim PIN lewat chat terpisah.' : 'PIN dibuat sendiri saat pertama masuk.'}</p>
    <h3 class="small b" style="margin-top:12px">Pesan undangan (siap tempel ke WhatsApp)</h3>
    <textarea id="amInvite" rows="10" style="width:100%;font-size:.9rem" readonly>${esc(txt)}</textarea>
    <div class="row" style="margin-top:10px"><button class="btn" id="amCopy" type="button">Salin pesan</button>${m.phone ? `<a class="btn ghost" target="_blank" rel="noopener" href="https://wa.me/${esc(waNum(m.phone))}?text=${encodeURIComponent(txt)}">Buka WhatsApp</a>` : ''}<button class="btn ghost" id="amMore" type="button">+ Tambah lagi</button></div></div>`);
  $('#amCopy').onclick = async () => { try { await navigator.clipboard.writeText(txt); toast('Pesan tersalin'); } catch (e) { $('#amInvite').select(); document.execCommand('copy'); toast('Pesan tersalin'); } };
  $('#amMore').onclick = () => openAddMember({role: m.role, startDate: m.startDate});
}
function waNum(p) { let d = String(p).replace(/\D/g, ''); if (d.startsWith('0')) d = '62' + d.slice(1); return d; }
$('#btnAddMember').onclick = () => openAddMember();
$('#hrLink').onclick = async () => { const s = S.state.settings; const txt = `Halo HR, data WLA (Task Individu per Function) tim Marketing & Branding bisa dilihat dan diunduh di ${appUrl()} → tombol "Akses HR (WLA)" → masukkan PIN HR (dikirim terpisah). Di sana ada rekap FTE semua anggota, form Excel per orang, dan ZIP semua + rekap.`; try { await navigator.clipboard.writeText(txt); toast(s.hrEnabled ? 'Pesan tersalin — kirim PIN HR lewat jalur terpisah' : 'Pesan tersalin — PIN HR belum diatur, isi dulu lalu Simpan', !s.hrEnabled); } catch (e) { prompt('Salin pesan ini:', txt); } };
$('#formSettings').addEventListener('input', () => { $('#formSettings').dataset.dirty = '1'; });
$('#formSettings').onsubmit = async e => { e.preventDefault(); showErr($('#sErr'), '');
  const body = {deadline: $('#sDeadline').value, preReminderTime: $('#sPre').value, adminReminderTime: $('#sAdmin').value, teamReminderTime: $('#sTeam').value, weeklyRecapDay: $('#sWeekDay').value, weeklyRecapTime: $('#sWeekTime').value, workDays: $$('#sWorkDays input:checked').map(i => +i.value), adminEmail: $('#sAdminEmail').value, programs: lines($('#sPrograms').value), alerts: {time: $('#alTime').value, lowPct: +$('#alLow').value, missStreak: +$('#alStreak').value, inactiveDays: +$('#alInactive').value}, fair: {minDays: +$('#fMinDays').value, k: +$('#fK').value, fadeDays: +$('#fFade').value, recentBoost: +$('#fBoost').value, recentDays: +$('#fRecent').value, skipJoinDay: $('#fSkip').value === '1'}};
  if ($('#sPanelPin').value) body.panelPin = $('#sPanelPin').value;
  if ($('#sHrPin').value) body.hrPin = $('#sHrPin').value; if ($('#sHrClear').checked) { body.hrPin = ''; body.hrPinClear = true; }
  try { await api('/settings', {method:'PUT', body}); delete $('#formSettings').dataset.dirty; $('#sPanelPin').value = ''; $('#sHrPin').value = ''; $('#sHrClear').checked = false; toast('Pengaturan tersimpan'); load(); } catch (err) { showErr($('#sErr'), err.message); } };
$$('[data-job]').forEach(b => b.onclick = async () => { b.disabled = true; try { const r = await api(`/jobs/${b.dataset.job}/run`, {method:'POST'}); toast(r.file ? 'Backup: ' + r.file : `Terkirim ke ${r.sent} penerima`); load(); } catch (e) { toast(e.message, true); } finally { b.disabled = false; } });
$('#formExport').onsubmit = e => { e.preventDefault(); download(`/api/export?from=${$('#xFrom').value}&to=${$('#xTo').value}${$('#xMember').value ? '&memberId=' + $('#xMember').value : ''}`); };
$('#formLeave').onsubmit = async e => { e.preventDefault(); try { await api('/leaves', {method:'POST', body:{memberId: $('#lMember').value, from: $('#lFrom').value, to: $('#lTo').value || $('#lFrom').value, type: $('#lType').value, note: $('#lNote').value}}); toast('Cuti ditambahkan'); $('#lNote').value = ''; load(); } catch (err) { toast(err.message, true); } };
$('#formReset').onsubmit = async e => { e.preventDefault(); const del = $('#rsDelete').checked; if (!confirm(`Reset penilaian mulai ${fmtID($('#rsDate').value)}?${del ? ' Laporan sebelum tanggal ini akan DIHAPUS (backup dibuat otomatis).' : ''}`)) return;
  try { const r = await api('/reset-scoring', {method:'POST', body:{scoreStartDate: $('#rsDate').value, deleteBefore: del}}); toast(del ? `Reset selesai · ${r.deleted.reports} laporan dihapus` : 'Tanggal mulai penilaian tersimpan'); load(); } catch (err) { toast(err.message, true); } };
$('#btnBackupDl').onclick = e => { e.preventDefault(); download('/api/backup'); };
$('#btnImport').onclick = () => $('#importFile').click();
$('#importFile').onchange = async e => { const f = e.target.files[0]; if (!f) return; try { const data = JSON.parse(await f.text()); if (!confirm(`Impor ${(data.members || []).length} anggota dan ${(data.reports || []).length} laporan? Data yang sudah ada tidak ditimpa.`)) return; const r = await api('/import', {method:'POST', body:{data}}); toast(`Impor: ${r.members} anggota, ${r.reports} laporan`); load(); } catch (err) { toast(err.message, true); } e.target.value = ''; };
$('#btnSample').onclick = async () => { if (!confirm('Isi data contoh? Hanya berjalan bila database kosong.')) return; try { const r = await api('/sample-data', {method:'POST'}); toast(r.ok ? `Data contoh terisi (PIN semua: ${r.pin})` : r.msg, !r.ok); load(); } catch (e) { toast(e.message, true); } };

// ----- WLA (HR workload analysis)
const W = { doc: null, memberId: null, dirty: false, loadedFor: null, timer: null, saving: false };
const wlaKey = () => 'crk.wlaDraft.' + (A() ? A().id : '') + '.' + W.memberId;
function wlaBackup(tasks) { try { localStorage.setItem(wlaKey(), JSON.stringify({at: Date.now(), tasks})); } catch (e) {} }
function wlaBackupRead() { try { const r = JSON.parse(localStorage.getItem(wlaKey()) || 'null'); return r && Array.isArray(r.tasks) && r.tasks.some(t => (t.activity || '').trim() || (t.process || '').trim()) ? r : null; } catch (e) { return null; } }
function wlaBackupClear() { try { localStorage.removeItem(wlaKey()); } catch (e) {} }
function wlaMsg(html, kind) { const el = $('#wlaMsg'); if (!el) return; el.innerHTML = html || ''; el.className = 'wla-msg' + (kind ? ' ' + kind : ''); el.classList.toggle('hidden', !html); }
const PERIODS = ['Daily','Weekly','Monthly','Quarterly','Semesterly','Yearly'];
function fteCalc(tasks, p) { const pd = p.periodDays; let tot = 0; for (const t of tasks) tot += (+t.freq || 0) * (+t.minutes || 0) * (p.daysPerYear / (pd[t.period] || 1)); const avail = p.daysPerYear * p.minutesPerDay * (1 - p.allowancePct / 100); const f = avail ? tot / avail : 0; return {annual: Math.round(tot), avail: Math.round(avail), fte: Math.round(f * 100) / 100, label: !tasks.length ? 'Belum diisi' : f < p.thUnder ? 'Underload' : f <= p.thOver ? 'Normal' : 'Overload', hours: tasks.length ? Math.round(tot / p.daysPerYear / 60 * 10) / 10 : 0}; }
function wlaDeadlineText() { const d = ((S.state.settings.wla || {}).deadline) || '2026-12-01'; return fmtID(d); }
async function renderWla() {
  $('#wlaDeadline2').textContent = 'Deadline ' + wlaDeadlineText(); $('#wlaDeadlinePill').textContent = 'Deadline: ' + wlaDeadlineText();
  if ($('#sec-wla').classList.contains('hidden')) return;
  if (wlaReader()) { await renderWlaSummary(); if (!W.memberId) { $('#wlaEditor').innerHTML = '<p class="small muted">Klik nama anggota untuk melihat atau mengisi daftar tugasnya.</p>'; return; } }
  else W.memberId = A().id;
  if (W.loadedFor === W.memberId) { const ed = $('#wlaEditor'); const typing = ed && ed.contains(document.activeElement) && $('#wlaSave'); if (W.dirty || W.saving || typing || Date.now() - (W.savedAt || 0) < 30000) return; }  // jangan timpa editor saat masih diketik / baru tersimpan
  await loadWlaEditor(W.memberId);
}
async function renderWlaSummary() {
  let sm; try { sm = await api('/wla/summary'); } catch (e) { return; }
  const el = $('#wlaSummary'); el.classList.remove('hidden');
  const st = sm.stats, p = sm.params;
  el.innerHTML = `<div class="tiles"><div class="tile"><div class="n">${st.filled}/${st.members}</div><div class="l">Sudah mengisi</div><div class="s">${st.submitted} dikirim/direview</div></div><div class="tile"><div class="n">${st.avgFte || '–'}</div><div class="l">Rata-rata FTE</div><div class="s">dari yang mengisi</div></div><div class="tile"><div class="n" style="color:var(--bad)">${st.counts.Overload}</div><div class="l">Overload</div><div class="s">FTE &gt; ${p.thOver}</div></div><div class="tile ${st.verdicts && (st.verdicts.under + st.verdicts.over) ? 'warn' : 'ok'}"><div class="n">${st.verdicts ? st.verdicts.under + st.verdicts.over : 0}</div><div class="l">WLA ≠ realisasi</div><div class="s">${st.verdicts ? st.verdicts.under + ' kurang lengkap · ' + st.verdicts.over + ' terlalu besar' : ''}</div></div></div>
  <p class="small muted" style="margin:0 0 8px"><b>WLA vs realisasi</b>: FTE terencana dibandingkan skor Beban kerja 4 minggu terakhir dari laporan harian. ✅ sejalan · ⚠️ FTE rendah tapi minggu-minggunya Padat/Overload (daftar kurang lengkap / menit terlalu kecil) · 🔻 FTE tinggi tapi Longgar (estimasi terlalu besar).</p>
  <div class="row" style="margin-bottom:8px"><button class="btn sm" id="wlaZip" type="button">Unduh semua form (ZIP + rekap)</button><button class="btn sm ghost" id="wlaParams" type="button">Parameter rumus FTE</button><span class="tiny muted">${p.daysPerYear} hari/tahun · ${p.minutesPerDay} menit/hari · allowance ${p.allowancePct}% · Normal ${p.thUnder}–${p.thOver}</span></div>
  <div class="scroll"><table class="tbl"><tr><th>Nama</th><th>Proses / aktivitas</th><th>FTE (WLA)</th><th>Realisasi 4 mgg</th><th>Kesimpulan</th><th>Status</th><th></th></tr>${sm.rows.map(r => { const ic = {ok:'✅', under:'⚠️', over:'🔻', nodata:'·', belum:'·'}[r.verdict] || ''; const cls = {Longgar:'L', Seimbang:'S', Padat:'P', Overload:'O'}[r.actualLabel] || ''; return `<tr class="${r.memberId === W.memberId ? 'me' : ''}"><td><b>${esc(r.name)}</b><div class="tiny muted">${esc(r.role)}</div></td><td>${r.processes} / ${r.tasks}<div class="tiny muted">${fmtN(r.annualMinutes)} mnt/th · ${r.hoursPerDay || 0} jam/hari</div></td><td>${r.tasks ? `<span class="fte ${r.label}">${r.fte} · ${r.label}</span>` : '<span class="pill g">Belum diisi</span>'}</td><td>${r.actual == null ? '<span class="tiny muted">belum ada laporan</span>' : `<span class="heat"><span class="c ${cls}" style="display:inline-block;padding:3px 8px;border-radius:6px;font-weight:800">${r.actual} · ${r.actualLabel}</span></span><div class="tiny muted">${r.weeksRated} mgg · ${r.avgLines != null ? r.avgLines + ' kegiatan/hari' : ''}</div>`}</td><td class="small" style="max-width:260px">${ic} ${esc(r.note)}</td><td class="small">${{empty:'—', draft:'Draft', submitted:'Dikirim', reviewed:'Direview'}[r.status] || r.status}<div class="tiny muted">${(r.updatedAt || '').slice(0, 10)}</div></td><td><button class="btn sm ghost" data-wla-open="${esc(r.memberId)}" type="button">Buka</button></td></tr>`; }).join('')}</table></div>`;
  $('#wlaZip').onclick = () => download('/api/wla/export');
  if ($('#wlaParams')) $('#wlaParams').onclick = () => openWlaParams(p);
  $$('#wlaSummary table').forEach(t => stackify(t, {full: [4]}));
  $$('[data-wla-open]').forEach(b => b.onclick = async () => { if (W.dirty && !confirm('Perubahan belum disimpan akan hilang. Lanjut?')) return; W.memberId = b.dataset.wlaOpen; W.dirty = false; await loadWlaEditor(W.memberId); $('#wlaEditor').scrollIntoView({behavior:'smooth', block:'start'}); });
}
function openWlaParams(p) {
  const pd = p.periodDays || {};
  const f = (id, label, val, hint, step) => `<label class="f">${label}${hint ? `<span class="h">${hint}</span>` : ''}<input id="${id}" type="number" step="${step || 1}" value="${val}"></label>`;
  openDrawer(`<div class="row spread"><h2>Parameter rumus FTE</h2><button class="btn sm ghost" id="drawerClose" type="button">Tutup</button></div>
  <p class="small muted">FTE = Σ(Frek × Time × hari/tahun ÷ hari periode) ÷ (hari/tahun × menit/hari × (1 − allowance)). Perubahan berlaku untuk semua anggota dan rekap; tercatat di riwayat.</p>
  <div class="grid3">${f('wpDays', 'Hari kerja per tahun', p.daysPerYear, 'bawaan 264')}${f('wpMin', 'Menit kerja per hari', p.minutesPerDay, 'bawaan 480 (8 jam)')}${f('wpAllow', 'Allowance (%)', p.allowancePct, 'istirahat, kelelahan; bawaan 10', 0.5)}${f('wpUnder', 'Batas Underload (FTE <)', p.thUnder, 'bawaan 1,00', 0.01)}${f('wpOver', 'Batas Overload (FTE >)', p.thOver, 'bawaan 1,28', 0.01)}<label class="f">Deadline pengisian<input id="wpDeadline" type="date" value="${esc(p.deadline || '')}"></label></div>
  <h3 class="small b" style="margin-top:12px">Hari per periode</h3><div class="grid3">${PERIODS.map(k => f('wp_' + k, k, pd[k] ?? '', '', 0.5)).join('')}</div>
  <div class="grid2" style="margin-top:8px"><label class="f">Departemen (di form Excel)<input id="wpDept" type="text" value="${esc(p.department || '')}"></label><label class="f">Category (di form Excel)<input id="wpCat" type="text" value="${esc(p.category || '')}"></label></div>
  <div class="row" style="margin-top:14px"><button class="btn" id="wpSave" type="button">Simpan parameter</button><button class="btn ghost" id="wpReset" type="button">Kembalikan bawaan</button></div>`);
  const save = async body => { try { await api('/wla/params', {method:'PUT', body}); toast('Parameter tersimpan'); closeDrawer(); renderWla(); } catch (e) { toast(e.message, true); } };
  $('#wpSave').onclick = () => { const periodDays = {}; PERIODS.forEach(k => { const v = parseFloat($('#wp_' + k).value); if (v) periodDays[k] = v; }); save({daysPerYear: +$('#wpDays').value, minutesPerDay: +$('#wpMin').value, allowancePct: +$('#wpAllow').value, thUnder: +$('#wpUnder').value, thOver: +$('#wpOver').value, deadline: $('#wpDeadline').value, periodDays, department: $('#wpDept').value, category: $('#wpCat').value}); };
  $('#wpReset').onclick = () => { if (confirm('Kembalikan ke bawaan (264 hari, 480 menit, allowance 10%, 1,00–1,28, Daily 1 · Weekly 5 · Monthly 22 · Quarterly 52 · Semesterly 132 · Yearly 264)?')) save({daysPerYear: 264, minutesPerDay: 480, allowancePct: 10, thUnder: 1, thOver: 1.28, periodDays: {Daily: 1, Weekly: 5, Monthly: 22, Quarterly: 52, Semesterly: 132, Yearly: 264}}); };
}
async function loadWlaEditor(mid) {
  try { W.doc = await api(wlaReader() && mid !== A().id ? `/wla/members/${mid}` : '/wla/me'); } catch (e) { $('#wlaEditor').innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  W.loadedFor = mid; W.dirty = false; drawWla();
  const bk = wlaBackupRead();
  const norm = ts => JSON.stringify((ts || []).filter(t => (t.activity || '').trim() || (t.process || '').trim() || (t.deliverable || '').trim()).map(t => [(t.process || '').trim(), (t.activity || '').trim(), (t.deliverable || '').trim(), +t.freq || 0, +t.minutes || 0, t.period || 'Daily']));
  if (bk && norm(bk.tasks) === norm(W.doc.tasks)) { wlaBackupClear(); }
  else if (bk && $('#wlaSave')) {
    wlaMsg(`💾 Ada isian yang belum tersimpan ke server (${new Date(bk.at).toLocaleString('id-ID', {dateStyle:'medium', timeStyle:'short'})}). <button class="btn sm" id="wlaRestore" type="button">Pulihkan</button> <button class="btn sm ghost" id="wlaDiscard" type="button">Buang</button>`, 'warn');
    $('#wlaRestore').onclick = () => { W.doc = {...W.doc, tasks: bk.tasks}; drawWla(); W.dirty = true; wlaMsg('Isian dipulihkan — menyimpan draft…', 'ok'); wlaAutosave(0); };
    $('#wlaDiscard').onclick = () => { wlaBackupClear(); wlaMsg(''); };
  }
}
function wlaAutosave(delay) {
  clearTimeout(W.timer);
  W.timer = setTimeout(async () => {
    if (!W.dirty || W.saving || !$('#wlaSave')) return;
    const st = (W.doc || {}).status; if (st === 'submitted' || st === 'reviewed') return;  // sudah dikirim: simpan hanya lewat tombol
    const tasks = collectWla().filter(t => t.activity.trim() || t.process.trim() || (t.deliverable || '').trim());
    if (!tasks.length) return;
    W.saving = true;
    try { const own = W.memberId === A().id; const doc = await api(own ? '/wla/me' : `/wla/members/${W.memberId}`, {method:'PUT', body:{tasks, status:'draft'}}); W.dirty = false; W.savedAt = Date.now(); wlaBackupClear(); W.doc = {...W.doc, ...doc, params: W.doc.params}; const el = $('#wlaSavedAt'); if (el) el.textContent = 'Tersimpan otomatis ' + new Date().toLocaleTimeString('id-ID', {hour:'2-digit', minute:'2-digit'}); }
    catch (e) { wlaMsg('Belum tersimpan ke server: ' + esc(e.message) + ' — isian tetap aman di perangkat ini.', 'err'); }
    finally { W.saving = false; }
  }, delay == null ? 2500 : delay);
}
function groupTasks(tasks) { const g = []; for (const t of tasks) { let x = g.find(y => y.process === t.process); if (!x) { x = {process: t.process, acts: []}; g.push(x); } x.acts.push(t); } return g; }
function collectWla() { const tasks = []; $$('#wlaEditor .wla-proc').forEach(pr => { const process = $('.pname', pr).value.trim(); $$('.wla-act', pr).forEach(a => tasks.push({process, activity: $('[data-f=activity]', a).value, deliverable: $('[data-f=deliverable]', a).value, freq: $('[data-f=freq]', a).value, minutes: $('[data-f=minutes]', a).value, period: $('[data-f=period]', a).value, remark: ''})); }); return tasks; }
function drawWla() {
  const d = W.doc, p = d.params, m = S.state.team.find(x => x.id === W.memberId) || me();
  const own = W.memberId === A().id, readonly = (!own && !priv()) || isHr();
  const groups = groupTasks(d.tasks); if (!groups.length) groups.push({process: '', acts: [{activity: '', deliverable: '', freq: 1, minutes: 30, period: 'Daily'}]});
  const f = fteCalc(d.tasks, p);
  const stLbl = {draft:'Draft', submitted:'Dikirim ke Leader', reviewed:'Direview Leader'}[d.status] || 'Belum diisi';
  $('#wlaEditor').innerHTML = `<div class="row spread" style="margin:6px 0 8px"><div><b>${esc(m ? m.name : '')}</b> <span class="muted small">${esc(m ? m.role : '')}</span> · <span class="pill g">${stLbl}</span>${d.updatedAt ? `<span class="tiny muted"> · ${(d.updatedAt || '').slice(0, 10)} oleh ${esc(d.updatedBy || '')}</span>` : ''}</div><div id="wlaFte"><span class="fte ${f.label}">FTE ${f.fte} · ${f.label}</span> <span class="tiny muted">${fmtN(f.annual)} menit/tahun ≈ ${f.hours} jam/hari</span></div></div>
  <div id="wlaMsg" class="wla-msg hidden"></div>
  <div class="howto">
    <div class="howto-head"><b>Cara mengisi tiap baris</b><a href="#sec-guide" id="wlaHelp2">Panduan lengkap →</a></div>
    <div class="howto-grid">
      <div class="howto-def"><span class="k">Frek</span><span>berapa kali dikerjakan dalam satu periode</span></div>
      <div class="howto-def"><span class="k">Time</span><span>menit untuk <u>satu kali</u> pengerjaan</span></div>
      <div class="howto-def"><span class="k">Periode</span><span>satuan Frek: Daily · Weekly · Monthly …</span></div>
    </div>
    <div class="howto-ex">
      <div><span class="muted">Report event bulanan, 1× sebulan, 90 menit</span><b>Frek 1 · Time 90 · Monthly</b></div>
      <div><span class="muted">Balas DM, 5× sehari, 10 menit tiap kali</span><b>Frek 5 · Time 10 · Daily</b></div>
    </div>
    <div class="howto-tip">Cek angka <b>≈ jam/th</b> di ujung baris — kalau mustahil, biasanya Time terisi total, bukan per sekali. FTE = total menit setahun ÷ ${fmtN(f.avail)} menit tersedia.</div>
  </div>
  ${own ? `<details style="margin-bottom:10px"><summary>Saran dari laporan harian 30 hari</summary><div id="wlaSugg" class="sugg" style="margin-top:8px"><span class="tiny muted">memuat…</span></div></details>` : ''}
  <div id="wlaProcs">${groups.map((g, gi) => procHtml(g, gi, readonly)).join('')}</div>
  ${readonly ? `<div class="row" style="margin-top:12px"><button class="btn ghost" id="wlaXlsxRo" type="button">Unduh form Excel (HR)</button></div>` : `<div class="row" style="margin-top:8px"><button class="btn sm ghost" id="wlaAddProc" type="button">+ Process</button></div>
  <div class="row" style="margin-top:12px"><button class="btn" id="wlaSave" type="button">Simpan draft</button>${own ? '<button class="btn sec" id="wlaSubmit" type="button">Kirim ke Leader</button>' : '<button class="btn sec" id="wlaReview" type="button">Tandai direview</button>'}<button class="btn ghost" id="wlaXlsx" type="button">Unduh form Excel (HR)</button><span class="tiny muted" id="wlaSavedAt">${own && (!d.status || d.status === 'draft') ? 'Otomatis tersimpan saat mengetik' : ''}</span></div>`}`;
  const ed = $('#wlaEditor');
  if (!readonly && d.incomplete && d.incomplete.length && d.tasks.length) { const rows = $$('#wlaEditor .wla-act'); d.incomplete.forEach(n => rows[n - 1] && rows[n - 1].classList.add('warn')); }
  ed.oninput = e => { W.dirty = true; if (!readonly) { wlaBackup(collectWla()); wlaAutosave(); } const row = e.target && e.target.closest && e.target.closest('.wla-act'); if (row) { const P = {Daily:1, Weekly:5, Monthly:22, Quarterly:52, Semesterly:132, Yearly:264}; const g = f => $('[data-f=' + f + ']', row).value; const yr = Math.round((+g('freq') || 0) * (+g('minutes') || 0) * (264 / (P[g('period')] || 1)) / 60); $('.wl-yr', row).textContent = '≈ ' + fmtN(yr) + ' jam/th'; } const f2 = fteCalc(collectWla().filter(t => t.activity), p); $('#wlaFte').innerHTML = `<span class="fte ${f2.label}">FTE ${f2.fte} · ${f2.label}</span> <span class="tiny muted">${fmtN(f2.annual)} menit/tahun ≈ ${f2.hours} jam/hari</span>`; };
  ed.onclick = e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.addact !== undefined) { const pr = b.closest('.wla-proc'); $('.acts', pr).insertAdjacentHTML('beforeend', actHtml({activity:'', deliverable:'', freq:1, minutes:30, period:'Daily'}, false)); W.dirty = true; }
    if (b.dataset.delact !== undefined) { b.closest('.wla-act').remove(); W.dirty = true; ed.oninput(); }
    if (b.dataset.delproc !== undefined) { if (confirm('Hapus process beserta aktivitasnya?')) { b.closest('.wla-proc').remove(); W.dirty = true; ed.oninput(); } }
  };
  if ($('#wlaXlsxRo')) $('#wlaXlsxRo').onclick = () => download(`/api/wla/export?memberId=${W.memberId}`);
  if (!readonly) {
    $('#wlaAddProc').onclick = () => { $('#wlaProcs').insertAdjacentHTML('beforeend', procHtml({process:'', acts:[{activity:'', deliverable:'', freq:1, minutes:30, period:'Daily'}]}, 99, false)); W.dirty = true; };
    const save = async status => { clearTimeout(W.timer); const tasks = collectWla().filter(t => t.activity.trim() || t.process.trim() || (t.deliverable || '').trim()); $$('#wlaEditor .wla-act.bad').forEach(x => x.classList.remove('bad'));
      if (status !== 'draft') { const bad = tasks.map((t, i) => (!t.process.trim() || !t.activity.trim() || !(+t.freq > 0) || !(+t.minutes > 0)) ? i : -1).filter(i => i >= 0); if (bad.length) { const rows = $$('#wlaEditor .wla-act').filter(r => $('[data-f=activity]', r).value.trim() || $('.pname', r.closest('.wla-proc')).value.trim() || $('[data-f=deliverable]', r).value.trim()); bad.forEach(i => rows[i] && rows[i].classList.add('bad')); rows[bad[0]] && rows[bad[0]].scrollIntoView({behavior:'smooth', block:'center'}); wlaMsg(`⚠️ ${bad.length} baris belum lengkap (ditandai merah): Process, Activity, Frek &gt; 0 dan Time &gt; 0 wajib diisi sebelum dikirim. Draft Anda tetap tersimpan.`, 'err'); wlaAutosave(0); return; } }
      W.saving = true;
      try { const url = own ? '/wla/me' : `/wla/members/${W.memberId}`; const doc = await api(url, {method:'PUT', body:{tasks, status}}); W.doc = {...doc, params: doc.params || p}; W.dirty = false; W.savedAt = Date.now(); wlaBackupClear(); toast(status === 'submitted' ? 'Terkirim ke Leader' : status === 'reviewed' ? 'Ditandai direview' : 'Draft tersimpan'); drawWla(); wlaMsg(status === 'draft' ? `✅ Draft tersimpan (${tasks.length} aktivitas). ${(W.doc.incomplete || []).length ? (W.doc.incomplete.length + ' baris masih belum lengkap — lengkapi sebelum kirim.') : 'Semua baris lengkap — siap dikirim ke Leader.'}` : status === 'submitted' ? '✅ Terkirim ke Leader.' : '✅ Ditandai direview.', 'ok'); if (priv()) renderWlaSummary(); }
      catch (e) { wlaMsg('❌ Gagal menyimpan: ' + esc(e.message) + '. Isian masih ada di layar dan tersimpan di perangkat ini — coba lagi.', 'err'); toast(e.message, true); }
      finally { W.saving = false; } };
    $('#wlaSave').onclick = () => save('draft');
    if ($('#wlaSubmit')) $('#wlaSubmit').onclick = () => { if (confirm('Kirim daftar tugas ini ke Leader untuk pelaporan HR?')) save('submitted'); };
    if ($('#wlaReview')) $('#wlaReview').onclick = () => save('reviewed');
    $('#wlaXlsx').onclick = () => { if (W.dirty) toast('Simpan dulu agar Excel memuat perubahan terbaru', true); download(`/api/wla/export?memberId=${W.memberId}`); };
  }
  if (own) api('/wla/suggest?days=30').then(sg => { const el = $('#wlaSugg'); if (!el) return; el.innerHTML = sg.suggestions.length ? sg.suggestions.map(s => `<button type="button" data-sugg="${esc(JSON.stringify(s))}" title="${s.count}× dalam ${s.reports} laporan">${esc(s.activity)} <span class="muted">· ${s.count}× · ${s.period}</span></button>`).join('') : '<span class="tiny muted">Belum ada activity berulang di laporan 30 hari.</span>';
    $$('[data-sugg]', el).forEach(b => b.onclick = () => { const s = JSON.parse(b.dataset.sugg); const last = $$('#wlaProcs .wla-proc').pop(); if (!last) return; $('.acts', last).insertAdjacentHTML('beforeend', actHtml({activity: s.activity, deliverable: '', freq: s.freq, minutes: 30, period: s.period}, false)); b.remove(); W.dirty = true; ed.oninput(); }); }).catch(() => {});
}
function procHtml(g, gi, ro) { return `<div class="wla-proc"><div class="ph"><span class="tiny muted b">PROCESS</span><input class="pname" type="text" value="${esc(g.process)}" placeholder="scope kerja umum, mis. Reporting / Produksi Konten / Brief" ${ro ? 'readonly' : ''}>${ro ? '' : '<button class="x" data-delproc type="button" title="Hapus process">✕</button>'}</div><div class="acts">${g.acts.map(a => actHtml(a, ro)).join('')}</div>${ro ? '' : '<button class="btn sm ghost" data-addact type="button" style="margin-top:6px">+ Activity</button>'}</div>`; }
function actHtml(a, ro) { const r = ro ? 'readonly' : ''; const yr = (p => Math.round((+a.freq || 0) * (+a.minutes || 0) * (264 / (p[a.period] || 1)) / 60))({Daily:1, Weekly:5, Monthly:22, Quarterly:52, Semesterly:132, Yearly:264});
  return `<div class="wla-act">
    <label class="wl"><span>Activity <i>kegiatan nyata yang dikerjakan</i></span><input data-f="activity" type="text" value="${esc(a.activity)}" placeholder="mis. Report event bulan November" ${r}></label>
    <label class="wl"><span>Deliverable <i>hasilnya tersimpan di mana</i></span><input data-f="deliverable" type="text" value="${esc(a.deliverable || '')}" placeholder="mis. Google Slides / Drive / Sheet" ${r}></label>
    <label class="wl"><span>Frek <i>kali per periode</i></span><input data-f="freq" type="number" min="0.5" step="0.5" value="${a.freq}" placeholder="1" ${r}></label>
    <label class="wl"><span>Time <i>menit / 1× kerja</i></span><input data-f="minutes" type="number" min="1" step="5" value="${a.minutes}" placeholder="60" ${r}></label>
    <label class="wl"><span>Periode <i>satuan Frek</i></span><select data-f="period" ${ro ? 'disabled' : ''}>${PERIODS.map(p => `<option ${p === a.period ? 'selected' : ''}>${p}</option>`).join('')}</select></label>
    <div class="wl-end"><span class="wl-yr" title="perkiraan jam per tahun">≈ ${fmtN(yr)} jam/th</span>${ro ? '' : '<button class="x" data-delact type="button" title="Hapus aktivitas">✕</button>'}</div></div>`; }

// ----- Panduan tabs + step animation
$$('#guideTabs button').forEach(b => b.onclick = () => { $$('#guideTabs button').forEach(x => x.classList.toggle('on', x === b)); $$('.gtab').forEach(t => t.classList.toggle('hidden', t.dataset.tab !== b.dataset.tab)); if (b.dataset.tab === 'mulai') animateSteps(); if (b.dataset.tab === 'wla') animateWg(); });
function animateWg() { $$('.wg-step').forEach((el, i) => { el.classList.remove('in'); setTimeout(() => el.classList.add('in'), 100 + i * 140); }); }
function openGuideTab(tab) { $$('#guideTabs button').forEach(x => x.classList.toggle('on', x.dataset.tab === tab)); $$('.gtab').forEach(t => t.classList.toggle('hidden', t.dataset.tab !== tab)); if (tab === 'wla') animateWg(); if (tab === 'mulai') animateSteps(); }
$('#wlaHelp').onclick = e => { e.preventDefault(); showSection('sec-guide', true); openGuideTab('wla'); };
document.addEventListener('click', e => { if (e.target.id === 'wlaHelp2') { e.preventDefault(); showSection('sec-guide', true); openGuideTab('wla'); } }, true);
function animateSteps() { const li = $$('.steps-anim li'); li.forEach((el, i) => { el.classList.remove('in'); setTimeout(() => el.classList.add('in'), 120 + i * 160); }); }
// highlight the step matching the demo phase (12 s loop)
setInterval(() => { const li = $$('.steps-anim li'); if (!li.length || $('#sec-guide').classList.contains('hidden')) return; const t = (((document.timeline && document.timeline.currentTime) || performance.now()) / 1000) % 12; const idx = t < 1 ? 0 : t < 4 ? 1 : t < 5 ? 2 : t < 6.6 ? 3 : t < 10.5 ? 4 : -1; li.forEach((el, i) => el.classList.toggle('now', i === idx)); }, 400);

// ----- personal reminder on login: low fill rate / WLA not submitted (once per day)
let selfAlertShown = false;
function renderSelfAlert() {
  const st = S.state, sa = st.selfAlert; if (!sa || !mustReport() || isHr()) return;
  const low = sa.lowFill, wlaMissing = sa.wla && sa.wla.status !== 'submitted' && sa.wla.status !== 'reviewed';
  // slim banner on the form, always while the condition holds
  const bar = $('#selfBanner');
  if (bar) { const parts = []; if (low) parts.push(`📉 Pengisian Anda rendah: ${low.reasons.filter(x => x.includes('lapor') || x.includes('hari:')).join(' · ')}`); if (wlaMissing) parts.push(`📋 WLA HR ${sa.wla.status === 'empty' ? 'belum diisi' : 'belum dikirim ke Leader'}${sa.wla.deadline ? ' (deadline ' + fmtID(sa.wla.deadline, true) + ')' : ''} — <a href="#sec-wla">isi sekarang</a>`); bar.innerHTML = parts.join('<br>'); bar.classList.toggle('hidden', !parts.length); }
  if (selfAlertShown || (!low && !wlaMissing)) return;
  const key = 'dt_selfalert_' + A().id; if (localStorage.getItem(key) === st.today) return;
  selfAlertShown = true; localStorage.setItem(key, st.today);
  const items = [];
  if (low) items.push(`<div class="news-item ann"><h4>📉 Tingkat pengisian Daily Tracker Anda rendah</h4><ul>${low.reasons.filter(x => x.includes('lapor') || x.includes('hari:')).map(x => `<li>${esc(x)}</li>`).join('')}${low.pct30 != null ? `<li>30 hari terakhir: ${low.pct30}% terisi (ambang ${sa.params.lowPct}%)</li>` : ''}</ul><p class="small" style="margin:6px 0 0">Laporan hanya bisa diisi untuk hari ini (sebelum ${st.settings.deadline.replace(':', '.')} WIB). Leader & Manager juga menerima daftar ini setiap pagi.</p><div class="row" style="margin-top:8px"><a class="btn sm" href="#sec-form">Isi laporan hari ini</a></div></div>`);
  if (wlaMissing) items.push(`<div class="news-item"><h4>📋 WLA HR ${sa.wla.status === 'empty' ? 'belum diisi' : 'masih draft — belum dikirim ke Leader'}</h4><p class="small" style="margin:4px 0 0">Daftar tugas rutin Anda (Process → Activities, frekuensi, menit, periode) dipakai HR untuk mengukur beban kerja.${sa.wla.deadline ? ' Deadline: <b>' + fmtID(sa.wla.deadline) + '</b>.' : ''} Ada tombol "Saran dari laporan harian" supaya cepat.</p><div class="row" style="margin-top:8px"><a class="btn sm" href="#sec-wla">${sa.wla.status === 'empty' ? 'Isi WLA sekarang' : 'Lanjutkan & kirim WLA'}</a><a class="btn sm ghost" href="#sec-guide" id="selfWlaHelp">Cara mengisi</a></div></div>`);
  $('#selfAlert').innerHTML = `<div class="sheet-bg" id="selfBg"><div class="sheet"><h2>Pengingat untuk ${esc(A().name)}</h2><p class="small muted" style="margin:4px 0 8px">Muncul sekali sehari selama masih ada yang perlu dikejar.</p>${items.join('')}<div class="row spread" style="margin-top:14px"><span class="tiny muted">Bukan hukuman — supaya tidak tertinggal.</span><button class="btn ghost" id="selfOk" type="button">Nanti</button></div></div></div>`;
  const close = () => { $('#selfAlert').innerHTML = ''; };
  $('#selfOk').onclick = close;
  $$('#selfAlert a[href^="#sec-"]').forEach(a => a.addEventListener('click', e => { e.preventDefault(); const id = a.getAttribute('href').slice(1); close(); showSection(id, true); if (a.id === 'selfWlaHelp') openGuideTab('wla'); }));
}

// ----- "Yang baru" (changelog + pengumuman), shown once after login
let newsShown = false;
function renderNews() {
  const st = S.state;
  const all = $('#newsAll');
  const anns = (st.announcements || []).slice().sort((a, b) => b.publishedAt.localeCompare(a.publishedAt));
  const annHtml = anns.map(a => `<div class="news-item ann"><h4>${esc(a.title || 'Pengumuman')}</h4><div class="d">${esc(a.publishedAt.slice(0, 10))} · ${esc(a.createdBy)}</div><p style="margin:4px 0 0;font-size:.88rem;white-space:pre-wrap">${esc(a.text)}</p></div>`).join('');
  const logHtml = (st.changelog || []).map(c => `<div class="news-item"><h4>${esc(c.title)}</h4><div class="d">${esc(c.date)}</div><ul>${c.items.map(i => `<li>${esc(i)}</li>`).join('')}</ul></div>`).join('');
  all.innerHTML = (annHtml || logHtml) ? (annHtml ? '<div class="small b" style="margin-top:6px">Pengumuman</div>' + annHtml : '') + (logHtml ? '<div class="small b" style="margin-top:10px">Pembaruan aplikasi</div>' + logHtml : '') : '<p class="muted small">Belum ada pembaruan.</p>';
  if (!isMember() || newsShown) return;
  if ($('#selfAlert').innerHTML) { const once = () => { setTimeout(() => { if (!$('#selfAlert').innerHTML) renderNews(); }, 400); }; $('#selfOk') && $('#selfOk').addEventListener('click', once); $$('#selfAlert a').forEach(a => a.addEventListener('click', once)); return; }
  const fresh = (st.changelog || []).filter(c => c.id > (st.changelogSeen || 0));
  const freshAnn = anns.filter(a => a.publishedAt > (st.announceSeenAt || '') && a.createdBy !== A().name);
  if (!fresh.length && !freshAnn.length) return;
  newsShown = true;
  const html = `<div class="sheet-bg" id="newsBg"><div class="sheet">${freshAnn.length ? `<h2>Pengumuman</h2>${freshAnn.map(a => `<div class="news-item ann"><h4>${esc(a.title || 'Pengumuman')}</h4><div class="d">${esc(a.publishedAt.slice(0, 10))} · ${esc(a.createdBy)}</div><p style="margin:4px 0 0;font-size:.88rem;white-space:pre-wrap">${esc(a.text)}</p></div>`).join('')}` : ''}${fresh.length ? `<h2 style="${freshAnn.length ? 'margin-top:14px' : ''}">Yang baru di Daily Tracker</h2><p class="small muted" style="margin:4px 0 6px">Perubahan sejak terakhir Anda membukanya.</p>${fresh.map(c => `<div class="news-item"><h4>${esc(c.title)}</h4><div class="d">${esc(c.date)}</div><ul>${c.items.map(i => `<li>${esc(i)}</li>`).join('')}</ul></div>`).join('')}` : ''}<div class="row spread" style="margin-top:14px"><a href="#sec-guide" class="small b red" id="newsAllLink">Lihat semua di Panduan</a><button class="btn" id="newsOk" type="button">Mengerti</button></div></div></div>`;
  $('#news').innerHTML = html;
  const seen = async () => { $('#news').innerHTML = ''; try { await api('/auth/changelog-seen', {method:'POST', body:{id: Math.max(0, ...fresh.map(c => c.id)), announceAt: freshAnn.map(a => a.publishedAt).sort().pop() || null}}); S.state.changelogSeen = Math.max(S.state.changelogSeen || 0, ...fresh.map(c => c.id)); } catch (e) {} };
  $('#newsOk').onclick = seen;
  $('#newsAllLink').onclick = e => { e.preventDefault(); seen(); showSection('sec-guide', true); openGuideTab('baru'); };
}
// ----- announcements (panel)
function renderAnn() {
  const anns = (S.state.announcements || []).slice().sort((a, b) => b.publishedAt.localeCompare(a.publishedAt));
  $('#annList').innerHTML = anns.length ? anns.map(a => `<div class="row small" style="border-bottom:1px solid var(--line);padding:4px 0"><b>${esc(a.title || 'Pengumuman')}</b><span class="muted">${esc(a.publishedAt.slice(0, 10))}</span><span class="grow" style="white-space:pre-wrap">${esc(a.text.slice(0, 120))}${a.text.length > 120 ? '…' : ''}</span><button class="btn sm ghost" data-delann="${esc(a.id)}" type="button">Hapus</button></div>`).join('') : '<p class="muted small">Belum ada pengumuman.</p>';
  $$('[data-delann]').forEach(b => b.onclick = async () => { if (!confirm('Hapus pengumuman ini?')) return; try { await api('/announcements/' + b.dataset.delann, {method:'DELETE'}); load(); } catch (e) { toast(e.message, true); } });
}
$('#formAnn').onsubmit = async e => { e.preventDefault(); try { await api('/announcements', {method:'POST', body:{title: $('#annTitle').value, text: $('#annText').value}}); $('#annTitle').value = ''; $('#annText').value = ''; toast('Pengumuman terbit'); load(); } catch (err) { toast(err.message, true); } };

// ----- leave requests
const LR_ST = {pending:'Menunggu', approved:'Disetujui', rejected:'Ditolak', cancelled:'Dibatalkan'};
const lrWhen = r => fmtID(r.from, true) + (r.to !== r.from ? ' – ' + fmtID(r.to, true) : '');
function renderLeaveRequests() {
  const st = S.state, rows = st.leaveRequests || [];
  if (mustReport()) {
    $('#lrType').innerHTML = S.meta.leaveTypes.map(t => `<option>${t}</option>`).join('');
    if (!$('#lrFrom').value) $('#lrFrom').value = st.today;
    $('#leaveReqMine').innerHTML = rows.length ? rows.map(r => `<div class="row small" style="border-top:1px solid var(--line);padding:5px 0"><span class="pill ${r.status === 'approved' ? 'ontrack' : r.status === 'rejected' ? 'blocked' : r.status === 'pending' ? 'delay' : 'g'}">${LR_ST[r.status]}</span><b>${esc(r.type)}</b> ${lrWhen(r)}${r.note ? ` <span class="muted">· ${esc(r.note)}</span>` : ''}${r.decisionNote ? ` <span class="muted">· ${esc(r.decidedBy)}: ${esc(r.decisionNote)}</span>` : ''}${r.status === 'pending' ? `<button class="btn sm ghost" data-lrcancel="${esc(r.id)}" type="button" style="margin-left:auto">Batalkan</button>` : ''}</div>`).join('') : '';
    if (rows.some(r => r.status === 'pending')) $('#leaveReqBox').open = true;
  }
  if (priv()) {
    const pend = rows.filter(r => r.status === 'pending');
    $('#leaveReqPanel').innerHTML = `<h3>Pengajuan cuti / izin ${pend.length ? `<span class="pill delay">${pend.length} menunggu</span>` : ''}</h3>` + (pend.length ? pend.map(r => `<div class="row small" style="border-top:1px solid var(--line);padding:6px 0"><b>${esc(r.name)}</b> <span>${esc(r.type)} · ${lrWhen(r)}</span>${r.note ? `<span class="muted">· ${esc(r.note)}</span>` : ''}<span class="tiny muted">diajukan ${(r.createdAt || '').slice(0, 10)}</span><span class="row" style="margin-left:auto"><button class="btn sm" data-lrdec="${esc(r.id)}" data-ok="1" type="button">Setujui</button><button class="btn sm ghost" data-lrdec="${esc(r.id)}" data-ok="0" type="button">Tolak</button></span></div>`).join('') : '<p class="small muted" style="margin:0">Tidak ada pengajuan yang menunggu. Anggota mengajukan dari bagian Isi laporan → "Ajukan cuti / izin".</p>');
    const nav = $('#nav button[data-id=sec-panel]'); if (nav) nav.innerHTML = 'Panel' + (pend.length ? ` <span class="pill delay" style="padding:1px 6px;font-size:.65rem">${pend.length}</span>` : '');
  }
}
document.addEventListener('click', async e => {
  const cb = e.target.closest('[data-lrcancel]'); if (cb) { if (!confirm('Batalkan pengajuan ini?')) return; try { await api(`/leave-requests/${cb.dataset.lrcancel}/cancel`, {method:'POST'}); toast('Pengajuan dibatalkan'); load(); } catch (err) { toast(err.message, true); } return; }
  const db = e.target.closest('[data-lrdec]'); if (db) { const ok = db.dataset.ok === '1'; const note = ok ? '' : (prompt('Alasan penolakan (opsional):') ?? null); if (!ok && note === null) return; try { await api(`/leave-requests/${db.dataset.lrdec}/decide`, {method:'POST', body:{approve: ok, note}}); toast(ok ? 'Disetujui — hari cuti tercatat' : 'Ditolak'); load(); } catch (err) { toast(err.message, true); } }
});
$('#formLeaveReq').onsubmit = async e => { e.preventDefault(); try { await api('/leave-requests', {method:'POST', body:{from: $('#lrFrom').value, to: $('#lrTo').value || $('#lrFrom').value, type: $('#lrType').value, note: $('#lrNote').value}}); toast('Pengajuan terkirim ke Leader'); $('#lrNote').value = ''; $('#lrTo').value = ''; load(); } catch (err) { toast(err.message, true); } };

// delegated clicks for report cards (team, mine, drawer)
document.addEventListener('click', e => {
  const ed = e.target.closest('[data-edit]'); if (ed) { const r = (S.state.reports.concat(S.mine || [])).find(x => x.id === ed.dataset.edit); if (r) startEdit(r); return; }
  const w = e.target.closest('[data-window]'); if (w) openWindow(w.dataset.window);
});
// resize + in-page section links
window.addEventListener('resize', () => { if (S.state) { renderTrends(); updateFab(); } });
document.addEventListener('click', e => { const a = e.target.closest('a[href^="#sec-"]'); if (a) { e.preventDefault(); showSection(a.getAttribute('href').slice(1), true); } });

boot().catch(e => { toast('Gagal memuat: ' + e.message, true); showLogin(); });
})();
