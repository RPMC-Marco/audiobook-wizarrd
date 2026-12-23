// Service Worker von ABW: Push-Meldungen und das Öffnen der passenden Seite, dazu ein Vorrat für «Hören» ohne Netz.
// Seite und API kommen immer zuerst vom Server; nur wenn er nicht antwortet, nimmt der Worker den letzten Stand.
const SHELL = 'abw-shell-v1'
const DATA = 'abw-data-v1'
// Nur was «Hören» offline braucht; Hördateien, Downloads und alles Schreibende nie
const API = /^\/api\/(auth\/state|me|toread|lists|ratings\/count|player\/book\/\d+(\/queue)?)$/
const COVER = /^\/api\/cover\/[A-Za-z0-9_-]+$/
// Bilder der Oberfläche ohne Prüfsumme im Namen (Logo oben links, Favicon): Server zuerst, ohne Netz der letzte Stand
const IMAGE = /^\/(logo\.svg|favicon\.svg|icon-192\.png|apple-touch-icon\.png)$/
const WAIT_MS = 4000

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (![SHELL, DATA].includes(k)) await caches.delete(k)
  await self.clients.claim()
})()))

// Abmelden: gespeicherte Antworten mit Benutzerdaten weg
self.addEventListener('message', e => { if (e.data?.type === 'clear') e.waitUntil(caches.delete(DATA)) })

/** Vom Server, nach WAIT_MS oder bei Fehler aus dem Vorrat; eine gute Antwort ersetzt den Vorrat. */
async function fresh(req, cacheName, key) {
  const cache = await caches.open(cacheName)
  const net = fetch(req).then(r => { if (r.ok) cache.put(key, r.clone()); return r })
  net.catch(() => {})
  const late = new Promise(res => setTimeout(res, WAIT_MS))
  try {
    const first = await Promise.race([net, late.then(() => null)])
    if (first) return first
    return (await cache.match(key)) || await net
  } catch {
    const hit = await cache.match(key)
    if (hit) return hit
    throw new Error('offline')
  }
}

/** Unveränderliche Dateien (Name enthält eine Prüfsumme) und Cover: aus dem Vorrat, sonst laden und merken. */
async function kept(req, cacheName) {
  const cache = await caches.open(cacheName)
  const hit = await cache.match(req)
  if (hit) return hit
  const r = await fetch(req)
  if (r.ok) cache.put(req, r.clone())
  return r
}

/** Nach einer neuen Seite: alte Dateien aus früheren Fassungen löschen. */
async function prune(html) {
  const cache = await caches.open(SHELL)
  const used = new Set([...html.matchAll(/\/assets\/[^"' )]+/g)].map(m => m[0]))
  for (const req of await cache.keys()) {
    const path = new URL(req.url).pathname
    if (path.startsWith('/assets/') && !used.has(path) && !/\.woff2$/.test(path)) await cache.delete(req)
  }
}

self.addEventListener('fetch', e => {
  const req = e.request
  const url = new URL(req.url)
  if (url.origin !== self.location.origin) return
  // An- oder Abmelden: der Vorrat gehört zum bisherigen Konto, auch wenn die Seite die Meldung «clear» nicht mehr schickt
  if (req.method === 'POST' && /^\/api\/auth\/(login|logout)$/.test(url.pathname)) { e.waitUntil(caches.delete(DATA)); return }
  if (req.method !== 'GET' || req.headers.has('range')) return
  if (req.mode === 'navigate' && !/^\/(api|app)\//.test(url.pathname)) {
    e.respondWith(fresh(req, SHELL, '/').then(async r => {
      if (r.ok && r.headers.get('content-type')?.includes('text/html')) r.clone().text().then(prune).catch(() => {})
      return r
    }))
  } else if (url.pathname.startsWith('/assets/')) e.respondWith(kept(req, SHELL))
  else if (IMAGE.test(url.pathname) && !url.search) e.respondWith(fresh(req, SHELL, url.pathname))
  else if (COVER.test(url.pathname)) e.respondWith(kept(req, DATA))
  else if (API.test(url.pathname) && (!url.search || (url.pathname === '/api/toread' && /^\?list=\d+$/.test(url.search)))) e.respondWith(fresh(req, DATA, url.pathname + url.search))
})

self.addEventListener('push', e => {
  let m = {}
  try { m = e.data ? e.data.json() : {} } catch { m = { body: e.data ? e.data.text() : '' } }
  const show = self.registration.showNotification(m.title || 'AudioBook Wizarrd', {
    body: m.body || '', tag: m.tag, icon: '/icon-192.png', badge: '/badge-96.png', lang: m.lang || '', data: { url: m.url || '/benachrichtigungen' },
  })
  const badge = 'setAppBadge' in navigator && typeof m.unread === 'number'
    ? (m.unread ? navigator.setAppBadge(m.unread) : navigator.clearAppBadge()).catch(() => {}) : Promise.resolve()
  e.waitUntil(Promise.all([show, badge]))
})

self.addEventListener('notificationclick', e => {
  e.notification.close()
  const url = new URL(e.notification.data?.url || '/', self.location.origin).href
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    const win = wins.find(w => new URL(w.url).origin === self.location.origin)
    if (win) { await win.focus(); return win.navigate(url).catch(() => self.clients.openWindow(url)) }
    return self.clients.openWindow(url)
  })())
})
