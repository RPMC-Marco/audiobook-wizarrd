/** Player für Browser und Android-App mit denselben Befehlen. Im Browser spielt ein <audio> über den ABW-Server,
 *  in der App der native Media3-Dienst (Brücke window.ABWAndroid), damit Wiedergabe, Timer und nächstes Buch auch
 *  bei gesperrtem Bildschirm weiterlaufen. Einstellungen gelten je Gerät. */
import { useSyncExternalStore } from 'react'
import type { VoiceQuestion, VoiceReply } from '../Voice'
import { api, langHeaders } from '../api'
import { t, uiLang } from '../i18n'
import { dateOrder } from '../dates'

export interface Chapter { start: number; end: number; title: string }
export interface Bookmark { time: number; title: string }
export interface BookInfo {
  book_id: number; title: string; author: string | null; narrator: string | null; series: string | null; sequence: string | null
  cover: string; duration: number; chapters: Chapter[]; bookmarks: Bookmark[]; current_time: number; finished: boolean
  /** Ein EPUB liegt im Buchordner (Mitlesen in der App) */
  ebook?: boolean; lang?: string
}
export type SleepMode = 'off' | 'minutes' | 'chapter' | 'smart'
export interface Sleep { mode: SleepMode; remainingMs: number | null; targetMs: number | null }
/** rated: Buch bewertet, es fehlt noch die Antwort zur Stimme. */
export interface Ask { bookId: number; title: string; cover: string | null; voices?: VoiceQuestion[]; rated?: boolean }
/** Offline-Bücher in der App (Brücke 4). */
export type OfflineBookState = 'wanted' | 'waiting' | 'loading' | 'done' | 'error'
export interface OfflineBook {
  id: number; title: string; series: string; sequence: string; state: OfflineBookState; error: string
  bytes: number; progress: number; pinned: boolean; lastPlayedAt: number
  /** Ab Brücke 5 */
  author?: string; cover?: string
}
export interface Offline {
  configured: boolean; network: 'wifi' | 'any' | null; limitGb: number | null; used: number; free: number
  reason: string; pending: number; books: OfflineBook[]
}
/** Benachrichtigungen der Android-App (ab Brücke 6). endpoint ist der Name des Geräts auf dem Server. */
export interface AppNotify { on: boolean; allowed: boolean; asked: boolean; busy: boolean; error: string; endpoint: string }
/** Mitlesen in der App (ab Brücke 7): Spracherkennung im Gerät. words: [Zeit ms, Abschnitt, Zeichen von, bis]. */
export type ReadAlongStatus = 'idle' | 'text' | 'model' | 'unsupported' | 'notPlaying' | 'working' | 'waiting' | 'ready' | 'missing' | 'error'
export interface ReadAlong {
  supported: boolean; open: boolean; bookId: number; status: ReadAlongStatus; message?: string
  model: string; installed: string[]; downloading: string | null; downloadPercent: number
  sections?: number; words?: [number, number, number, number][]; ahead?: number
}
export interface AppUpdate { name: string; notes?: string }
export interface PlayerState {
  bookId: number | null; loading: boolean; error: string | null; playing: boolean
  positionMs: number; durationMs: number; speed: number; title: string; author: string; cover: string | null
  sleep: Sleep; syncedAt: number | null; syncPending: boolean; native: boolean; oldApp: boolean
  /** Version der App-Brücke, 0 im Browser. Ab 3 nimmt die App Befehle wie «Serveradresse» an. */
  appBridge: number
  /** Nur in der App ab Brücke 4, sonst null. */
  offline: Offline | null
  /** Nur in der App ab Brücke 6, sonst null. */
  notify: AppNotify | null
  /** Nur in der App ab Brücke 7, sonst null. positionAt: wann positionMs gemeldet wurde (zum Weiterrechnen). */
  readAlong: ReadAlong | null; positionAt: number
  /** Nur in der App ab Brücke 8: bereitstehende neue App-Version, sonst null. */
  appUpdate: AppUpdate | null
  /** Nur in der App ab Brücke 9: offline und anderswo getrennt weitergehört, die App wartet auf die Wahl. */
  conflict: Conflict | null
  info: BookInfo | null; undo: { fromMs: number; until: number } | null; ask: Ask[]
}
export interface Conflict { bookId: number; localMs: number; localAt: number; serverMs: number; serverAt: number }
export interface Settings {
  skipBack: number; skipForward: number; rewind: boolean; autoNext: boolean
  sleepMinutes: number; smartFrom: number; smartTo: number; fade: boolean; tone: boolean; shake: boolean; repeat: boolean
  night: { enabled: boolean; from: string; to: string; mode: Exclude<SleepMode, 'off'> }
}

export const DEFAULTS: Settings = {
  skipBack: 10, skipForward: 30, rewind: true, autoNext: true, sleepMinutes: 30, smartFrom: 20, smartTo: 40,
  fade: true, tone: true, shake: true, repeat: true, night: { enabled: false, from: '22:00', to: '05:00', mode: 'smart' },
}
export const SPEEDS = [0.8, 1, 1.1, 1.25, 1.5, 1.75, 2] as const
const FADE_MS = 30_000
/** So lange nach dem Stopp durch den Timer startet ein erneutes Abspielen denselben Timer neu. */
const REPEAT_MS = 30 * 60_000
const SYNC_MS = 15_000

// ---------- Gerätespeicher ----------

function load<T>(key: string, fallback: T): T {
  try { const v = localStorage.getItem(key); return v ? { ...fallback, ...JSON.parse(v) } as T : fallback } catch { return fallback }
}
function loadList<T>(key: string): T[] {
  try { const v = JSON.parse(localStorage.getItem(key) ?? '[]'); return Array.isArray(v) ? v : [] } catch { return [] }
}
function save(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* privat: gilt nur für diese Sitzung */ }
}

let settings: Settings = load('abw-player-settings', DEFAULTS)
settings = { ...settings, night: { ...DEFAULTS.night, ...settings.night } }
const speeds: Record<string, number> = load('abw-player-speeds', {})
export const getSettings = () => settings
/** Standard: die Einstellungen gehören zum Konto und gelten auf allen Geräten. Wer auf einem Gerät eigene Werte will
 *  (etwa kürzere Sprünge am Handy), stellt dort «Nur auf diesem Gerät» ein; dann wird nichts abgeglichen. */
let deviceOnly = load('abw-player-device-only', { on: false }).on
let fromAccount: Partial<Settings> | null = null
let upload: ReturnType<typeof setTimeout> | undefined
export function setSettings(patch: Partial<Settings>) {
  settings = { ...settings, ...patch }
  save('abw-player-settings', settings)
  engine().settings(settings)
  emit()
  if (deviceOnly) return
  clearTimeout(upload)  // Schieberegler: erst nach dem Loslassen speichern
  upload = setTimeout(pushSettings, 800)
}
const pushSettings = () => {
  fromAccount = settings
  api('/player/settings', { method: 'PUT', body: JSON.stringify(settings) }).catch(() => { /* bleibt auf diesem Gerät */ })
}

export const isDeviceOnly = () => deviceOnly
/** Umschalten: zurück zum Konto übernimmt dessen Werte (hat das Konto noch keine, die dieses Geräts). */
export function setDeviceOnly(on: boolean) {
  deviceOnly = on
  save('abw-player-device-only', { on })
  if (on) { clearTimeout(upload); emit(); return }
  api<{ player_settings?: Partial<Settings> | null }>('/auth/state')  // ein anderes Gerät kann sie inzwischen geändert haben
    .then(st => accountSettings(st.player_settings, true), () => accountSettings(fromAccount, true))
}

/** Einstellungen des Kontos übernehmen (aus /api/auth/state), damit alle Geräte dieselben Werte haben.
 *  Hat das Konto noch keine, werden die dieses Geräts zu den Einstellungen des Kontos. */
export function accountSettings(saved: Partial<Settings> | null | undefined, force = false) {
  fromAccount = saved ?? null
  if (deviceOnly) return
  if (!saved) {
    let own = force
    try { own ||= !!localStorage.getItem('abw-player-settings') } catch { /* privat */ }
    if (own) pushSettings()
    emit()
    return
  }
  settings = { ...DEFAULTS, ...saved, night: { ...DEFAULTS.night, ...saved.night } }
  save('abw-player-settings', settings)
  current?.settings(settings)  // die App bekommt sie sonst beim Verbinden
  emit()
}
export const speedOf = (bookId: number) => speeds[bookId] ?? 1
function rememberSpeed(bookId: number, rate: number) {
  speeds[bookId] = rate
  save('abw-player-speeds', speeds)
}

// ---------- Zustand ----------

let state: PlayerState = {
  bookId: null, loading: false, error: null, playing: false, conflict: null, positionMs: 0, durationMs: 0, speed: 1, title: '', author: '', cover: null,
  sleep: { mode: 'off', remainingMs: null, targetMs: null }, syncedAt: null, syncPending: false, native: false, oldApp: false, appBridge: 0, offline: null, notify: null,
  readAlong: null, positionAt: 0, appUpdate: null, info: null, undo: null, ask: loadList<Ask>('abw-rate-ask'),
}
const listeners = new Set<() => void>()
let snapshot = { state, settings }
function emit() { snapshot = { state, settings }; listeners.forEach(l => l()) }
function patch(p: Partial<PlayerState>) { state = { ...state, ...p }; emit() }
export function usePlayer() {
  return useSyncExternalStore(cb => { listeners.add(cb); return () => listeners.delete(cb) }, () => snapshot)
}
export const getState = () => state

// ---------- Rechnen ----------

export const chapterIndex = (chapters: Chapter[], sec: number) => {
  let i = -1
  for (let k = 0; k < chapters.length; k++) if (chapters[k].start <= sec + 0.25) i = k
  return i
}

/** Ziel des Schlaf-Timers: Restzeit (Minuten) oder eine Position im Buch (Kapitelende). «Klug» nimmt das erste
 *  Kapitelende im Fenster von bis Minuten, gerechnet mit dem Tempo; ohne passendes Kapitel die Obergrenze. */
export function sleepTarget(mode: SleepMode, posMs: number, chapters: Chapter[], speed: number, s: Settings, minutes?: number): Sleep {
  if (mode === 'off') return { mode, remainingMs: null, targetMs: null }
  if (mode === 'minutes') return { mode, remainingMs: (minutes ?? s.sleepMinutes) * 60_000, targetMs: null }
  const pos = posMs / 1000
  if (mode === 'chapter') {
    const i = chapterIndex(chapters, pos)
    const end = chapters[i]?.end
    return end && end * 1000 > posMs ? { mode, remainingMs: null, targetMs: end * 1000 } : { mode: 'minutes', remainingMs: s.sleepMinutes * 60_000, targetMs: null }
  }
  for (const ch of chapters) {
    if (ch.end <= pos) continue
    const real = (ch.end - pos) / speed / 60
    if (real >= s.smartFrom && real <= s.smartTo) return { mode, remainingMs: null, targetMs: ch.end * 1000 }
    if (real > s.smartTo) break
  }
  return { mode, remainingMs: s.smartTo * 60_000, targetMs: null }
}

/** Echte Zeit bis zum Timer-Ende in ms. */
export function sleepLeft(sl: Sleep, posMs: number, speed: number): number | null {
  if (sl.mode === 'off') return null
  if (sl.targetMs != null) return Math.max(0, (sl.targetMs - posMs) / speed)
  return sl.remainingMs
}

export const nightActive = (s: Settings, now = new Date()) => {
  if (!s.night.enabled) return false
  const m = now.getHours() * 60 + now.getMinutes()
  const [fh, fm] = s.night.from.split(':').map(Number)
  const [th, tm] = s.night.to.split(':').map(Number)
  const from = fh * 60 + fm, to = th * 60 + tm
  return from <= to ? m >= from && m < to : m >= from || m < to
}

/** Zurückspulen nach einer Pause: je länger die Pause, desto weiter. */
export const rewindFor = (pauseMs: number) => pauseMs >= 3_600_000 ? 30 : pauseMs >= 600_000 ? 15 : pauseMs >= 60_000 ? 5 : 0

// ---------- Bewertung nach dem Buchende ----------

interface Outbox { bookId: number; stars: number | null; narrator?: number | null /* wartende Wertungen von vor 0.27 */; at: number }
interface VoiceOutbox extends VoiceReply { bookId: number; name: string; at: number }
let outbox: Outbox[] = loadList<Outbox>('abw-rate-outbox')
let voiceOutbox: VoiceOutbox[] = loadList<VoiceOutbox>('abw-voice-outbox')
let flushing = false

const setAsk = (ask: Ask[]) => { save('abw-rate-ask', ask); patch({ ask }) }

function askRating(bookId: number) {
  if (state.ask.some(a => a.bookId === bookId)) return
  const info = state.info?.book_id === bookId ? state.info : null
  setAsk([...state.ask, { bookId, title: info?.title ?? state.title, cover: info?.cover ?? state.cover }])
  // Während das Buch bewertet wird: nachsehen, ob auch nach der Stimme zu fragen ist. Ohne Netz steht die Frage später unter «Bewerten».
  api<VoiceQuestion[]>(`/player/book/${bookId}/voice`).then(voices => {
    if (voices.length) setAsk(state.ask.map(a => a.bookId === bookId ? { ...a, voices } : a))
  }).catch(() => {})
}
/** Sterne für das Buch. Danach folgt, wenn fällig, die Frage nach der Stimme. */
export function answerRating(bookId: number, stars: number | null | undefined) {
  // «Später» (undefined): Buch und Stimme bleiben unter «Bewerten»
  setAsk(state.ask.flatMap(a => a.bookId !== bookId ? [a] : stars !== undefined && a.voices?.length ? [{ ...a, rated: true }] : []))
  if (stars === undefined) return
  outbox = [...outbox.filter(o => o.bookId !== bookId), { bookId, stars, at: Date.now() }]
  save('abw-rate-outbox', outbox)
  flushRatings()
}
/** Antwort auf die Frage nach einer Stimme, auch «Jetzt nicht» (leere Antwort zählt als gestellte Frage). */
export function answerVoice(bookId: number, name: string, reply: VoiceReply) {
  setAsk(state.ask.flatMap(a => {
    if (a.bookId !== bookId) return [a]
    const voices = a.voices?.filter(v => v.name !== name)
    return voices?.length ? [{ ...a, voices }] : []
  }))
  voiceOutbox = [...voiceOutbox, { ...reply, bookId, name, at: Date.now() }]
  save('abw-voice-outbox', voiceOutbox)
  flushRatings()
}
async function post(path: string, body: unknown, at: number) {
  try {
    const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', ...langHeaders() }, body: JSON.stringify(body) })
    return r.ok || (r.status !== 409 && r.status >= 400 && r.status < 500) || Date.now() - at > 30 * 86_400_000
  } catch { return false /* kein Netz: später */ }
}
/** Wartende Bewertungen übertragen. Meldet Audiobookshelf das Buch noch nicht als fertig, wird es später nochmals
 *  versucht (bis 30 Tage), ohne Netz beim nächsten Online-Sein. */
export async function flushRatings() {
  if (flushing || !(outbox.length + voiceOutbox.length) || !navigator.onLine) return
  flushing = true
  try {
    for (const o of [...outbox]) {
      if (!await post(`/api/player/book/${o.bookId}/rate`, { stars: o.stars, narrator: o.narrator ?? undefined }, o.at)) continue
      outbox = outbox.filter(x => x !== o)
      save('abw-rate-outbox', outbox)
    }
    for (const o of [...voiceOutbox]) {
      if (!await post('/api/ratings/narrator', { name: o.name, book_id: o.bookId, stars: o.stars, muted: o.muted, follow: o.follow }, o.at)) continue
      voiceOutbox = voiceOutbox.filter(x => x !== o)
      save('abw-voice-outbox', voiceOutbox)
    }
  } finally { flushing = false }
}
window.addEventListener('online', () => { flushRatings() })
setInterval(() => { flushRatings() }, 5 * 60_000)

// ---------- Buchinfos (Kapitel, Lesezeichen) ----------

let infoFor: number | null = null
async function loadInfo(bookId: number, force = false) {
  if (!force && infoFor === bookId) return
  infoFor = bookId
  try {
    const info = await api<BookInfo>(`/player/book/${bookId}`)
    if (state.bookId === bookId) patch({ info, title: info.title, author: info.author ?? '', cover: info.cover })
  } catch { if (!force) infoFor = null }
}
export const reloadInfo = () => { if (state.bookId) loadInfo(state.bookId, true) }

// ---------- Antriebe ----------

interface Engine {
  /** autoplay false: nur laden und an der Position bereithalten. */
  start(bookId: number, autoplay?: boolean): void
  toggle(): void
  seek(ms: number): void
  speed(rate: number): void
  sleep(mode: SleepMode, minutes?: number): void
  extend(minutes: number): void
  stop(): void
  settings(s: Settings): void
}

interface Track { index: number; startOffset: number; duration: number; url: string }
interface Session { id: string; currentTime: number; duration: number; displayTitle: string; displayAuthor: string; coverUrl: string; chapters: Chapter[]; audioTracks: Track[] }

/** Browser: ein <audio> je Datei, die nächste Datei wird kurz vor dem Wechsel vorgeladen. */
class WebEngine implements Engine {
  private el: HTMLAudioElement | null = null
  private next: HTMLAudioElement | null = null
  private s: Session | null = null
  private track = 0
  private listened = 0
  private lastTick = 0
  private lastSync = 0
  private pausedAt = 0
  private toned = false
  private lastSleep: { mode: SleepMode; minutes?: number } | null = null
  private sleepEndedAt = 0
  private call = 0
  private ctx: AudioContext | null = null

  constructor() {
    setInterval(() => this.tick(), 1000)
    window.addEventListener('pagehide', () => { if (this.s) this.sync(true, true) })
    if ('mediaSession' in navigator) {
      const ms = navigator.mediaSession
      ms.setActionHandler('play', () => this.play())
      ms.setActionHandler('pause', () => this.el?.pause())
      ms.setActionHandler('seekbackward', () => skip(-settings.skipBack))
      ms.setActionHandler('seekforward', () => skip(settings.skipForward))
      ms.setActionHandler('previoustrack', () => chapterJump(-1))
      ms.setActionHandler('nexttrack', () => chapterJump(1))
      try { ms.setActionHandler('seekto', d => { if (d.seekTime != null) this.seek(d.seekTime * 1000) }) } catch { /* ältere Browser */ }
    }
    window.addEventListener('devicemotion', e => {
      const a = e.accelerationIncludingGravity
      if (!a || state.sleep.mode === 'off' || !settings.shake || !state.playing) return
      const g = Math.hypot(a.x ?? 0, a.y ?? 0, a.z ?? 0)
      if (g > 25 && Date.now() - shakeAt > 3000) { shakeAt = Date.now(); this.extend(5) }
    })
  }

  async start(bookId: number, autoplay = true) {
    const call = ++this.call
    if (this.s) await this.sync(true)
    this.el?.pause()
    this.s = null
    patch({ bookId, loading: true, error: null, playing: false, info: null, undo: null, sleep: { mode: 'off', remainingMs: null, targetMs: null } })
    loadInfo(bookId)
    try {
      const s = await api<Session>('/player/start', { method: 'POST', body: JSON.stringify({ book_id: bookId }) })
      if (call !== this.call) return
      // Ein zu Ende gehörtes Buch beginnt von vorn, sonst wäre es sofort wieder fertig
      if (s.duration && s.currentTime >= s.duration - 30) s.currentTime = 0
      this.s = s
      const rate = speedOf(bookId)
      patch({ loading: false, title: s.displayTitle, author: s.displayAuthor, cover: s.coverUrl, durationMs: s.duration * 1000, speed: rate, positionMs: s.currentTime * 1000 })
      this.setMeta()
      await this.load(this.trackFor(s.currentTime * 1000), s.currentTime * 1000)
      if (autoplay) this.play()
    } catch (e) {
      if (call === this.call) patch({ loading: false, error: (e as Error).message })
    }
  }

  private trackFor(ms: number) {
    const tr = this.s?.audioTracks ?? []
    let i = 0
    for (let k = 0; k < tr.length; k++) if (tr[k].startOffset * 1000 <= ms) i = k
    return i
  }

  private bind(el: HTMLAudioElement) {
    el.preload = 'auto'
    el.onplay = () => this.onPlay()
    el.onpause = () => { if (el === this.el) this.onPause() }
    el.onended = () => { if (el === this.el) this.onTrackEnd() }
    el.onerror = () => { if (el === this.el && this.s) patch({ error: t('Die Hördatei liess sich nicht laden.'), playing: false }) }
  }

  private load(index: number, globalMs: number): Promise<void> {
    const s = this.s
    if (!s) return Promise.resolve()
    const tr = s.audioTracks[index]
    let el: HTMLAudioElement
    if (this.next && this.next.dataset.index === String(index)) el = this.next
    else { el = new Audio(tr.url); el.dataset.index = String(index) }
    this.next = null
    this.el?.pause()
    this.el = el
    this.bind(el)
    this.track = index
    el.playbackRate = state.speed
    const local = Math.max(0, globalMs / 1000 - tr.startOffset)
    return new Promise(resolve => {
      const go = () => { el.currentTime = local; resolve() }
      if (el.readyState >= 1) go()
      else el.addEventListener('loadedmetadata', go, { once: true })
      el.addEventListener('error', () => resolve(), { once: true })
    })
  }

  private globalMs() {
    const tr = this.s?.audioTracks[this.track]
    return tr && this.el ? (tr.startOffset + this.el.currentTime) * 1000 : state.positionMs
  }

  private play() {
    const el = this.el
    if (!el || !this.s) return
    if (settings.rewind && this.pausedAt) {
      const back = rewindFor(Date.now() - this.pausedAt)
      if (back) this.seek(Math.max(0, this.globalMs() - back * 1000))
    }
    this.pausedAt = 0
    if (state.sleep.mode === 'off' && nightActive(settings)) this.sleep(settings.night.mode)
    else if (state.sleep.mode === 'off' && settings.repeat && this.lastSleep && this.sleepEndedAt && Date.now() - this.sleepEndedAt < REPEAT_MS)
      this.sleep(this.lastSleep.mode, this.lastSleep.minutes)
    this.sleepEndedAt = 0
    el.volume = 1
    el.play().catch(e => patch({ error: (e as Error).message }))
  }

  private onPlay() { this.lastTick = Date.now(); patch({ playing: true, error: null }) }
  private onPause() { this.count(); this.pausedAt = Date.now(); patch({ playing: false, positionMs: this.globalMs() }); this.sync() }

  private async onTrackEnd() {
    const s = this.s
    if (!s) return
    if (this.track < s.audioTracks.length - 1) {
      await this.load(this.track + 1, s.audioTracks[this.track + 1].startOffset * 1000)
      this.el?.play().catch(() => undefined)
      return
    }
    const bookId = state.bookId
    patch({ playing: false, positionMs: state.durationMs })
    await this.sync(true)
    this.s = null
    if (bookId) await bookEnded(bookId, id => this.start(id))
  }

  private count() {
    if (this.lastTick && state.playing) this.listened += Date.now() - this.lastTick
    this.lastTick = state.playing ? Date.now() : 0
  }

  private async sync(close = false, beacon = false) {
    const s = this.s
    if (!s) return
    this.count()
    const body = JSON.stringify({ currentTime: this.globalMs() / 1000, timeListened: Math.min(86_400, this.listened / 1000) })
    const sent = this.listened
    this.listened = 0
    this.lastSync = Date.now()
    const path = `/api/player/session/${s.id}/${close ? 'close' : 'sync'}`
    if (beacon && navigator.sendBeacon) { navigator.sendBeacon(path, new Blob([body], { type: 'application/json' })); return }
    try {
      const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body, keepalive: close })
      if (!r.ok) throw new Error(String(r.status))
      patch({ syncedAt: Date.now(), syncPending: false })
    } catch {
      if (!close) this.listened += sent
      patch({ syncPending: true })
    }
  }

  private tick() {
    const el = this.el, s = this.s
    if (!el || !s) return
    const now = Date.now()
    const delta = state.playing && this.lastTick ? now - this.lastTick : 0
    this.count()
    const pos = this.globalMs()
    let sleep = state.sleep
    if (sleep.mode !== 'off' && state.playing) {
      if (sleep.remainingMs != null && sleep.targetMs == null) sleep = { ...sleep, remainingMs: Math.max(0, sleep.remainingMs - delta) }
      const left = sleepLeft(sleep, pos, state.speed) ?? 0
      if (left <= FADE_MS && settings.tone && !this.toned) { this.toned = true; this.beep() }
      el.volume = settings.fade ? Math.max(0, Math.min(1, left / FADE_MS)) : 1
      if (left <= 0) {
        el.pause()
        el.volume = 1
        sleep = { mode: 'off', remainingMs: null, targetMs: null }
        this.sleepEndedAt = Date.now()
      }
    }
    // Nächste Datei vorwärmen, damit der Wechsel ohne Lücke klappt
    const tr = s.audioTracks[this.track]
    if (!this.next && this.track < s.audioTracks.length - 1 && tr.duration - el.currentTime < 30) {
      const n = s.audioTracks[this.track + 1]
      this.next = new Audio(n.url)
      this.next.dataset.index = String(this.track + 1)
      this.next.preload = 'auto'
    }
    patch({ positionMs: pos, sleep })
    if ('mediaSession' in navigator && navigator.mediaSession.setPositionState && state.durationMs > 0) {
      try { navigator.mediaSession.setPositionState({ duration: state.durationMs / 1000, position: Math.min(pos, state.durationMs) / 1000, playbackRate: state.speed }) } catch { /* ungültige Werte */ }
    }
    if (state.playing && now - this.lastSync > SYNC_MS) this.sync()
  }

  private beep() {
    try {
      this.ctx ??= new AudioContext()
      const o = this.ctx.createOscillator(), g = this.ctx.createGain()
      o.frequency.value = 660
      g.gain.setValueAtTime(0.0001, this.ctx.currentTime)
      g.gain.exponentialRampToValueAtTime(0.15, this.ctx.currentTime + 0.05)
      g.gain.exponentialRampToValueAtTime(0.0001, this.ctx.currentTime + 0.6)
      o.connect(g).connect(this.ctx.destination)
      o.start()
      o.stop(this.ctx.currentTime + 0.65)
    } catch { /* ohne Web Audio kein Ton */ }
  }

  private setMeta() {
    if (!('mediaSession' in navigator) || !this.s) return
    navigator.mediaSession.metadata = new MediaMetadata({ title: this.s.displayTitle, artist: this.s.displayAuthor, artwork: [{ src: this.s.coverUrl, sizes: '512x512' }] })
  }

  toggle() { if (!this.el) return; if (this.el.paused) this.play(); else this.el.pause() }
  async seek(ms: number) {
    const s = this.s
    if (!s || !this.el) return
    const target = Math.max(0, Math.min(ms, state.durationMs))
    const i = this.trackFor(target)
    if (i === this.track) this.el.currentTime = target / 1000 - s.audioTracks[i].startOffset
    else {
      const playing = !this.el.paused
      await this.load(i, target)
      if (playing) this.el.play().catch(() => undefined)
    }
    patch({ positionMs: target })
  }
  speed(rate: number) {
    if (this.el) this.el.playbackRate = rate
    if (state.bookId) rememberSpeed(state.bookId, rate)
    patch({ speed: rate })
  }
  sleep(mode: SleepMode, minutes?: number) {
    this.toned = false
    if (mode === 'off') this.sleepEndedAt = 0
    else this.lastSleep = { mode, minutes }
    if (this.el) this.el.volume = 1
    patch({ sleep: sleepTarget(mode, this.globalMs(), state.info?.chapters ?? [], state.speed, settings, minutes) })
  }
  extend(minutes: number) {
    const left = sleepLeft(state.sleep, this.globalMs(), state.speed)
    if (left == null) return
    this.toned = false
    if (this.el) this.el.volume = 1
    patch({ sleep: { mode: 'minutes', remainingMs: left + minutes * 60_000, targetMs: null } })
  }
  async stop() {
    this.call++
    this.el?.pause()
    if (this.s) await this.sync(true)
    this.s = null
    this.el = null
    patch({ bookId: null, playing: false, info: null, positionMs: 0, durationMs: 0, sleep: { mode: 'off', remainingMs: null, targetMs: null } })
  }
  settings() { /* Browser liest die Einstellungen direkt */ }
}
let shakeAt = 0

/** Android-App: der native Dienst spielt, die Seite fragt jede Sekunde den Stand ab. */
interface NativeState {
  type: 'playerState'; bridge?: number; active: boolean; playing: boolean; wanted?: boolean; loading?: boolean; error?: string; bookId?: number
  title: string; author: string; coverUrl: string; positionMs: number; durationMs: number; speed: number
  sleep?: { mode: SleepMode; remainingMs: number | null; targetMs: number | null }; syncedAt?: number; pending?: number; finished?: number[]
  offline?: Offline; notify?: AppNotify; readAlong?: ReadAlong; update?: AppUpdate; conflict?: Conflict | null
}
export interface ReadAlongText { type: 'readAlongText'; bookId: number; section: number; count?: number; title?: string; text?: string }
const textWaiters = new Map<number, ((r: ReadAlongText) => void)[]>()
const timeWaiters = new Map<string, ((ms: number) => void)[]>()
class AndroidEngine implements Engine {
  private send(msg: object) { window.ABWAndroid?.postMessage(JSON.stringify(msg)) }
  constructor(onState: (s: NativeState) => void) {
    const android = window.ABWAndroid!
    android.onmessage = (e: MessageEvent<string>) => {
      try {
        const d = JSON.parse(e.data)
        if (d?.type === 'playerState') onState(d)
        else if (d?.type === 'readAlongText') { textWaiters.get(d.section)?.forEach(f => f(d)); textWaiters.delete(d.section) }
        else if (d?.type === 'readAlongTime') { const k = `${d.section}:${d.offset}`; timeWaiters.get(k)?.forEach(f => f(d.ms)); timeWaiters.delete(k) }
      } catch { /* fremde Nachricht */ }
    }
    this.send({ action: 'state' })
    setInterval(() => { if (!document.hidden) this.send({ action: 'state' }) }, 1000)
    document.addEventListener('visibilitychange', () => { if (!document.hidden) this.send({ action: 'state' }) })
  }
  start(bookId: number, autoplay = true) {
    patch({ bookId, loading: true, error: null, info: null, undo: null })
    loadInfo(bookId)
    // Ohne Abspielen laden kann die App erst ab Brücke 5; ältere spielen sofort
    this.send({ action: 'play', bookId, speed: speedOf(bookId), autoplay })
  }
  toggle() { this.send({ action: 'toggle' }) }
  seek(ms: number) { this.send({ action: 'seek', positionMs: Math.round(Math.max(0, ms)) }); patch({ positionMs: ms }) }
  speed(rate: number) {
    if (state.bookId) rememberSpeed(state.bookId, rate)
    this.send({ action: 'speed', rate, bookId: state.bookId ?? 0 })
    patch({ speed: rate })
  }
  sleep(mode: SleepMode, minutes?: number) { this.send({ action: 'sleep', mode, minutes: minutes ?? settings.sleepMinutes }) }
  extend(minutes: number) { this.send({ action: 'extend', minutes }) }
  stop() { this.send({ action: 'stop' }); patch({ bookId: null, playing: false, info: null }) }
  settings(s: Settings) { this.send({ action: 'settings', ...s }) }
  ack(ids: number[]) { this.send({ action: 'ack', ids }) }
  app(action: AppAction) { this.send({ action }) }
  offline(msg: OfflineCommand) { this.send(msg) }
  notify(msg: NotifyCommand) { this.send(msg) }
  readAlong(msg: ReadAlongCommand) { this.send(msg) }
  /** Sprache und Datumsformat der Oberfläche für die App (Dialoge, Download-Stand, Benachrichtigungen) */
  lang(lang: string, date: string) { this.send({ action: 'lang', lang, date }) }
}

let current: Engine | null = null
let android: AndroidEngine | null = null
function engine(): Engine {
  if (current) return current
  if (typeof window.ABWAndroid?.postMessage === 'function') {
    // Erst die Antwort der App zeigt, ob sie den neuen Player hat; ältere Fassungen spielen über den Browser
    android = new AndroidEngine(onNative)
    current = android
    setTimeout(() => { if (!state.native && current === android) { current = new WebEngine(); patch({ oldApp: true }) } }, 2500)
  } else current = new WebEngine()
  return current
}
function onNative(s: NativeState) {
  if ((s.bridge ?? 0) < 2) return
  if (!state.native) { patch({ native: true, appBridge: s.bridge ?? 0 }); android?.settings(settings); android?.lang(uiLang(), dateOrder()) }
  if (s.finished?.length) { s.finished.forEach(askRating); android?.ack(s.finished) }
  const bookId = s.active ? s.bookId ?? null : (s.loading ? state.bookId : null)
  if (bookId && bookId !== state.bookId) { infoFor = null }
  patch({
    // Ab Brücke 9 der gewollte Zustand: beim Puffern zeigt der Knopf schon Pause, ein zweiter Tipp pausiert
    bookId, playing: s.wanted ?? s.playing, loading: !!s.loading, error: s.error || null, positionMs: s.positionMs, durationMs: s.durationMs,
    speed: s.speed, title: s.title || state.title, author: s.author || state.author, cover: s.coverUrl || state.cover,
    sleep: s.sleep ?? { mode: 'off', remainingMs: null, targetMs: null }, syncedAt: s.syncedAt ?? null, syncPending: (s.pending ?? 0) > 0,
    info: bookId === state.info?.book_id ? state.info : null,
    conflict: s.conflict && s.conflict.bookId === bookId ? s.conflict : null,
    offline: s.offline ? cleanOffline(s.offline) : null, notify: s.notify ?? null, readAlong: s.readAlong ?? null, appUpdate: s.update ?? null, positionAt: Date.now(),
  })
  if (s.offline) cacheOffline(s.offline)
  if (bookId) loadInfo(bookId)
}

/** Die App bis 2.26 liefert bei Büchern ohne Reihe den Text "null" statt eines leeren Werts. */
const noNull = (v: string | undefined) => !v || v === 'null' ? '' : v
const cleanOffline = (o: Offline): Offline => ({ ...o, books: o.books.map(b => ({ ...b, series: noNull(b.series), sequence: noNull(b.sequence), author: noNull(b.author) })) })

/** Buchende im Browser: Stand übernehmen, um eine Bewertung bitten, nächstes Buch starten. */
async function bookEnded(bookId: number, start: (id: number) => void) {
  askRating(bookId)
  try {
    const r = await api<{ finished: boolean; next: { book_id: number } | null }>(`/player/book/${bookId}/finished`, { method: 'POST' })
    if (settings.autoNext && r.next) start(r.next.book_id)
    else patch({ bookId: null, info: null })
  } catch { patch({ bookId: null, info: null }) }
}

// ---------- Befehle für die Oberfläche ----------

export const init = () => { engine(); flushRatings() }
export const play = (bookId: number) => engine().start(bookId)
/** Abspielen und an eine Stelle springen, sobald das Buch geladen ist (gemeldete Stelle anhören). */
export function playAt(bookId: number, ms: number) {
  play(bookId)
  const until = Date.now() + 15000
  const wait = () => {
    if (state.bookId === bookId && state.durationMs > 0 && !state.loading) seek(ms, false)
    else if (Date.now() < until) setTimeout(wait, 400)
  }
  setTimeout(wait, 800)
}
/** Buch in den Player laden, ohne abzuspielen (Weiterhören-Kachel). */
export const cue = (bookId: number) => engine().start(bookId, false)
export const toggle = () => engine().toggle()
export const setSpeed = (rate: number) => engine().speed(Math.round(Math.min(3, Math.max(0.5, rate)) * 100) / 100)
export const setSleep = (mode: SleepMode, minutes?: number) => engine().sleep(mode, minutes)
export const extendSleep = (minutes = 5) => engine().extend(minutes)
export const stop = () => engine().stop()
/** Befehle an die Android-App selbst (früher die Leiste oben in der App). */
export type AppAction = 'server' | 'update' | 'updateNow' | 'reload' | 'progressBackup'
export const appCommand = (action: AppAction) => { engine(); android?.app(action) }

type OfflineCommand = { action: 'offlineSetup'; network?: 'wifi' | 'any'; limitGb?: number } | { action: 'offlinePin'; bookId: number; pinned: boolean }
  | { action: 'offlineDownload' | 'offlineDelete'; bookId: number } | { action: 'offlineSync' }
export const offlineCommand = (msg: OfflineCommand) => { engine(); android?.offline(msg) }
type NotifyCommand = { action: 'notify'; on: boolean } | { action: 'notifyPoll' }
export const notifyCommand = (msg: NotifyCommand) => { engine(); android?.notify(msg) }
type ReadAlongCommand = { action: 'readAlong'; bookId: number; on: boolean } | { action: 'readAlongSeek'; section: number; offset: number }
  | { action: 'readAlongModel'; model: string; op: 'use' | 'download' | 'delete' } | { action: 'readAlongText'; section: number }
  | { action: 'readAlongTime'; section: number; offset: number } | { action: 'conflict'; choice: 'local' | 'server' }
/** Knopf «Mitlesen»: App mit Spracherkennung und ein EPUB im Buchordner. */
export const canReadAlong = (st: PlayerState) => st.appBridge >= 7 && !!st.info?.ebook && !!st.readAlong?.supported
export const readAlongCommand = (msg: ReadAlongCommand) => { engine(); android?.readAlong(msg) }
/** Ein Abschnitt des Buchtexts aus der App (dort gespeichert, auch offline). */
export function readAlongText(section: number): Promise<ReadAlongText> {
  return new Promise((resolve, reject) => {
    const list = textWaiters.get(section) ?? []
    list.push(resolve)
    textWaiters.set(section, list)
    if (list.length === 1) readAlongCommand({ action: 'readAlongText', section })
    setTimeout(() => reject(new Error('timeout')), 8000)
  })
}
/** Hörzeit (ms) zu einer Textstelle, -1 wenn die Stelle noch nicht erkannt ist. */
export function readAlongTime(section: number, offset: number): Promise<number> {
  return new Promise(resolve => {
    const k = `${section}:${offset}`
    const list = timeWaiters.get(k) ?? []
    list.push(resolve)
    timeWaiters.set(k, list)
    if (list.length === 1) readAlongCommand({ action: 'readAlongTime', section, offset })
    setTimeout(() => resolve(-1), 3000)
  })
}
/** Antwort auf die Frage nach einem Hörstand-Konflikt. */
export const resolveConflict = (choice: 'local' | 'server') => { readAlongCommand({ action: 'conflict', choice }); patch({ conflict: null }) }
export const offlineBook = (bookId: number | null | undefined) => bookId ? state.offline?.books.find(b => b.id === bookId) ?? null : null

/** Für geladene Bücher Buchinfos und «Als Nächstes» einmal holen, damit der Service Worker sie offline zeigen kann. */
const cached = new Set<number>()
function cacheOffline(o: Offline) {
  if (!navigator.onLine) return
  for (const b of o.books) {
    if (b.state !== 'done' || cached.has(b.id)) continue
    cached.add(b.id)
    api(`/player/book/${b.id}`).catch(() => cached.delete(b.id))
    api(`/player/book/${b.id}/queue`).catch(() => {})
  }
}

/** Sprung mit «Rückgängig» (Kapitel, Lesezeichen, Kapitelliste); kurze Sprünge und Spulen ohne. */
export function seek(ms: number, undoable = true) {
  const from = state.positionMs
  engine().seek(ms)
  if (undoable && Math.abs(ms - from) > 10_000) patch({ undo: { fromMs: from, until: Date.now() + 15_000 } })
}
export function undoJump() {
  const u = state.undo
  if (!u) return
  patch({ undo: null })
  engine().seek(u.fromMs)
}
export const skip = (sec: number) => seek(state.positionMs + sec * 1000, false)
export function chapterJump(dir: -1 | 1) {
  const ch = state.info?.chapters ?? []
  const pos = state.positionMs / 1000
  const i = chapterIndex(ch, pos)
  if (dir < 0) {
    // Im ersten Teil eines Kapitels zum Kapitel davor, sonst an den Anfang des aktuellen
    const target = i > 0 && pos - ch[i].start < 5 ? ch[i - 1].start : ch[Math.max(0, i)]?.start ?? 0
    seek(target * 1000)
  } else if (ch[i + 1]) seek(ch[i + 1].start * 1000)
}

export async function addBookmark(title: string) {
  const bookId = state.bookId
  if (!bookId) return
  await api(`/player/book/${bookId}/bookmarks`, { method: 'POST', body: JSON.stringify({ time: Math.floor(state.positionMs / 1000), title }) })
  loadInfo(bookId, true)
}
export async function deleteBookmark(time: number) {
  const bookId = state.bookId
  if (!bookId) return
  await api(`/player/book/${bookId}/bookmarks/${Math.floor(time)}`, { method: 'DELETE' })
  loadInfo(bookId, true)
}
