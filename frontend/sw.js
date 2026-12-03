/* CRK Daily Tracker service worker: push notifications + light offline shell */
const V = '__V__';
const SHELL = 'crk-dt-' + V;
const ASSETS = ['/', '/static/styles.css?v=' + V, '/static/app.js?v=' + V, '/static/logo.png', '/static/icon-192.png', '/manifest.webmanifest'];

self.addEventListener('install', e => { e.waitUntil(caches.open(SHELL).then(c => c.addAll(ASSETS)).catch(() => {}).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== SHELL).map(k => caches.delete(k)))).then(() => self.clients.claim())); });

self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.pathname.startsWith('/api/')) return;      // API always network
  if (u.pathname === '/' || u.pathname.startsWith('/static/') || u.pathname === '/manifest.webmanifest') {
    e.respondWith(fetch(e.request).then(r => { const copy = r.clone(); caches.open(SHELL).then(c => c.put(e.request, copy)).catch(() => {}); return r; })
      .catch(() => caches.match(e.request).then(m => m || (u.pathname === '/' ? caches.match('/') : undefined))));
  }
});

self.addEventListener('push', e => {
  let d = {title: 'CRK Daily Tracker', body: 'Ada pembaruan.', url: '/', tag: 'crk-dt'};
  try { d = Object.assign(d, e.data.json()); } catch (_) { if (e.data) d.body = e.data.text(); }
  e.waitUntil(self.registration.showNotification(d.title, {body: d.body, icon: '/static/icon-192.png', badge: '/static/icon-192.png', tag: d.tag, renotify: true, data: {url: d.url}, vibrate: [80, 40, 80]}));
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || '/';
  e.waitUntil(self.clients.matchAll({type: 'window', includeUncontrolled: true}).then(list => {
    for (const c of list) { if ('focus' in c) { c.navigate(url); return c.focus(); } }
    return self.clients.openWindow(url);
  }));
});
