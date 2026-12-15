/* CRK "Yang baru" + "Log aktivitas" — widget standar semua app crkgroup.app (15 Des 2026).
 * Satu file, tanpa framework. Dipasang lewat <script src="/crk-notif.js" defer data-...>.
 * data-auth     : "cookie" (bawaan) | "ls:KEY" | "ls:KEY.field" | "ss:KEY" — sumber token Bearer.
 * data-routing  : "path" (bawaan) | "hash".
 * data-mount    : selector CSS tempat lonceng diselipkan (elemen pertama yang ada). Kosong = lonceng melayang.
 * data-pos      : posisi lonceng melayang, mis. "top:10px;right:12px" (bawaan bottom:88px;right:16px).
 * data-icon     : "spark" bila app sudah punya lonceng notifikasi sendiri (ikon kilau, bukan lonceng).
 * data-api      : awalan API (bawaan /api/crk).
 * data-logout   : "server" bila backend app sendiri mencatat keluar (app berbasis cookie).
 * Elemen apa pun dengan atribut data-crk-open="update|log|ann" membuka panel di tab itu.
 */
(function () {
  'use strict';
  if (window.CRKNotif) return;
  var S = document.currentScript || {};
  var D = (S && S.dataset) || {};
  var API = D.api || '/api/crk';
  var ROUTING = D.routing || 'path';
  var AUTH = D.auth || 'cookie';
  try {
    var cssHref = (S.src || '/crk-notif.js').replace(/\.js(\?.*)?$/, '.css$1');
    if (!document.querySelector('link[data-crkn]')) document.head.appendChild(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: cssHref })).setAttribute('data-crkn', '');
  } catch (e) { /* */ }
  var cfg = null, data = null, lastPage = null, lastUser = null, bell = null, popupShown = {};

  // ---------- util ----------
  function el(tag, attrs, kids) {
    var e = document.createElement(tag);
    if (attrs) for (var k in attrs) {
      var v = attrs[k];
      if (v == null || v === false) continue;
      if (k === 'text') e.textContent = v;
      else if (k === 'class') e.className = v;
      else if (k.slice(0, 2) === 'on') e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    (kids || []).forEach(function (c) { if (c != null) e.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return e;
  }
  function token() {
    if (AUTH === 'cookie') return null;
    try {
      var m = AUTH.split(':'), store = m[0] === 'ss' ? sessionStorage : localStorage;
      var key = m.slice(1).join(':'), whole = store.getItem(key);
      if (whole) return whole.charAt(0) === '"' ? JSON.parse(whole) : whole; // kunci boleh berisi titik (mis. ipm.token)
      var parts = key.split('.');
      var raw = store.getItem(parts[0]);
      if (!raw) return null;
      if (parts.length > 1) {
        var o = JSON.parse(raw);
        for (var i = 1; i < parts.length && o; i++) o = o[parts[i]];
        return o || null;
      }
      if (raw.charAt(0) === '"') raw = JSON.parse(raw);
      return raw;
    } catch (e) { return null; }
  }
  function req(method, path, body, raw) {
    var h = { 'Accept': raw ? 'text/csv' : 'application/json' };
    var t = token();
    if (t) h['Authorization'] = 'Bearer ' + t;
    if (body !== undefined) h['Content-Type'] = 'application/json';
    return fetch(API + path, { method: method, headers: h, credentials: 'same-origin',
      body: body !== undefined ? JSON.stringify(body) : undefined }).then(function (r) {
      if (!r.ok) {
        return r.json().catch(function () { return {}; }).then(function (j) {
          var msg = (j && (j.detail || j.error || j.message)) || ('Gagal (' + r.status + ')');
          if (typeof msg !== 'string') msg = 'Isian belum lengkap atau salah format.';
          var err = new Error(msg); err.status = r.status; throw err;
        });
      }
      return raw ? r.blob() : r.json();
    });
  }
  function page() {
    var p = ROUTING === 'hash' ? (location.hash.replace(/^#!?/, '') || '/') : location.pathname;
    p = p.split('?')[0];
    if (p.charAt(0) !== '/') p = '/' + p;
    return p.replace(/[^A-Za-z0-9/_:.-]/g, '').slice(0, 80) || '/';
  }
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];
  function fmtDate(d) { var x = String(d || '').slice(0, 10).split('-'); return x.length === 3 ? (+x[2]) + ' ' + MONTHS[+x[1] - 1] + ' ' + x[0] : d; }
  function fmtAt(s) {
    if (!s) return '–';
    var d = new Date(s), w = new Date(d.getTime() + 7 * 3600e3);
    var hh = ('0' + w.getUTCHours()).slice(-2), mm = ('0' + w.getUTCMinutes()).slice(-2);
    return w.getUTCDate() + ' ' + MONTHS[w.getUTCMonth()] + ' ' + w.getUTCFullYear() + ', ' + hh + '.' + mm;
  }
  function todayWIB(offsetDays) { var w = new Date(Date.now() + 7 * 3600e3 - (offsetDays || 0) * 864e5); return w.toISOString().slice(0, 10); }
  function go(link) {
    if (!link) return;
    if (ROUTING === 'hash') { location.hash = '#' + link; return; }
    try { history.pushState({}, '', link); window.dispatchEvent(new PopStateEvent('popstate')); }
    catch (e) { location.assign(link); }
  }
  function toast(msg, bad) {
    var t = el('div', { class: 'crkn-toast' + (bad ? ' crkn-bad' : ''), role: 'status', text: msg });
    document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, 3500);
  }
  var KIND_LABEL = { 'masuk': 'Masuk', 'aktivasi': 'Aktivasi akun', 'gagal masuk': 'Gagal masuk', 'keluar': 'Keluar', 'halaman': 'Buka halaman', 'pengumuman': 'Pengumuman' };
  function pageLabel(p) { return (cfg && cfg.page_labels && cfg.page_labels[p]) || p; }

  // ---------- lonceng ----------
  var BELL_SVG = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path fill="currentColor" d="M12 22a2.5 2.5 0 0 0 2.45-2h-4.9A2.5 2.5 0 0 0 12 22Zm7-6V11a7 7 0 0 0-5.5-6.84V3.5a1.5 1.5 0 0 0-3 0v.66A7 7 0 0 0 5 11v5l-2 2v1h18v-1Z"/></svg>';
  var SPARK_SVG = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path fill="currentColor" d="M11 2l1.9 5.6L18.5 9.5l-5.6 1.9L11 17l-1.9-5.6L3.5 9.5l5.6-1.9Zm7.5 10l.95 2.55L22 15.5l-2.55.95L18.5 19l-.95-2.55L15 15.5l2.55-.95Z"/></svg>';
  function shown(n) {
    var p = n;
    while (p && p !== document.body && getComputedStyle(p).display === 'contents') p = p.parentElement;
    return !!p && p.getClientRects().length > 0;
  }
  function ensureBell() {
    if (!cfg || cfg.mode !== 'full') { if (bell) { bell.remove(); bell = null; } return; }
    if (!bell) {
      bell = el('button', { type: 'button', class: 'crkn-bell', 'aria-label': 'Yang baru', title: 'Yang baru', onclick: function () { open('update'); } });
      bell.innerHTML = D.icon === 'spark' ? SPARK_SVG : BELL_SVG;
      bell.appendChild(el('span', { class: 'crkn-badge', hidden: true }));
    }
    var host = null;
    (D.mount || '').split(',').some(function (sel) { sel = sel.trim(); host = sel ? document.querySelector(sel) : null; return !!host && shown(host); });
    if (host) {
      bell.classList.remove('crkn-float');
      if (bell.parentNode !== host) host.insertBefore(bell, host.firstChild);
    } else {
      bell.classList.add('crkn-float');
      if (D.pos) D.pos.split(';').forEach(function (kv) { var p = kv.split(':'); if (p[0] && p[1]) bell.style.setProperty(p[0].trim(), p[1].trim()); });
      if (bell.parentNode !== document.body) document.body.appendChild(bell);
    }
    var n = data ? data.unread : 0, b = bell.querySelector('.crkn-badge');
    b.hidden = !n; b.textContent = n > 9 ? '9+' : String(n || '');
    bell.setAttribute('aria-label', n ? 'Yang baru, ' + n + ' belum dibaca' : 'Yang baru');
  }
  function hideAll() { if (bell) { bell.remove(); bell = null; } }

  // ---------- modal dasar ----------
  var overlay = null, lastFocus = null;
  function closeOverlay() {
    if (!overlay) return;
    overlay.remove(); overlay = null;
    document.removeEventListener('keydown', onKey, true);
    if (lastFocus && lastFocus.focus) try { lastFocus.focus(); } catch (e) { /* */ }
  }
  function onKey(e) { if (e.key === 'Escape') { e.stopPropagation(); closeOverlay(); } }
  function showOverlay(box, label) {
    closeOverlay();
    lastFocus = document.activeElement;
    overlay = el('div', { class: 'crkn-ov', onclick: function (e) { if (e.target === overlay) closeOverlay(); } }, [box]);
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true'); box.setAttribute('aria-label', label);
    document.body.appendChild(overlay);
    document.addEventListener('keydown', onKey, true);
    var f = box.querySelector('button, [href], input, select, textarea');
    if (f) f.focus();
  }
  function itemCard(it, withOpen, onOpen) {
    return el('article', { class: 'crkn-item' + (it.read === false ? ' crkn-unread' : '') }, [
      el('div', { class: 'crkn-meta' }, [
        el('span', { class: 'crkn-tag' + (it.kind === 'Pengumuman' ? ' crkn-tag-ann' : ''), text: it.kind }),
        el('span', { text: fmtDate(it.date) + (it.by ? ' · ' + it.by : '') }),
        it.read === false ? el('span', { class: 'crkn-dot', 'aria-label': 'belum dibaca' }) : null]),
      el('h3', { text: it.title }),
      el('p', { text: it.body }),
      withOpen && it.link ? el('button', { type: 'button', class: 'crkn-link', text: 'Buka', onclick: function () { onOpen(it); } }) : null
    ]);
  }

  // ---------- pop-up setelah masuk ----------
  function maybePopup() {
    if (!data || !cfg || cfg.mode !== 'full' || !data.popup || !data.popup.length) return;
    var key = cfg.user.name + '|' + data.popup.join(',');
    if (popupShown[key] || overlay) return;
    popupShown[key] = true;
    var ids = data.popup, items = data.items.filter(function (i) { return ids.indexOf(i.id) >= 0; });
    var box = el('div', { class: 'crkn-box crkn-popup' }, [
      el('header', { class: 'crkn-head' }, [
        el('div', {}, [el('h2', { text: 'Yang baru di ' + cfg.app }), el('p', { class: 'crkn-sub', text: items.length + ' pembaruan belum dibaca' })]),
        el('button', { type: 'button', class: 'crkn-x', 'aria-label': 'Tutup', text: '×', onclick: snooze })]),
      el('div', { class: 'crkn-scroll' }, items.map(function (it) {
        return itemCard(it, true, function (x) { markRead(ids).then(function () { closeOverlay(); go(x.link); }); });
      })),
      el('footer', { class: 'crkn-foot' }, [
        el('button', { type: 'button', class: 'crkn-btn crkn-ghost', text: 'Ingatkan saat masuk berikutnya', onclick: snooze }),
        el('button', { type: 'button', class: 'crkn-btn', text: 'Sudah dibaca', onclick: function () { markRead(ids).then(closeOverlay); } })])
    ]);
    showOverlay(box, 'Yang baru');
    function snooze() { req('POST', '/updates/snooze', {}).catch(function () {}); closeOverlay(); }
  }
  function markRead(ids) {
    return req('POST', '/updates/read', { ids: ids }).then(function () {
      data.items.forEach(function (i) { if (ids.indexOf(i.id) >= 0) i.read = true; });
      data.unread = data.items.filter(function (i) { return !i.read; }).length;
      data.popup = [];
      ensureBell();
    }).catch(function (e) { toast(e.message, true); });
  }

  // ---------- panel ----------
  function open(tab) {
    if (!cfg) { refresh(true).then(function () { if (cfg) open(tab); }); return; }
    var tabs = [];
    if (cfg.mode === 'full') tabs.push(['update', 'Yang baru']);
    if (cfg.mode === 'full' && cfg.is_admin) tabs.push(['ann', 'Pengumuman']);
    if (cfg.can_view_log) tabs.push(['log', 'Log aktivitas']);
    if (!tabs.length) { toast('Log aktivitas hanya untuk Admin dan Manager.', true); return; }
    if (!tabs.some(function (t) { return t[0] === tab; })) tab = tabs[0][0];
    var body = el('div', { class: 'crkn-scroll crkn-panel-body' });
    var nav = el('nav', { class: 'crkn-tabs', role: 'tablist' }, tabs.map(function (t) {
      return el('button', { type: 'button', role: 'tab', 'aria-selected': t[0] === tab ? 'true' : 'false', 'data-t': t[0], text: t[0] === 'update' && data && data.unread ? t[1] + ' (' + data.unread + ')' : t[1],
        onclick: function () { show(t[0]); } });
    }));
    var box = el('div', { class: 'crkn-box crkn-panel' }, [
      el('header', { class: 'crkn-head' }, [el('h2', { text: cfg.app }), el('button', { type: 'button', class: 'crkn-x', 'aria-label': 'Tutup', text: '×', onclick: closeOverlay })]),
      nav, body]);
    showOverlay(box, cfg.app);
    show(tab);
    function show(t) {
      Array.prototype.forEach.call(nav.children, function (b) { b.setAttribute('aria-selected', b.getAttribute('data-t') === t ? 'true' : 'false'); });
      body.innerHTML = '';
      if (t === 'update') renderUpdates(body);
      else if (t === 'ann') renderAnn(body);
      else renderLog(body);
    }
  }

  function renderUpdates(body) {
    body.appendChild(el('p', { class: 'crkn-sub', text: 'Memuat…' }));
    req('GET', '/updates').then(function (d) {
      data = d; ensureBell(); body.innerHTML = '';
      var unread = d.items.filter(function (i) { return !i.read; }).map(function (i) { return i.id; });
      if (unread.length) body.appendChild(el('div', { class: 'crkn-row' }, [el('span', { class: 'crkn-sub', text: unread.length + ' belum dibaca' }),
        el('button', { type: 'button', class: 'crkn-btn crkn-ghost', text: 'Tandai semua dibaca', onclick: function () { markRead(unread).then(function () { renderUpdates(body); }); } })]));
      if (!d.items.length) body.appendChild(el('p', { class: 'crkn-empty', text: 'Belum ada pembaruan. Pembaruan fitur dan pengumuman Admin akan muncul di sini.' }));
      d.items.forEach(function (it) {
        body.appendChild(itemCard(it, true, function (x) { markRead([x.id]).then(function () { closeOverlay(); go(x.link); }); }));
      });
    }).catch(function (e) { body.innerHTML = ''; body.appendChild(el('p', { class: 'crkn-err', text: e.message })); });
  }

  function renderAnn(body) {
    var roleBoxes = Object.keys(cfg.roles || {}).map(function (r) {
      return el('label', { class: 'crkn-chk' }, [el('input', { type: 'checkbox', value: r }), ' ' + cfg.roles[r]]);
    });
    var fT = el('input', { id: 'crkn-t', maxlength: '120', required: true, autocomplete: 'off' });
    var fB = el('textarea', { id: 'crkn-b', rows: '4', maxlength: '1500', required: true });
    var fL = el('input', { id: 'crkn-l', placeholder: 'Opsional, mis. ' + (ROUTING === 'hash' ? '/pengaturan' : '/settings'), autocomplete: 'off' });
    var err = el('p', { class: 'crkn-err', role: 'alert' });
    var form = el('form', { class: 'crkn-form', onsubmit: function (e) {
      e.preventDefault(); err.textContent = '';
      var roles = roleBoxes.map(function (l) { return l.firstChild; }).filter(function (c) { return c.checked; }).map(function (c) { return c.value; });
      req('POST', '/announcements', { title: fT.value, body: fB.value, link: fL.value || null, roles: roles }).then(function () {
        toast('Pengumuman terkirim. Tampil saat pengguna masuk berikutnya.'); fT.value = ''; fB.value = ''; fL.value = '';
        roleBoxes.forEach(function (l) { l.firstChild.checked = false; }); list();
      }).catch(function (e2) { err.textContent = e2.message; });
    } }, [
      el('label', { for: 'crkn-t', text: 'Judul' }), fT,
      el('label', { for: 'crkn-b', text: 'Isi' }), fB,
      el('label', { for: 'crkn-l', text: 'Tautan ke halaman' }), fL,
      roleBoxes.length ? el('fieldset', {}, [el('legend', { text: 'Untuk peran (kosongkan = semua orang)' })].concat(roleBoxes)) : null,
      err, el('button', { type: 'submit', class: 'crkn-btn', text: 'Kirim pengumuman' })]);
    var listBox = el('div', {});
    body.appendChild(form);
    body.appendChild(el('h3', { class: 'crkn-h3', text: 'Pengumuman terkirim' }));
    body.appendChild(listBox);
    function list() {
      req('GET', '/updates').then(function (d) {
        data = d; ensureBell(); listBox.innerHTML = '';
        var anns = d.items.filter(function (i) { return i.kind === 'Pengumuman'; });
        if (!anns.length) listBox.appendChild(el('p', { class: 'crkn-empty', text: 'Belum ada pengumuman.' }));
        anns.forEach(function (a) {
          var card = itemCard(a, false);
          card.appendChild(el('button', { type: 'button', class: 'crkn-btn crkn-danger', text: 'Hapus pengumuman', onclick: function () {
            if (!window.confirm('Hapus pengumuman "' + a.title + '"? Pengumuman tidak tampil lagi ke siapa pun.')) return;
            req('DELETE', '/announcements/' + encodeURIComponent(a.id)).then(function () { toast('Pengumuman dihapus.'); list(); })
              .catch(function (e) { toast(e.message, true); });
          } }));
          listBox.appendChild(card);
        });
      }).catch(function (e) { listBox.textContent = e.message; });
    }
    list();
  }

  function renderLog(body) {
    var st = { sub: 'rows', kind: '', user: '', from: todayWIB(29), to: todayWIB(0) };
    var fK = el('select', { id: 'crkn-k' }, [el('option', { value: '', text: 'Semua jenis' })].concat((cfg.kinds || []).map(function (k) { return el('option', { value: k, text: KIND_LABEL[k] || k }); })));
    var fU = el('select', { id: 'crkn-u' }, [el('option', { value: '', text: 'Semua orang' })]);
    var fF = el('input', { type: 'date', id: 'crkn-f', value: st.from });
    var fTo = el('input', { type: 'date', id: 'crkn-to', value: st.to });
    var out = el('div', { class: 'crkn-logout' });
    var subNav = el('div', { class: 'crkn-seg', role: 'tablist' }, [['rows', 'Riwayat'], ['sum', 'Rekap per orang']].map(function (s) {
      return el('button', { type: 'button', role: 'tab', 'data-s': s[0], 'aria-selected': s[0] === st.sub ? 'true' : 'false', text: s[1], onclick: function () { st.sub = s[0]; sync(); load(); } });
    }));
    function sync() { Array.prototype.forEach.call(subNav.children, function (b) { b.setAttribute('aria-selected', b.getAttribute('data-s') === st.sub ? 'true' : 'false'); }); }
    function qs() {
      var q = [];
      if (st.kind && st.sub === 'rows') q.push('kind=' + encodeURIComponent(st.kind));
      if (st.user && st.sub === 'rows') q.push('user=' + encodeURIComponent(st.user));
      if (st.from) q.push('from=' + st.from);
      if (st.to) q.push('to=' + st.to);
      return q.length ? '?' + q.join('&') : '';
    }
    var filters = el('form', { class: 'crkn-filters', onsubmit: function (e) { e.preventDefault(); st.kind = fK.value; st.user = fU.value; st.from = fF.value; st.to = fTo.value; load(); } }, [
      el('label', {}, [el('span', { text: 'Jenis' }), fK]), el('label', {}, [el('span', { text: 'Orang' }), fU]),
      el('label', {}, [el('span', { text: 'Dari' }), fF]), el('label', {}, [el('span', { text: 'Sampai' }), fTo]),
      el('div', { class: 'crkn-fbtn' }, [el('button', { type: 'submit', class: 'crkn-btn', text: 'Terapkan' }),
        el('button', { type: 'button', class: 'crkn-btn crkn-ghost', text: 'Unduh CSV', onclick: csv })])]);
    body.appendChild(el('p', { class: 'crkn-sub', text: 'Siapa masuk, kapan, dari perangkat apa, dan halaman yang dibuka. Halaman yang sama oleh orang yang sama dicatat sekali per 30 menit. Disimpan 180 hari.' + (cfg.is_admin ? '' : ' Alamat IP hanya terlihat oleh Admin.') }));
    body.appendChild(subNav); body.appendChild(filters); body.appendChild(out);
    function csv() {
      req('GET', '/activity.csv' + qs(), undefined, true).then(function (b) {
        var a = el('a', { href: URL.createObjectURL(b), download: 'log-aktivitas-' + (st.from || '') + '_' + (st.to || '') + '.csv' });
        document.body.appendChild(a); a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      }).catch(function (e) { toast(e.message, true); });
    }
    function loadPeople() {
      req('GET', '/activity/summary?from=' + todayWIB(179)).then(function (ps) {
        ps.map(function (p) { return p.user; }).sort().forEach(function (n) { fU.appendChild(el('option', { value: n, text: n })); });
      }).catch(function () {});
    }
    function load() {
      out.innerHTML = ''; out.appendChild(el('p', { class: 'crkn-sub', text: 'Memuat…' }));
      fK.disabled = fU.disabled = st.sub !== 'rows';
      if (st.sub === 'rows') {
        req('GET', '/activity' + qs() + (qs() ? '&' : '?') + 'limit=500').then(function (rows) {
          out.innerHTML = '';
          if (!rows.length) { out.appendChild(el('p', { class: 'crkn-empty', text: 'Tidak ada aktivitas pada filter ini. Ubah jenis, orang, atau rentang tanggal.' })); return; }
          var showIp = cfg.is_admin;
          var head = ['Waktu (WIB)', 'Nama', 'Peran', 'Aktivitas', 'Perangkat'].concat(showIp ? ['IP'] : []);
          var t = el('table', { class: 'crkn-table' }, [el('thead', {}, [el('tr', {}, head.map(function (h) { return el('th', { scope: 'col', text: h }); }))]),
            el('tbody', {}, rows.map(function (r) {
              var act = (KIND_LABEL[r.kind] || r.kind) + (r.kind === 'halaman' && r.page ? ': ' + (r.page_label || r.page) : '') + (r.detail ? ' — ' + r.detail : '');
              var cells = [fmtAt(r.at), r.user || '–', r.role_label || '–', act, r.device || '–'].concat(showIp ? [r.ip || '–'] : []);
              return el('tr', { class: r.kind === 'gagal masuk' ? 'crkn-warn' : '' }, cells.map(function (c, i) { return el('td', { 'data-h': head[i], text: c }); }));
            }))]);
          out.appendChild(t);
          if (rows.length >= 500) out.appendChild(el('p', { class: 'crkn-sub', text: 'Menampilkan 500 baris terbaru. Persempit tanggal atau unduh CSV untuk semua baris.' }));
        }).catch(function (e) { out.innerHTML = ''; out.appendChild(el('p', { class: 'crkn-err', text: e.message })); });
      } else {
        req('GET', '/activity/summary' + qs()).then(function (ps) {
          out.innerHTML = '';
          if (!ps.length) { out.appendChild(el('p', { class: 'crkn-empty', text: 'Belum ada aktivitas pada rentang tanggal ini.' })); return; }
          var head = ['Nama', 'Peran', 'Terakhir aktif', 'Masuk', 'Hari aktif', 'Gagal masuk', 'Halaman tersering'];
          out.appendChild(el('table', { class: 'crkn-table' }, [el('thead', {}, [el('tr', {}, head.map(function (h) { return el('th', { scope: 'col', text: h }); }))]),
            el('tbody', {}, ps.map(function (p) {
              var cells = [p.user, p.role_label || '–', fmtAt(p.last), String(p.logins), String(p.active_days), String(p.failed), (p.top_pages || []).join(', ') || '–'];
              return el('tr', { class: p.failed >= 3 ? 'crkn-warn' : '' }, cells.map(function (c, i) { return el('td', { 'data-h': head[i], text: c }); }));
            }))]));
          if (ps.some(function (p) { return p.failed >= 3; })) out.appendChild(el('p', { class: 'crkn-sub', text: 'Baris berwarna: 3 kali atau lebih gagal masuk. Bila bukan orangnya sendiri, reset PIN akun itu.' }));
        }).catch(function (e) { out.innerHTML = ''; out.appendChild(el('p', { class: 'crkn-err', text: e.message })); });
      }
    }
    loadPeople(); load();
  }

  // ---------- siklus ----------
  var busy = null;
  function refresh(force) {
    if (busy && !force) return busy;
    busy = req('GET', '/config').then(function (c) {
      var who = c.user && c.user.name;
      if (who !== lastUser) { data = null; lastPage = null; }
      cfg = c; lastUser = who;
      if (c.mode === 'full' && (!data || force)) return req('GET', '/updates').then(function (d) { data = d; });
    }).then(function () {
      ensureBell(); trackView(); maybePopup();
    }).catch(function (e) {
      if (e && (e.status === 401 || e.status === 403)) { cfg = null; data = null; lastUser = null; hideAll(); }
    }).then(function () { busy = null; });
    return busy;
  }
  function trackView() {
    if (!cfg) return;
    var p = page();
    if (p === lastPage) return;
    lastPage = p;
    req('POST', '/view', { page: p }).catch(function () {});
  }
  function onRoute() { setTimeout(function () { if (cfg) { ensureBell(); trackView(); } else refresh(); }, 60); }
  ['pushState', 'replaceState'].forEach(function (m) {
    var orig = history[m];
    history[m] = function () { var r = orig.apply(this, arguments); onRoute(); return r; };
  });
  window.addEventListener('popstate', onRoute);
  var rsz = null;
  window.addEventListener('resize', function () { clearTimeout(rsz); rsz = setTimeout(function () { if (cfg) ensureBell(); }, 200); });
  window.addEventListener('hashchange', onRoute);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) refresh(); });
  document.addEventListener('click', function (e) {
    var lo = e.target && e.target.closest && e.target.closest('button, a, [role="button"], [data-crk-logout]');
    if (cfg && lo && D.logout !== 'server' && (lo.hasAttribute('data-crk-logout') || /^(keluar|logout|log out|sign out)$/i.test((lo.textContent || '').replace(/\s+/g, ' ').replace(/^[^A-Za-z]+/, '').trim()))) {
      var t0 = token(), h0 = { 'Content-Type': 'application/json' };
      if (t0) h0['Authorization'] = 'Bearer ' + t0;
      try { fetch(API + '/logout', { method: 'POST', headers: h0, credentials: 'same-origin', keepalive: true, body: '{}' }); } catch (x) { /* */ }
      cfg = null; data = null; lastUser = null; hideAll();
      return;
    }
    var t = e.target && e.target.closest && e.target.closest('[data-crk-open]');
    if (t) { e.preventDefault(); open(t.getAttribute('data-crk-open')); return; }
    if (!cfg) setTimeout(refresh, 800); // tombol Masuk ditekan → cek lagi
  }, true);
  setInterval(function () { if (!cfg) refresh(); }, 30000);
  setInterval(function () { if (cfg) refresh(true); }, 5 * 60000);
  var moQueued = false;
  if (window.MutationObserver && D.mount) new MutationObserver(function () {
    if (moQueued || !cfg || cfg.mode !== 'full' || !bell) return;
    moQueued = true;
    requestAnimationFrame(function () { moQueued = false; if (!document.contains(bell) || bell.classList.contains('crkn-float')) ensureBell(); });
  }).observe(document.body || document.documentElement, { childList: true, subtree: true });

  // App tanpa URL per halaman (mis. Daily Tracker) bisa melapor halaman sendiri: CRKNotif.view('/panel')
  function view(p) {
    p = '/' + String(p || '').replace(/^\/+/, '').replace(/[^A-Za-z0-9/_:.-]/g, '').slice(0, 79);
    if (!cfg || p === lastPage) return;
    lastPage = p;
    req('POST', '/view', { page: p }).catch(function () {});
  }
  window.CRKNotif = { open: open, view: view, refresh: function () { return refresh(true); } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { refresh(); });
  else refresh();
})();
