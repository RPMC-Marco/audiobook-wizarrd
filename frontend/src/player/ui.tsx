import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import {
  BookOpenText, Bookmark, BookmarkPlus, ChevronDown, CloudCheck, CloudUpload, Copy, Ellipsis, Flag, Gauge, History, ListOrdered, Minus, Moon, Pause,
  PictureInPicture2, Play, Plus, RotateCcw, RotateCw, Search, Settings2, Share2, SkipBack, SkipForward, ThumbsUp, Trash, Undo2, X,
} from 'lucide-react'
import { api, useData } from '../api'
import { Cover, ErrorBox } from '../ui'
import { Stars } from '../Stars'
import { VoiceAsk } from '../Voice'
import { useFeature } from '../session'
import { locale, t } from '../i18n'
import { fmtTime, weekday } from '../dates'
import { RecommendDialog, type Heard } from '../pages/ToReadPage'
import { OfflineMark, PinRow } from './offline'
import { ReadAlongView } from './readalong'
import { SessionsSheet } from './sessions'
import { ReportSheet } from './report'
import {
  addBookmark, answerRating, answerVoice, canReadAlong, chapterIndex, chapterJump, deleteBookmark, extendSleep, getSettings, getState, isDeviceOnly, nightActive, play, seek, setSettings,
  resolveConflict, setDeviceOnly, setSleep, setSpeed, skip, sleepLeft, sleepTarget, SPEEDS, stop, toggle, undoJump, usePlayer, type PlayerState, type Settings, type SleepMode,
} from './store'

// ---------- Formate ----------

export function clock(ms: number) {
  const s = Math.max(0, Math.floor(ms / 1000))
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}` : `${m}:${String(sec).padStart(2, '0')}`
}
export function hoursLeft(ms: number) {
  const min = Math.max(0, Math.round(ms / 60_000))
  return min >= 60 ? t('{{h}} h {{m}} min', { h: Math.floor(min / 60), m: min % 60 }) : t('{{m}} min', { m: min })
}
/** Uhrzeit in ms ab jetzt: «22:14», an einem anderen Tag mit Wochentag. */
export function endsAt(msFromNow: number) {
  const d = new Date(Date.now() + msFromNow)
  const time = fmtTime(d)
  return d.toDateString() === new Date().toDateString() ? time : `${weekday(d)} ${time}`
}
const ago = (at: number) => {
  const s = Math.round((Date.now() - at) / 1000)
  return s < 60 ? t('vor {{n}} s', { n: s }) : t('vor {{n}} min', { n: Math.round(s / 60) })
}

/** Farbe des Covers für den Hintergrund: im Player die mittlere, mit vivid die kräftigste (für grosse Farbflächen). */
export function useCoverColor(src: string | null, vivid = false) {
  const [rgb, setRgb] = useState<string | null>(null)
  useEffect(() => {
    if (!src) { setRgb(null); return }
    const img = new Image()
    img.onload = () => {
      try {
        const c = document.createElement('canvas')
        c.width = c.height = 12
        const g = c.getContext('2d')!
        g.drawImage(img, 0, 0, 12, 12)
        const d = g.getImageData(0, 0, 12, 12).data
        let r = 0, gr = 0, b = 0
        for (let i = 0; i < d.length; i += 4) { r += d[i]; gr += d[i + 1]; b += d[i + 2] }
        const n = d.length / 4
        if (vivid) { setRgb(vividOf(d)); return }
        setRgb(`${Math.round(r / n)}, ${Math.round(gr / n)}, ${Math.round(b / n)}`)
      } catch { setRgb(null) }
    }
    img.src = src
  }, [src, vivid])
  return rgb
}

/** Häufigster kräftiger Farbton: Pixel nach Farbton sammeln, gesättigte zählen mehr. Die Ecke rechts unten zählt nicht,
 *  dort klebt bei vielen Covern das gelbe Band von Audible. */
function vividOf(d: Uint8ClampedArray): string | null {
  const bins = Array.from({ length: 12 }, () => [0, 0, 0, 0])
  for (let i = 0; i < d.length; i += 4) {
    const at = i / 4
    if (at % 12 + Math.floor(at / 12) >= 15) continue
    const [r, g, b] = [d[i], d[i + 1], d[i + 2]], hi = Math.max(r, g, b), c = hi - Math.min(r, g, b)
    if (c < 12) continue
    const hue = hi === r ? ((g - b) / c + 6) % 6 : hi === g ? (b - r) / c + 2 : (r - g) / c + 4
    const bin = bins[Math.floor(hue * 2) % 12]
    bin[0] += c * r; bin[1] += c * g; bin[2] += c * b; bin[3] += c
  }
  const top = bins.reduce((a, b) => b[3] > a[3] ? b : a)
  return top[3] ? top.slice(0, 3).map(v => Math.round(v / top[3])).join(', ') : null
}

function chapterOf(st: PlayerState) {
  const ch = st.info?.chapters ?? []
  const i = chapterIndex(ch, st.positionMs / 1000)
  return { list: ch, i, cur: ch[i] ?? null }
}

/** Zeigt der Player Lesezeichen oder Timer offen, merkt er sich das Blatt hier. */
type SheetKey = 'chapters' | 'speed' | 'sleep' | 'bookmarks' | 'more' | 'share' | 'settings' | 'recommend' | 'history' | 'report' | null

// ---------- Allgemeine Bausteine ----------

export function Sheet({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  // Schliessen über Kreuz, Hintergrund, Esc oder Herunterwischen gleitet erst hinaus
  const [leaving, setLeaving] = useState(false)
  const [dy, setDy] = useState<number | null>(null)
  const [pull, setPull] = useState({ h: 1, swiping: false })
  // Die Einblend-Animation hält ihr Ende fest und würde das Mitziehen überdecken, deshalb danach weg
  const [shown, setShown] = useState(false)
  const gone = useRef(false)
  const panel = useRef<HTMLDivElement>(null)
  const body = useRef<HTMLDivElement>(null)
  // onClose ist meist eine neue Funktion je Darstellung; der Wisch darf dadurch nicht neu beginnen
  const done = useRef(onClose)
  useEffect(() => { done.current = onClose })
  const close = useCallback(() => {
    if (gone.current) return
    gone.current = true
    setLeaving(true)
    setTimeout(onClose, 200)
  }, [onClose])
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); close() } }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  }, [close])
  // Nach unten wischen (an der Kopfzeile oder im Inhalt, wenn er ganz oben steht) zieht das Blatt mit und schliesst es
  // ab einem Viertel der Höhe oder bei schnellem Wisch. Eigene Touch-Ereignisse, damit der Inhalt dabei nicht scrollt.
  useEffect(() => {
    const el = panel.current
    if (!el || window.matchMedia('(min-width: 640px)').matches) return
    let y0: number | null = null, last = 0, lastT = 0, v = 0, pulling = false
    const start = (e: TouchEvent) => { y0 = e.touches[0].clientY; last = y0; lastT = e.timeStamp; v = 0; pulling = false }
    const move = (e: TouchEvent) => {
      if (y0 === null) return
      const y = e.touches[0].clientY
      if (y !== last) { v = (y - last) / Math.max(1, e.timeStamp - lastT); last = y; lastT = e.timeStamp }
      const top = (body.current?.scrollTop ?? 0) <= 0 || !body.current?.contains(e.target as Node)
      if (!pulling && top && y - y0 > 6) { pulling = true; y0 = y; setPull({ h: el.offsetHeight, swiping: true }) }
      if (!pulling) return
      e.preventDefault()
      setDy(Math.max(0, y - y0))
    }
    const end = () => {
      if (pulling) {
        const d = last - (y0 ?? last)
        setPull(p => ({ ...p, swiping: false }))
        if (v > 0.5 || d > el.offsetHeight / 4) { setDy(el.offsetHeight); gone.current = true; setTimeout(() => done.current(), 220) }
        else setDy(null)
      }
      y0 = null; pulling = false
    }
    el.addEventListener('touchstart', start, { passive: true })
    el.addEventListener('touchmove', move, { passive: false })
    el.addEventListener('touchend', end)
    el.addEventListener('touchcancel', end)
    return () => {
      el.removeEventListener('touchstart', start); el.removeEventListener('touchmove', move)
      el.removeEventListener('touchend', end); el.removeEventListener('touchcancel', end)
    }
  }, [])
  const { h, swiping } = pull
  // Am Seitenende eingehängt: In der Seite selbst läge das Blatt unter Miniplayer und Leiste, und die Einblendung der
  // Seite (transform) machte aus «am Bildschirm unten» «am Ende der Seite unten».
  return createPortal(
    <div className={`fixed inset-0 z-[60] flex items-end justify-center bg-black/55 sm:items-center sm:p-4 ${leaving ? 'anim-fade-out' : 'anim-fade'}`} onClick={close}
      style={dy !== null ? { opacity: 1 - Math.min(1, dy / h) * 0.8, transition: swiping ? 'none' : 'opacity .22s ease' } : undefined}>
      <div ref={panel} role="dialog" aria-modal="true" aria-label={title} onClick={e => e.stopPropagation()} onAnimationEnd={e => { if (e.target === e.currentTarget) setShown(true) }}
        className={`${leaving ? 'anim-sheet-out' : shown ? '' : 'anim-sheet'} flex max-h-[85dvh] w-full flex-col rounded-t-2xl border border-line bg-surface shadow-2xl sm:rounded-2xl ${wide ? 'sm:max-w-lg' : 'sm:max-w-md'}`}
        style={{ paddingBottom: 'env(safe-area-inset-bottom, 0px)', ...(dy !== null && { transform: `translateY(${dy}px)`, transition: swiping ? 'none' : 'transform .22s cubic-bezier(.32,.72,0,1)' }) }}>
        <span className="mx-auto mt-2 h-1 w-9 shrink-0 rounded-full bg-line sm:hidden" aria-hidden />
        <div className="flex items-center gap-2 border-b border-line px-4 pb-3 pt-1 sm:pt-3">
          <h2 className="flex-1 text-base font-semibold">{title}</h2>
          <button type="button" onClick={close} aria-label={t('Schliessen')} className="grid h-10 w-10 place-items-center rounded-lg text-muted hover:bg-surface-2 hover:text-text"><X size={18} aria-hidden /></button>
        </div>
        <div ref={body} className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">{children}</div>
      </div>
    </div>,
    document.body,
  )
}

const pill = (on: boolean) => `inline-flex min-h-10 items-center justify-center gap-1.5 rounded-full border px-3 text-sm font-medium transition-colors ${
  on ? 'border-accent bg-accent/15 text-accent' : 'border-line bg-surface-2 text-text hover:border-accent'}`

function Toggle({ label, hint, value, onChange }: { label: string; hint?: string; value: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex min-h-11 cursor-pointer items-center gap-3">
      <span className="min-w-0 flex-1"><span className="block text-sm">{label}</span>{hint && <span className="block text-xs text-muted">{hint}</span>}</span>
      <input type="checkbox" checked={value} onChange={e => onChange(e.target.checked)} className="h-5 w-5 accent-[var(--accent)]" />
    </label>
  )
}

function Num({ label, value, min, max, step = 1, unit, onChange }: { label: string; value: number; min: number; max: number; step?: number; unit: string; onChange: (v: number) => void }) {
  const set = (v: number) => onChange(Math.min(max, Math.max(min, v)))
  return (
    <div className="flex min-h-11 items-center gap-3">
      <span className="min-w-0 flex-1 text-sm">{label}</span>
      <button type="button" onClick={() => set(value - step)} aria-label={t('{{v0}} verringern', { v0: label })} className="grid h-9 w-9 place-items-center rounded-lg border border-line"><Minus size={15} aria-hidden /></button>
      <span className="tabular w-16 text-center text-sm font-semibold">{value} {unit}</span>
      <button type="button" onClick={() => set(value + step)} aria-label={t('{{v0}} erhöhen', { v0: label })} className="grid h-9 w-9 place-items-center rounded-lg border border-line"><Plus size={15} aria-hidden /></button>
    </div>
  )
}

// ---------- Fortschritt ----------

/** Buch als Zeitstrahl, an den Kapitelgrenzen geteilt; gelbe Striche sind Lesezeichen. */
function BookBar({ st }: { st: PlayerState }) {
  const dur = st.durationMs || 1
  const { list } = chapterOf(st)
  const marks = st.info?.bookmarks ?? []
  const pct = Math.min(100, (st.positionMs / dur) * 100)
  return (
    <div className="relative h-1.5 w-full overflow-hidden rounded-full bg-line" aria-hidden>
      <div className="absolute inset-y-0 left-0 bg-text/90" style={{ width: `${pct}%` }} />
      {list.length > 1 && list.length <= 120 && list.slice(1).map(c => (
        <span key={c.start} className="absolute inset-y-0 w-[2px] bg-bg/80" style={{ left: `${(c.start * 1000 / dur) * 100}%` }} />
      ))}
      {marks.map(m => <span key={m.time} className="absolute -inset-y-1 w-[3px] rounded bg-warn" style={{ left: `${(m.time * 1000 / dur) * 100}%` }} />)}
    </div>
  )
}

/** Zeitstrahl des aktuellen Kapitels zum Spulen (ohne Kapitel: ganzes Buch). */
function Scrubber({ st }: { st: PlayerState }) {
  const { cur } = chapterOf(st)
  const from = cur ? cur.start * 1000 : 0
  const to = cur ? cur.end * 1000 : st.durationMs
  const [drag, setDrag] = useState<number | null>(null)
  const pos = drag ?? Math.min(Math.max(st.positionMs, from), to)
  const commit = (v: number) => { seek(v, false); setDrag(null) }
  const left = (to - pos) / st.speed
  return (
    <div>
      <input type="range" min={from} max={Math.max(from + 1, to)} step={1000} value={pos} disabled={!st.durationMs}
        aria-label={cur ? t('Position im Kapitel') : t('Position im Hörbuch')} aria-valuetext={`${clock(pos - from)} / ${clock(to - from)}`}
        onChange={e => setDrag(Number(e.target.value))} onPointerUp={e => commit(Number(e.currentTarget.value))}
        onKeyUp={e => { if (drag !== null) commit(Number(e.currentTarget.value)) }}
        className="h-7 w-full cursor-pointer accent-[var(--text)]" />
      <div className="flex justify-between text-xs tabular text-muted">
        <span>{clock(pos - from)}</span>
        <span>{t('endet {{v0}}', { v0: endsAt(left) })}</span>
        <span>−{clock(left)}</span>
      </div>
    </div>
  )
}

function SyncChip({ st }: { st: PlayerState }) {
  if (st.syncPending) return <span className="inline-flex items-center gap-1 rounded-full border border-warn/40 px-2 py-1 text-xs text-warn" title={t('Der Fortschritt wird übertragen, sobald der Server erreichbar ist')}><CloudUpload size={13} aria-hidden />{t('wartet')}</span>
  if (!st.syncedAt) return null
  return <span className="inline-flex items-center gap-1 rounded-full border border-ok/35 px-2 py-1 text-xs text-ok" title={t('Fortschritt an Audiobookshelf übertragen')}><CloudCheck size={13} aria-hidden />{ago(st.syncedAt)}</span>
}

// ---------- Steuerung ----------

export function Controls({ st, size = 'big' }: { st: PlayerState; size?: 'big' | 'small' }) {
  const s = getSettings()
  const big = size === 'big'
  const icon = big ? 26 : 20
  const btn = `relative grid place-items-center rounded-full text-text/85 transition-transform duration-150 hover:text-text active:scale-90 ${big ? 'h-12 w-12' : 'h-10 w-10'}`
  return (
    <div className="flex items-center justify-between">
      <button type="button" className={btn} onClick={() => chapterJump(-1)} aria-label={t('Kapitel zurück')}><SkipBack size={icon - 4} aria-hidden /></button>
      <button type="button" className={btn} onClick={() => skip(-s.skipBack)} aria-label={t('{{n}} Sekunden zurück', { n: s.skipBack })}>
        <RotateCcw size={icon} aria-hidden /><span className="absolute text-[0.5625rem] font-bold">{s.skipBack}</span>
      </button>
      <button type="button" onClick={toggle} aria-label={st.playing ? t('Pause') : t('Abspielen')} disabled={st.loading}
        className={`grid place-items-center rounded-full bg-text text-bg transition-transform active:scale-95 disabled:opacity-60 ${big ? 'h-16 w-16' : 'h-12 w-12'}`}>
        {st.playing ? <Pause size={big ? 28 : 22} fill="currentColor" aria-hidden /> : <Play size={big ? 28 : 22} fill="currentColor" aria-hidden className="translate-x-0.5" />}
      </button>
      <button type="button" className={btn} onClick={() => skip(s.skipForward)} aria-label={t('{{n}} Sekunden vor', { n: s.skipForward })}>
        <RotateCw size={icon} aria-hidden /><span className="absolute text-[0.5625rem] font-bold">{s.skipForward}</span>
      </button>
      <button type="button" className={btn} onClick={() => chapterJump(1)} aria-label={t('Nächstes Kapitel')}><SkipForward size={icon - 4} aria-hidden /></button>
    </div>
  )
}

function sleepLabel(st: PlayerState) {
  const left = sleepLeft(st.sleep, st.positionMs, st.speed)
  if (left == null) return t('Timer')
  return st.sleep.targetMs != null ? endsAt(left) : clock(left)
}

// ---------- Blätter ----------

function ChaptersSheet({ st, onClose }: { st: PlayerState; onClose: () => void }) {
  const { list, i } = chapterOf(st)
  const [q, setQ] = useState('')
  const cur = useRef<HTMLLIElement>(null)
  useEffect(() => { cur.current?.scrollIntoView({ block: 'center' }) }, [])
  const shown = list.map((c, k) => ({ c, k })).filter(x => !q || x.c.title.toLowerCase().includes(q.toLowerCase()))
  return (
    <Sheet title={t('Kapitel ({{n}})', { n: list.length })} onClose={onClose}>
      {list.length > 8 && (
        <label className="mb-3 flex h-10 items-center gap-2 rounded-lg border border-line bg-bg px-3">
          <Search size={15} aria-hidden className="text-faint" />
          <input id="chapter-search" value={q} onChange={e => setQ(e.target.value)} placeholder={t('Kapitel suchen')} className="min-w-0 flex-1 bg-transparent text-sm outline-none" />
        </label>
      )}
      {!list.length && <p className="text-sm text-muted">{t('Dieses Hörbuch hat keine Kapitel.')}</p>}
      <ul className="flex flex-col">
        {shown.map(({ c, k }) => (
          <li key={k} ref={k === i ? cur : undefined}>
            <button type="button" onClick={() => { seek(c.start * 1000); onClose() }}
              className={`flex min-h-11 w-full items-center gap-3 rounded-lg px-2 text-left text-sm hover:bg-surface-2 ${k === i ? 'font-semibold text-accent' : k < i ? 'text-faint' : ''}`}>
              <span className="tabular w-8 shrink-0 text-xs text-faint">{k + 1}</span>
              <span className="min-w-0 flex-1 truncate">{c.title || t('Kapitel {{n}}', { n: k + 1 })}</span>
              <span className="tabular shrink-0 text-xs text-muted">{clock((c.end - c.start) * 1000)}</span>
            </button>
          </li>
        ))}
      </ul>
    </Sheet>
  )
}

function SpeedSheet({ st, onClose }: { st: PlayerState; onClose: () => void }) {
  return (
    <Sheet title={t('Tempo')} onClose={onClose}>
      <div className="flex items-center gap-3">
        <button type="button" onClick={() => setSpeed(st.speed - 0.05)} aria-label={t('Langsamer')} className="grid h-11 w-11 place-items-center rounded-full border border-line"><Minus size={18} aria-hidden /></button>
        <p className="tabular flex-1 text-center font-[family-name:var(--font-display)] text-3xl font-bold">{st.speed.toLocaleString(locale(), { minimumFractionDigits: 2 })}×</p>
        <button type="button" onClick={() => setSpeed(st.speed + 0.05)} aria-label={t('Schneller')} className="grid h-11 w-11 place-items-center rounded-full border border-line"><Plus size={18} aria-hidden /></button>
      </div>
      <input type="range" min={0.5} max={3} step={0.05} value={st.speed} onChange={e => setSpeed(Number(e.target.value))} aria-label={t('Tempo')} className="mt-4 h-7 w-full accent-[var(--accent)]" />
      <div className="mt-3 flex flex-wrap justify-center gap-2">
        {SPEEDS.map(s => <button key={s} type="button" onClick={() => setSpeed(s)} className={pill(Math.abs(st.speed - s) < 0.001)}>{s.toLocaleString(locale())}×</button>)}
      </div>
      <p className="mt-4 text-center text-xs text-muted">{t('Das Tempo gilt für dieses Buch und bleibt gespeichert.')}</p>
    </Sheet>
  )
}

function SleepSheet({ st, onClose }: { st: PlayerState; onClose: () => void }) {
  const s = getSettings()
  const ch = st.info?.chapters ?? []
  const preview = (mode: SleepMode) => {
    const sl = sleepTarget(mode, st.positionMs, ch, st.speed, s)
    const left = sleepLeft(sl, st.positionMs, st.speed) ?? 0
    const at = sl.targetMs != null ? chapterIndex(ch, sl.targetMs / 1000 - 0.5) : -1
    return at >= 0 ? t('hält {{v0}} am Ende von Kapitel {{v1}}', { v0: endsAt(left), v1: at + 1 }) : t('hält {{v0}}', { v0: endsAt(left) })
  }
  const left = sleepLeft(st.sleep, st.positionMs, st.speed)
  const pick = (mode: SleepMode, minutes?: number) => { setSleep(mode, minutes); onClose() }
  return (
    <Sheet title={t('Schlaf-Timer')} onClose={onClose}>
      {left != null && (
        <div className="mb-4 flex items-center gap-3 rounded-xl border border-accent/40 bg-accent/10 p-3">
          <Moon size={20} aria-hidden className="text-accent" />
          <div className="min-w-0 flex-1">
            <p className="tabular text-lg font-semibold">{clock(left)}</p>
            <p className="text-xs text-muted">{t('hält {{v0}}', { v0: endsAt(left) })}{s.fade ? t(' · blendet die letzten 30 s aus') : ''}</p>
          </div>
          <button type="button" onClick={() => extendSleep(5)} className={pill(false)}>+5 min</button>
          <button type="button" onClick={() => pick('off')} className={pill(false)}>{t('Aus')}</button>
        </div>
      )}
      <div className="flex flex-col gap-2">
        <button type="button" onClick={() => pick('smart')} className="rounded-xl border border-line p-3 text-left hover:border-accent">
          <span className="block text-sm font-semibold">{t('Klug ({{a}}–{{b}} min)', { a: s.smartFrom, b: s.smartTo })}</span>
          <span className="block text-xs text-muted">{preview('smart')}</span>
        </button>
        <button type="button" onClick={() => pick('chapter')} className="rounded-xl border border-line p-3 text-left hover:border-accent">
          <span className="block text-sm font-semibold">{t('Am Kapitelende')}</span>
          <span className="block text-xs text-muted">{preview('chapter')}</span>
        </button>
        <div className="flex flex-wrap gap-2 pt-1">
          {[10, 15, 30, 45, 60, 90].map(m => <button key={m} type="button" onClick={() => pick('minutes', m)} className={pill(false)}>{m} min</button>)}
        </div>
      </div>
      <div className="mt-5 border-t border-line pt-3">
        <Toggle label={t('Sanft ausblenden')} hint={t('Die letzten 30 Sekunden werden leiser')} value={s.fade} onChange={fade => setSettings({ fade })} />
        <Toggle label={t('Hinweiston')} hint={t('Leiser Ton 30 Sekunden vor dem Ende')} value={s.tone} onChange={tone => setSettings({ tone })} />
        <Toggle label={t('Schütteln verlängert')} hint={t('Handy schütteln gibt 5 Minuten mehr')} value={s.shake} onChange={shake => setSettings({ shake })} />
        <Toggle label={t('Timer wiederholen')} hint={t('Bis 30 Minuten nach dem Stopp startet Weiterhören, auch per Kopfhörer, denselben Timer neu')} value={s.repeat} onChange={repeat => setSettings({ repeat })} />
        <NightSettings s={s} />
      </div>
    </Sheet>
  )
}

function NightSettings({ s }: { s: Settings }) {
  const n = s.night
  const set = (p: Partial<Settings['night']>) => setSettings({ night: { ...n, ...p } })
  return (
    <div className="mt-2 rounded-xl bg-surface-2 p-3">
      <Toggle label={t('Nachts automatisch')} hint={nightActive(s) ? t('Gerade aktiv') : t('Startet den Timer, wenn du in diesem Zeitraum abspielst')} value={n.enabled} onChange={enabled => set({ enabled })} />
      {n.enabled && (
        <div className="mt-1 flex flex-wrap items-center gap-2 text-sm">
          <label className="flex items-center gap-1.5">{t('von')}<input id="night-from" type="time" value={n.from} onChange={e => set({ from: e.target.value || '22:00' })} className="h-9 rounded-lg border border-line bg-bg px-2" /></label>
          <label className="flex items-center gap-1.5">{t('bis')}<input id="night-to" type="time" value={n.to} onChange={e => set({ to: e.target.value || '05:00' })} className="h-9 rounded-lg border border-line bg-bg px-2" /></label>
          <select id="night-mode" value={n.mode} onChange={e => set({ mode: e.target.value as Settings['night']['mode'] })} aria-label={t('Art des Timers')} className="h-9 rounded-lg border border-line bg-bg px-2">
            <option value="smart">{t('Klug')}</option>
            <option value="chapter">{t('Kapitelende')}</option>
            <option value="minutes">{t('{{n}} Minuten', { n: s.sleepMinutes })}</option>
          </select>
        </div>
      )}
    </div>
  )
}

function BookmarksSheet({ st, onClose }: { st: PlayerState; onClose: () => void }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const marks = st.info?.bookmarks ?? []
  const add = async () => {
    setBusy(true); setErr(null)
    try { await addBookmark(note || chapterOf(st).cur?.title || t('Lesezeichen')); setNote('') } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <Sheet title={t('Lesezeichen')} onClose={onClose}>
      <div className="flex gap-2">
        <input id="bookmark-note" value={note} onChange={e => setNote(e.target.value)} maxLength={200} placeholder={t('Notiz (optional)')}
          onKeyDown={e => { if (e.key === 'Enter') add() }} className="h-11 min-w-0 flex-1 rounded-lg border border-line bg-bg px-3 text-sm" />
        <button type="button" onClick={add} disabled={busy} className="inline-flex h-11 items-center gap-1.5 rounded-lg bg-accent-strong px-3 text-sm font-semibold text-on-accent disabled:opacity-50">
          <BookmarkPlus size={16} aria-hidden />{t('Bei {{v0}}', { v0: clock(st.positionMs) })}
        </button>
      </div>
      {err && <ErrorBox message={err} plain />}
      <ul className="mt-3 flex flex-col">
        {!marks.length && <li className="py-3 text-sm text-muted">{t('Noch keine Lesezeichen in diesem Buch.')}</li>}
        {marks.map(m => (
          <li key={m.time} className="flex items-center gap-2 border-t border-line first:border-t-0">
            <button type="button" onClick={() => { seek(m.time * 1000); onClose() }} className="flex min-h-12 min-w-0 flex-1 items-center gap-3 text-left text-sm hover:text-accent">
              <span className="tabular w-16 shrink-0 text-xs text-warn">{clock(m.time * 1000)}</span>
              <span className="min-w-0 flex-1 truncate">{m.title}</span>
            </button>
            <button type="button" onClick={() => deleteBookmark(m.time).catch(e => setErr((e as Error).message))} aria-label={t('Lesezeichen löschen')}
              className="grid h-10 w-10 place-items-center rounded-lg text-faint hover:bg-surface-2 hover:text-bad"><Trash size={15} aria-hidden /></button>
          </li>
        ))}
      </ul>
    </Sheet>
  )
}

function ShareSheet({ st, onClose }: { st: PlayerState; onClose: () => void }) {
  const [seconds, setSeconds] = useState(30)
  const [ending, setEnding] = useState(true)
  const [link, setLink] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const start = Math.max(0, ending ? st.positionMs / 1000 - seconds : st.positionMs / 1000)
  const create = async () => {
    setErr(null)
    try {
      const r = await api<{ path: string }>('/player/share', { method: 'POST', body: JSON.stringify({ book_id: st.bookId, start, seconds }) })
      setLink(location.origin + r.path)
    } catch (e) { setErr((e as Error).message) }
  }
  const copy = async () => {
    if (!link) return
    try { await navigator.clipboard.writeText(link); setCopied(true) } catch { setCopied(false) }
  }
  return (
    <Sheet title={t('Stelle teilen')} onClose={onClose}>
      <p className="text-sm text-muted">{t('Andere ABW-Benutzer öffnen den Ausschnitt auf einer eigenen Seite. Beim Empfänger zählt nichts davon, weder Fortschritt noch Statistik. Der Link gilt 30 Tage.')}</p>
      <div className="mt-4 flex gap-2">
        <button type="button" onClick={() => { setEnding(true); setLink(null) }} className={pill(ending)}>{t('Bis hier')}</button>
        <button type="button" onClick={() => { setEnding(false); setLink(null) }} className={pill(!ending)}>{t('Ab hier')}</button>
      </div>
      <label className="mt-4 block text-sm">
        <span className="flex justify-between"><span>{t('Länge')}</span><span className="tabular font-semibold">{clock(seconds * 1000)}</span></span>
        <input id="share-seconds" type="range" min={5} max={300} step={5} value={seconds} onChange={e => { setSeconds(Number(e.target.value)); setLink(null) }} className="mt-1 h-7 w-full accent-[var(--accent)]" />
      </label>
      <p className="tabular mt-1 text-xs text-muted">{t('Von {{a}} bis {{b}}', { a: clock(start * 1000), b: clock((start + seconds) * 1000) })}</p>
      {err && <ErrorBox message={err} plain />}
      {link ? (
        <div className="mt-4 flex flex-col gap-2">
          <input readOnly value={link} onFocus={e => e.target.select()} aria-label={t('Link zur Stelle')} className="h-11 rounded-lg border border-line bg-bg px-3 text-sm" />
          <div className="flex gap-2">
            <button type="button" onClick={copy} className="inline-flex h-11 flex-1 items-center justify-center gap-2 rounded-lg bg-accent-strong text-sm font-semibold text-on-accent"><Copy size={15} aria-hidden />{copied ? t('Kopiert') : t('Link kopieren')}</button>
            {typeof navigator.share === 'function' && <button type="button" onClick={() => navigator.share({ title: st.title, url: link }).catch(() => undefined)} className="inline-flex h-11 items-center gap-2 rounded-lg border border-line px-4 text-sm"><Share2 size={15} aria-hidden />{t('Teilen')}</button>}
          </div>
        </div>
      ) : (
        <button type="button" onClick={create} className="mt-4 inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-accent-strong text-sm font-semibold text-on-accent"><Share2 size={15} aria-hidden />{t('Link erstellen')}</button>
      )}
    </Sheet>
  )
}

/** Player-Einstellungen (Konto oder nur dieses Gerät): im Player als Blatt und unter Einstellungen › Hören & Player. */
export function PlayerSettingsFields() {
  usePlayer()  // nach setSettings neu zeichnen
  const s = getSettings()
  return (
    <>
      <Toggle label={t('Nur auf diesem Gerät')} hint={isDeviceOnly() ? t('Diese Werte gelten nur hier. Ausschalten übernimmt die Einstellungen deines Kontos.') : t('Gelten für dein Konto auf allen Geräten, auch in der App.')}
        value={isDeviceOnly()} onChange={setDeviceOnly} />
      <Num label={t('Zurückspringen')} value={s.skipBack} min={5} max={60} step={5} unit="s" onChange={skipBack => setSettings({ skipBack })} />
      <Num label={t('Vorspringen')} value={s.skipForward} min={5} max={60} step={5} unit="s" onChange={skipForward => setSettings({ skipForward })} />
      <Toggle label={t('Nach einer Pause zurückspulen')} hint={t('Ab 1 min Pause 5 s, ab 10 min 15 s, ab 1 h 30 s')} value={s.rewind} onChange={rewind => setSettings({ rewind })} />
      <Toggle label={t('Nächstes Buch automatisch')} hint={t('Nach dem Buchende weiter mit dem nächsten Band oder der nächsten Serie unter «Als Nächstes»')} value={s.autoNext} onChange={autoNext => setSettings({ autoNext })} />
      <div className="mt-3 border-t border-line pt-3">
        <Num label={t('Timer in Minuten')} value={s.sleepMinutes} min={5} max={120} step={5} unit="min" onChange={sleepMinutes => setSettings({ sleepMinutes })} />
        <Num label={t('Klug ab')} value={s.smartFrom} min={5} max={s.smartTo - 5} step={5} unit="min" onChange={smartFrom => setSettings({ smartFrom })} />
        <Num label={t('Klug bis')} value={s.smartTo} min={s.smartFrom + 5} max={120} step={5} unit="min" onChange={smartTo => setSettings({ smartTo })} />
        <NightSettings s={s} />
      </div>
    </>
  )
}

function SettingsSheet({ onClose }: { onClose: () => void }) {
  return (
    <Sheet title={t('Player-Einstellungen')} onClose={onClose}>
      <PlayerSettingsFields />
    </Sheet>
  )
}

/** Empfehlen aus dem Player: nutzt den Dialog von «Weiterempfehlen». */
function RecommendFromPlayer({ st, onClose }: { st: PlayerState; onClose: () => void }) {
  const heard = useData<Heard[]>('/toread/heard')
  if (!heard.data) return null
  const known = heard.data.find(h => h.id === st.bookId)
  const book: Heard = known ?? {
    id: st.bookId!, title: st.info?.title ?? st.title, sequence: st.info?.sequence ?? null, author: st.info?.author ?? null, lang: '', series: st.info?.series ?? null,
    series_id: null, finished_at: '', key: '', cover: st.cover, sent_to: [], count: 0, series_books: null, series_hours: null, blocked: [],
  }
  return <RecommendDialog book={book} onClose={onClose} onSent={() => undefined} />
}

function MoreSheet({ st, open, onClose, onRead, onPopOut }: { st: PlayerState; open: (k: SheetKey) => void; onClose: () => void; onRead: () => void; onPopOut?: () => void }) {
  const row = 'flex min-h-12 w-full items-center gap-3 rounded-lg px-2 text-left text-sm hover:bg-surface-2'
  return (
    <Sheet title={t('Mehr')} onClose={onClose}>
      {canReadAlong(st) && <button type="button" className={row} onClick={() => { onRead(); onClose() }}><BookOpenText size={18} aria-hidden className="text-accent" />{t('Mitlesen')}</button>}
      <button type="button" className={row} onClick={() => open('share')}><Share2 size={18} aria-hidden className="text-accent" />{t('Stelle teilen')}</button>
      <button type="button" className={row} onClick={() => open('speed')}><Gauge size={18} aria-hidden className="text-accent" />{t('Tempo')} · {st.speed.toLocaleString(locale())}×</button>
      <button type="button" className={row} onClick={() => open('recommend')}><ThumbsUp size={18} aria-hidden className="text-accent" />{t('Empfehlen')}</button>
      {onPopOut && <button type="button" className={row} onClick={() => { onPopOut(); onClose() }}><PictureInPicture2 size={18} aria-hidden className="text-accent" />{t('Kleines Fenster (bleibt im Vordergrund)')}</button>}
      {st.bookId && <PinRow bookId={st.bookId} className={row} />}
      <button type="button" className={row} onClick={() => open('settings')}><Settings2 size={18} aria-hidden className="text-accent" />{t('Player-Einstellungen')}</button>
      {st.bookId && <button type="button" className={row} onClick={() => open('report')}><Flag size={18} aria-hidden className="text-accent" />{t('Problem melden')}</button>}
      <button type="button" className={row} onClick={() => { stop(); onClose() }}><X size={18} aria-hidden className="text-bad" />{t('Wiedergabe beenden')}</button>
    </Sheet>
  )
}

// ---------- Als Nächstes ----------

interface NextEntry { key: string; series: string | null; cover: string | null; next_series?: boolean; book: { id: number; title: string; sequence: string | null; runtime_min: number | null; state: string; abs_item_id: string | null } }
/** Läuft ein Buch, kommen zuerst seine weiteren Bände, sonst die aktuelle Wiedergabeliste. */
export function useNext(bookId: number | null) {
  const d = useData<{ next: NextEntry[] }>(bookId ? `/player/book/${bookId}/queue` : '/toread', 60000, true)
  return { ...d, list: (d.data?.next ?? []).filter(x => x.book.state === 'owned' && x.book.abs_item_id) }
}

function nextLabel(x: NextEntry) {
  return x.series && x.book.sequence ? `${x.series} ${x.book.sequence}` : x.book.title
}

/** Ein Band der laufenden Serie oder, als letzte Zeile, die nächste Serie als Ausblick. */
function NextRow({ x, onPlay }: { x: NextEntry; onPlay?: () => void }) {
  const b = x.book
  return (
    <li className={`flex items-center gap-3 py-1.5 ${x.next_series ? 'mt-2 border-t border-line pt-3.5' : ''}`}>
      <Cover src={x.cover ?? (b.abs_item_id ? `/api/cover/${b.abs_item_id}` : null)} alt={b.title} className="w-11 shrink-0 rounded-md" />
      {x.next_series ? (
        <div className="min-w-0 flex-1">
          <p className="text-[0.6875rem] font-semibold uppercase tracking-wider text-accent">{t('Nächste Serie')}</p>
          <p className="truncate text-sm font-medium">{x.series ?? b.title}</p>
        </div>
      ) : (
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-1.5 text-sm font-medium"><span className="truncate">{nextLabel(x)}</span><OfflineMark bookId={b.id} /></p>
          <p className="truncate text-xs text-muted">{[x.series && b.title, b.runtime_min && t('{{n}} h', { n: Math.round(b.runtime_min / 60) })].filter(Boolean).join(' · ')}</p>
        </div>
      )}
      <button type="button" onClick={() => { play(b.id); onPlay?.() }} aria-label={t('{{v0}} abspielen', { v0: b.title })} className="grid h-10 w-10 place-items-center rounded-full text-accent transition-transform hover:bg-surface-2 active:scale-90"><Play size={18} aria-hidden /></button>
    </li>
  )
}

// ---------- Lasche «Als Nächstes» (Handy) ----------

const PEEK = 56
const clamp01 = (v: number) => Math.min(1, Math.max(0, v))

/** Liste zum Hochziehen: folgt dem Finger, rastet offen oder zu ein (nach Richtung und Tempo der Bewegung).
 *  Tippen auf die Lasche öffnet und schliesst, Tippen daneben schliesst. */
function QueueDrawer({ next, loading, onPlay }: { next: NextEntry[]; loading: boolean; onPlay: () => void }) {
  const [p, setP] = useState(0)
  const [dragging, setDragging] = useState(false)
  const [h, setH] = useState(PEEK)
  const box = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const g = useRef<{ y: number; p: number; lastY: number; lastT: number; v: number; moved: boolean } | null>(null)
  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(() => setH(el.offsetHeight))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  useEffect(() => {
    if (p < 1) return
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); setP(0) } }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  }, [p])
  const travel = Math.max(1, h - PEEK)
  // Offene Liste ganz oben nach unten ziehen schliesst sie (wie bei Blättern in Apps). Eigene Touch-Ereignisse,
  // weil nur so das Scrollen der Liste an dieser Stelle unterdrückt werden kann.
  useEffect(() => {
    const el = list.current
    if (!el) return
    let y0: number | null = null, last = 0, lastT = 0, v = 0, pulling = false
    const start = (e: TouchEvent) => { y0 = e.touches[0].clientY; last = y0; lastT = e.timeStamp; pulling = false }
    const move = (e: TouchEvent) => {
      if (y0 === null) return
      const y = e.touches[0].clientY
      if (!pulling && el.scrollTop <= 0 && y - y0 > 6) { pulling = true; y0 = y; setDragging(true) }
      if (y !== last) { v = (y - last) / Math.max(1, e.timeStamp - lastT); last = y; lastT = e.timeStamp }
      if (!pulling) return
      e.preventDefault()
      setP(clamp01(1 - (y - y0) / travel))
    }
    const end = () => {
      if (pulling) { setDragging(false); setP(cur => (v > 0.25 || cur < 0.8 ? 0 : 1)) }
      y0 = null; pulling = false
    }
    el.addEventListener('touchstart', start, { passive: true })
    el.addEventListener('touchmove', move, { passive: false })
    el.addEventListener('touchend', end)
    el.addEventListener('touchcancel', end)
    return () => {
      el.removeEventListener('touchstart', start); el.removeEventListener('touchmove', move)
      el.removeEventListener('touchend', end); el.removeEventListener('touchcancel', end)
    }
  }, [travel])
  const down = (e: React.PointerEvent) => {
    e.currentTarget.setPointerCapture(e.pointerId)
    g.current = { y: e.clientY, p, lastY: e.clientY, lastT: e.timeStamp, v: 0, moved: false }
    setDragging(true)
  }
  const move = (e: React.PointerEvent) => {
    const d = g.current
    if (!d) return
    if (Math.abs(e.clientY - d.y) > 5) d.moved = true
    if (e.clientY !== d.lastY) {
      d.v = (e.clientY - d.lastY) / Math.max(1, e.timeStamp - d.lastT)
      d.lastY = e.clientY; d.lastT = e.timeStamp
    }
    if (d.moved) setP(clamp01(d.p - (e.clientY - d.y) / travel))
  }
  const up = () => {
    const d = g.current
    g.current = null
    setDragging(false)
    if (!d) return
    // Schon ein kurzer Zug (ein Fünftel) oder ein schneller Wisch reicht, um den Zustand zu wechseln
    if (!d.moved) setP(d.p > 0.5 ? 0 : 1)
    else if (d.v < -0.25) setP(1)
    else if (d.v > 0.25) setP(0)
    else setP(cur => (d.p > 0.5 ? (cur < 0.8 ? 0 : 1) : (cur > 0.2 ? 1 : 0)))
  }
  const first = next[0]
  return (
    <>
      <div className={`fixed inset-0 z-[55] bg-black lg:hidden ${p > 0 ? '' : 'pointer-events-none'}`} aria-hidden
        style={{ opacity: p * 0.5, transition: dragging ? 'none' : 'opacity .32s ease' }} onClick={() => setP(0)} />
      <div ref={box} className="fixed inset-x-0 bottom-0 z-[56] mx-auto flex max-h-[70dvh] max-w-lg flex-col rounded-t-2xl border border-b-0 border-line bg-surface shadow-[0_-12px_30px_-12px_rgba(0,0,0,.6)] lg:hidden"
        style={{ transform: `translateY(${(1 - p) * travel}px)`, transition: dragging ? 'none' : 'transform .38s cubic-bezier(.32,.72,0,1)', paddingBottom: 'env(safe-area-inset-bottom, 0px)' }}
        role="region" aria-label={t('Als Nächstes')}>
        <button type="button" aria-expanded={p === 1} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
          onClick={e => { if (e.detail === 0) setP(v => (v > 0.5 ? 0 : 1)) /* Tastatur und Vorlesehilfe; Tippen läuft über die Zeiger */ }}
          className="flex shrink-0 touch-none select-none flex-col items-center gap-1.5 px-5 pt-2 text-left" style={{ height: PEEK }}>
          <span className="h-1 w-9 rounded-full bg-line" aria-hidden />
          <span className="flex w-full items-center gap-2 text-sm">
            <span className="shrink-0 text-[0.6875rem] uppercase tracking-wider text-faint">{t('Als Nächstes')}</span>
            {/* Zugezogen: der nächste Titel; offen steht er ohnehin in der Liste */}
            <span className="min-w-0 flex-1 truncate font-medium transition-opacity duration-200" style={{ opacity: 1 - p }}>
              {first ? (first.next_series ? `${t('Nächste Serie')}: ${first.series ?? first.book.title}` : nextLabel(first)) : loading ? '' : t('Nichts weiter auf der Liste.')}
            </span>
          </span>
        </button>
        <ul ref={list} className="min-h-0 flex-1 select-none overflow-y-auto overscroll-contain px-5 pb-3" style={{ opacity: Math.min(1, p * 1.6), transition: dragging ? 'none' : 'opacity .3s ease' }}>
          {next.map(x => <NextRow key={x.key} x={x} onPlay={() => { setP(0); onPlay() }} />)}
        </ul>
      </div>
    </>
  )
}

// ---------- Vollbild-Player ----------

export function FullPlayer({ onClose, onPopOut, leaving }: { onClose: () => void; onPopOut?: () => void; leaving?: boolean }) {
  const { state: st } = usePlayer()
  const [sheet, setSheet] = useState<SheetKey>(null)
  const [reading, setReading] = useState(false)
  const color = useCoverColor(st.cover)
  const { cur, i } = chapterOf(st)
  const queue = useNext(st.bookId)
  const next = queue.list.filter(x => x.book.id !== st.bookId)
  const open = (k: SheetKey) => setSheet(k)
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape' && !sheet) { if (reading) setReading(false); else onClose() } }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [sheet, onClose, reading])
  const dur = st.durationMs || 1
  const bookLeft = (st.durationMs - st.positionMs) / st.speed
  const undo = st.undo && st.undo.until > Date.now() ? st.undo : null
  const subtitle = [st.info?.series && st.info?.sequence ? `${st.info.series} ${st.info.sequence}` : st.title, st.info?.narrator ?? st.author].filter(Boolean).join(' · ')
  const icon = 'flex min-w-14 flex-col items-center gap-1 rounded-lg py-1.5 text-[0.6875rem] text-muted transition-[color,transform] duration-150 hover:text-text active:scale-90'
  return (
    <div className={`fixed inset-0 z-50 overflow-hidden bg-bg ${leaving ? 'anim-player-out' : 'anim-player'}`} role="dialog" aria-modal="true" aria-label={t('Player')}>
      <div className="pointer-events-none absolute inset-0" aria-hidden
        style={{ background: color ? `radial-gradient(120% 70% at 50% 15%, rgba(${color}, .7) 0, rgba(${color}, .25) 45%, var(--bg) 80%)` : undefined }} />
      <div className="relative mx-auto flex h-full max-w-6xl flex-col lg:flex-row lg:gap-10 lg:px-8"
        style={{ paddingTop: 'env(safe-area-inset-top, 0px)', paddingBottom: 'env(safe-area-inset-bottom, 0px)' }}>
        <div className="mx-auto flex min-h-0 w-full max-w-md flex-1 flex-col px-5 lg:px-0">
          <div className="flex h-14 shrink-0 items-center gap-2">
            <button type="button" onClick={onClose} aria-label={t('Player schliessen')} className="grid h-11 w-11 place-items-center rounded-full text-muted hover:text-text"><ChevronDown size={24} aria-hidden /></button>
            <p className="min-w-0 flex-1 truncate text-center text-xs text-muted">{st.info?.series ?? st.title}</p>
            <div className="flex w-24 justify-end"><SyncChip st={st} /></div>
          </div>
          <div className="flex min-h-0 flex-1 flex-col gap-4 pb-2">
            {/* Das Cover nimmt nur den Platz, der übrig bleibt: so passen alle Knöpfe auch auf kleine Bildschirme */}
            <div className="grid min-h-24 flex-1 place-items-center" style={{ containerType: 'size' }}>
              <button type="button" onClick={toggle} aria-label={st.playing ? t('Pause') : t('Abspielen')} style={{ width: 'min(100cqw, 100cqh)' }}>
                {/* Pausiert rückt das Cover leicht zurück */}
                <Cover src={st.cover} alt={st.title} className={`w-full rounded-2xl shadow-[0_24px_50px_-18px_rgba(0,0,0,.8)] transition-transform duration-500 ease-out ${st.playing ? 'scale-100' : 'scale-[.94]'}`} />
              </button>
            </div>
            <div className="flex items-end gap-3">
              <div className="min-w-0 flex-1">
                <h2 className="truncate font-[family-name:var(--font-display)] text-lg font-bold">{cur ? (cur.title || t('Kapitel {{n}}', { n: i + 1 })) : st.title}</h2>
                <p className="truncate text-sm text-muted">{subtitle}</p>
              </div>
              <button type="button" onClick={() => open('speed')} className={`shrink-0 ${pill(st.speed !== 1)}`}>{st.speed.toLocaleString(locale())}×</button>
            </div>
            {st.error && <p role="alert" className="text-sm text-bad">{st.error}</p>}
            {st.oldApp && <p className="text-xs text-warn">{t('Diese App-Version spielt nur, solange der Bildschirm an ist. Bitte die App aktualisieren.')}</p>}
            <div className="flex flex-col gap-2">
              <BookBar st={st} />
              <div className="flex justify-between text-xs tabular text-muted">
                <span>{t('Buch {{p}} % · noch {{v0}}', { p: Math.floor((st.positionMs / dur) * 100), v0: hoursLeft(bookLeft) })}</span>
                <span>{t('endet {{v0}}', { v0: endsAt(bookLeft) })}</span>
              </div>
              <Scrubber st={st} />
            </div>
            <div className="h-9">
              {undo && (
                <button type="button" onClick={undoJump} className="anim-rise mx-auto flex h-9 items-center gap-2 rounded-full bg-surface-2 px-4 text-sm">
                  <Undo2 size={15} aria-hidden />{t('Zurück zu {{v0}}', { v0: clock(undo.fromMs) })}
                </button>
              )}
            </div>
            <Controls st={st} />
            <div className="flex justify-between pt-1">
              <button type="button" className={icon} onClick={() => open('chapters')}><ListOrdered size={20} aria-hidden />{t('Kapitel')}</button>
              <button type="button" className={`${icon} ${st.sleep.mode !== 'off' ? 'text-accent' : ''}`} onClick={() => open('sleep')}><Moon size={20} aria-hidden /><span className="tabular">{sleepLabel(st)}</span></button>
              <button type="button" className={icon} onClick={() => open('bookmarks')}><Bookmark size={20} aria-hidden />{t('Merken')}</button>
              <button type="button" className={icon} onClick={() => open('history')}><History size={20} aria-hidden />{t('Verlauf')}</button>
              <button type="button" className={icon} onClick={() => open('more')}><Ellipsis size={20} aria-hidden />{t('Mehr')}</button>
            </div>
          </div>
          {/* Platz für die Lasche «Als Nächstes», die unten über dem Player liegt */}
          <div className="shrink-0 lg:hidden" style={{ height: PEEK }} aria-hidden />
        </div>
        {/* Breit: Kapitel und Als Nächstes rechts */}
        <aside className="hidden min-h-0 w-[26rem] shrink-0 flex-col gap-4 py-6 lg:flex">
          <SidePanel st={st} next={next} />
        </aside>
      </div>
      <QueueDrawer next={next} loading={queue.loading} onPlay={() => setSheet(null)} />
      {sheet === 'chapters' && <ChaptersSheet st={st} onClose={() => setSheet(null)} />}
      {sheet === 'speed' && <SpeedSheet st={st} onClose={() => setSheet(null)} />}
      {sheet === 'sleep' && <SleepSheet st={st} onClose={() => setSheet(null)} />}
      {sheet === 'bookmarks' && <BookmarksSheet st={st} onClose={() => setSheet(null)} />}
      {sheet === 'share' && <ShareSheet st={st} onClose={() => setSheet(null)} />}
      {sheet === 'settings' && <SettingsSheet onClose={() => setSheet(null)} />}
      {sheet === 'recommend' && <RecommendFromPlayer st={st} onClose={() => setSheet(null)} />}
      {sheet === 'history' && st.bookId && <SessionsSheet bookId={st.bookId} chapters={st.info?.chapters ?? []} onClose={() => setSheet(null)} />}
      {sheet === 'report' && st.bookId && <ReportSheet bookId={st.bookId} title={st.info?.title ?? st.title} positionMs={st.positionMs} onClose={() => setSheet(null)} />}
      {sheet === 'more' && <MoreSheet st={st} open={setSheet} onClose={() => setSheet(null)} onRead={() => setReading(true)} onPopOut={onPopOut} />}
      {reading && <ReadAlongView st={st} onClose={() => setReading(false)} />}
    </div>
  )
}

function SidePanel({ st, next }: { st: PlayerState; next: NextEntry[] }) {
  const [tab, setTab] = useState<'chapters' | 'bookmarks' | 'next'>('chapters')
  const { list, i } = chapterOf(st)
  const marks = st.info?.bookmarks ?? []
  const cur = useRef<HTMLLIElement>(null)
  useEffect(() => { if (tab === 'chapters') cur.current?.scrollIntoView({ block: 'center' }) }, [tab, i])
  const tabCls = (on: boolean) => `px-3 py-2 text-sm ${on ? 'text-text shadow-[inset_0_-2px_var(--accent)]' : 'text-muted hover:text-text'}`
  return (
    <div className="flex min-h-0 flex-1 flex-col rounded-2xl border border-line bg-surface/80 backdrop-blur">
      <div className="flex border-b border-line px-2" role="tablist">
        <button type="button" role="tab" aria-selected={tab === 'chapters'} className={tabCls(tab === 'chapters')} onClick={() => setTab('chapters')}>{t('Kapitel')}</button>
        <button type="button" role="tab" aria-selected={tab === 'bookmarks'} className={tabCls(tab === 'bookmarks')} onClick={() => setTab('bookmarks')}>{t('Lesezeichen')} {marks.length || ''}</button>
        <button type="button" role="tab" aria-selected={tab === 'next'} className={tabCls(tab === 'next')} onClick={() => setTab('next')}>{t('Als Nächstes')} {next.length || ''}</button>
      </div>
      <ul className="min-h-0 flex-1 overflow-y-auto p-2">
        {tab === 'chapters' && list.map((c, k) => (
          <li key={k} ref={k === i ? cur : undefined}>
            <button type="button" onClick={() => seek(c.start * 1000)} className={`flex min-h-9 w-full items-center gap-3 rounded-lg px-2 text-left text-sm hover:bg-surface-2 ${k === i ? 'font-semibold text-accent' : k < i ? 'text-faint' : ''}`}>
              <span className="min-w-0 flex-1 truncate">{c.title || t('Kapitel {{n}}', { n: k + 1 })}</span>
              <span className="tabular text-xs text-muted">{clock((c.end - c.start) * 1000)}</span>
            </button>
          </li>
        ))}
        {tab === 'bookmarks' && marks.map(m => (
          <li key={m.time}>
            <button type="button" onClick={() => seek(m.time * 1000)} className="flex min-h-9 w-full items-center gap-3 rounded-lg px-2 text-left text-sm hover:bg-surface-2">
              <span className="tabular w-16 text-xs text-warn">{clock(m.time * 1000)}</span><span className="min-w-0 flex-1 truncate">{m.title}</span>
            </button>
          </li>
        ))}
        {tab === 'next' && next.map(x => <NextRow key={x.key} x={x} />)}
      </ul>
      <p className="border-t border-line px-4 py-2 text-[0.6875rem] text-faint">
        <kbd>{t('Leertaste')}</kbd> {t('Play')} · <kbd>←</kbd><kbd>→</kbd> {t('Sprung')} · <kbd>B</kbd> {t('Lesezeichen')} · <kbd>[</kbd><kbd>]</kbd> {t('Tempo')}
      </p>
    </div>
  )
}

// ---------- Mini-Player ----------

export function MiniPlayer({ onOpen }: { onOpen: () => void }) {
  const { state: st } = usePlayer()
  if (!st.bookId) return null
  const { cur } = chapterOf(st)
  const pct = st.durationMs ? (st.positionMs / st.durationMs) * 100 : 0
  return (
    <div className="anim-rise relative z-30 shrink-0 border-t border-line bg-surface-2/95 backdrop-blur lg:fixed lg:bottom-4 lg:right-4 lg:w-96 lg:rounded-2xl lg:border lg:shadow-2xl">
      <div className="absolute inset-x-0 top-0 h-0.5 bg-line lg:hidden"><div className="h-full bg-accent" style={{ width: `${pct}%` }} /></div>
      <div className="flex items-center gap-3 px-3 py-2">
        <button type="button" onClick={onOpen} className="flex min-w-0 flex-1 items-center gap-3 text-left" aria-label={t('Player öffnen')}>
          <Cover src={st.cover} alt={st.title} className="w-10 shrink-0 rounded-md" />
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-medium">{st.title}</span>
            <span className="block truncate text-xs text-muted">{st.loading ? t('Lädt…') : cur?.title || st.author}</span>
          </span>
        </button>
        <button type="button" onClick={() => skip(-getSettings().skipBack)} aria-label={t('{{n}} Sekunden zurück', { n: getSettings().skipBack })} className="hidden h-10 w-10 place-items-center rounded-full text-muted hover:text-text sm:grid"><RotateCcw size={19} aria-hidden /></button>
        <button type="button" onClick={toggle} aria-label={st.playing ? t('Pause') : t('Abspielen')} className="grid h-11 w-11 place-items-center rounded-full bg-text text-bg transition-transform active:scale-90">
          {st.playing ? <Pause size={18} fill="currentColor" aria-hidden /> : <Play size={18} fill="currentColor" aria-hidden className="translate-x-px" />}
        </button>
      </div>
    </div>
  )
}

// ---------- Bewertung nach dem Buchende ----------

export function RatingPrompt() {
  const { state: st } = usePlayer()
  const ratings = useFeature('ratings')
  const a = st.ask[0]
  if (!a || !ratings) return null
  const q = a.rated ? a.voices?.[0] : undefined
  if (q) return (
    <div className="anim-fade fixed inset-0 z-[70] flex flex-col items-center overflow-y-auto bg-voice-bg p-6" role="dialog" aria-modal="true" aria-labelledby="voice-title">
      <div className="my-auto flex w-full justify-center"><VoiceAsk key={q.name} q={q} titleId="voice-title" onAnswer={r => answerVoice(a.bookId, q.name, r)} /></div>
    </div>
  )
  return (
    <div className="anim-fade fixed inset-0 z-[70] flex flex-col items-center justify-center gap-6 bg-bg/95 p-6 text-center backdrop-blur" role="dialog" aria-modal="true" aria-labelledby="rate-title">
      <Cover src={a.cover} alt={a.title} className="w-48 max-w-[60vw] rounded-2xl shadow-2xl" />
      <div>
        <p className="text-xs font-semibold uppercase tracking-wider text-accent">{t('Fertig gehört')}</p>
        <h2 id="rate-title" className="mt-1 font-[family-name:var(--font-display)] text-2xl font-bold">{a.title}</h2>
        <p className="mt-1 text-sm text-muted">{t('Wie hat dir das Buch gefallen?')}</p>
      </div>
      <div className="scale-125"><Stars value={null} onPick={n => answerRating(a.bookId, n)} label={t('Bewertung für {{v0}}', { v0: a.title })} /></div>
      <div className="flex gap-2">
        <button type="button" onClick={() => answerRating(a.bookId, undefined)} className="min-h-11 rounded-lg px-4 text-sm text-muted hover:text-text">{t('Später')}</button>
        <button type="button" onClick={() => answerRating(a.bookId, null)} className="min-h-11 rounded-lg px-4 text-sm text-muted hover:text-text">{t('Nicht bewerten')}</button>
      </div>
      <p className="max-w-xs text-xs text-faint">{t('Ohne Netz wird die Bewertung gespeichert und später übertragen.')}</p>
    </div>
  )
}

/** Stand mit Kapitel und Zeitpunkt: «Kap. 12 · 3:14:05 · heute 07:10». */
function standLine(ms: number, at: number, st: PlayerState) {
  const chapters = st.info?.chapters ?? []
  const i = chapters.findIndex(c => ms / 1000 >= c.start && ms / 1000 < c.end)
  const when = at > 0 ? new Date(at) : null
  const day = when && (when.toDateString() === new Date().toDateString() ? t('heute') : weekday(when))
  return [i >= 0 ? t('Kap. {{v0}}', { v0: i + 1 }) : null, clock(ms), when ? `${day} ${fmtTime(when)}` : null].filter(Boolean).join(' · ')
}

/** Offline auf diesem Handy und anderswo getrennt weitergehört: fragen, wo es weitergeht. */
export function ConflictPrompt() {
  const { state: st } = usePlayer()
  const c = st.conflict
  if (!c || c.bookId !== st.bookId) return null
  return (
    <div className="anim-fade fixed inset-0 z-[70] flex flex-col items-center justify-center gap-5 bg-bg/95 p-6 text-center backdrop-blur" role="dialog" aria-modal="true" aria-labelledby="conflict-title">
      {st.cover && <Cover src={st.cover} alt={st.title} className="w-36 max-w-[45vw] rounded-2xl shadow-2xl" />}
      <div>
        <h2 id="conflict-title" className="font-[family-name:var(--font-display)] text-xl font-bold">{t('Wo weiter?')}</h2>
        <p className="mt-1 max-w-sm text-sm text-muted">{t('Du hast «{{v0}}» auf diesem Handy offline und anderswo weitergehört.', { v0: st.title })}</p>
      </div>
      <div className="flex w-full max-w-sm flex-col gap-2">
        <button type="button" onClick={() => resolveConflict('local')} className="min-h-14 rounded-xl border border-line bg-surface px-4 py-2 text-left">
          <span className="block text-sm font-semibold">{t('Auf diesem Handy')}</span>
          <span className="tabular block text-xs text-muted">{standLine(c.localMs, c.localAt, st)}</span>
        </button>
        <button type="button" onClick={() => resolveConflict('server')} className="min-h-14 rounded-xl border border-line bg-surface px-4 py-2 text-left">
          <span className="block text-sm font-semibold">{t('Anderswo')}</span>
          <span className="tabular block text-xs text-muted">{standLine(c.serverMs, c.serverAt, st)}</span>
        </button>
      </div>
    </div>
  )
}

// ---------- Kleines Fenster (Document Picture-in-Picture, Chrome am Computer) ----------

interface PipApi { requestWindow(o: { width: number; height: number }): Promise<Window>; window: Window | null }
const pipApi = () => (window as unknown as { documentPictureInPicture?: PipApi }).documentPictureInPicture

export function usePopOut() {
  const [win, setWin] = useState<Window | null>(null)
  const supported = !!pipApi() && !window.ABWAndroid
  const open = async () => {
    const api = pipApi()
    if (!api) return
    const w = await api.requestWindow({ width: 340, height: 180 })
    document.querySelectorAll('style, link[rel="stylesheet"]').forEach(n => w.document.head.appendChild(n.cloneNode(true)))
    w.document.documentElement.dataset.theme = document.documentElement.dataset.theme ?? 'dark'
    w.document.body.className = 'bg-bg text-text'
    w.addEventListener('pagehide', () => setWin(null))
    setWin(w)
  }
  return { supported, open, win }
}
export function PopOutPlayer({ win }: { win: Window }) {
  const { state: st } = usePlayer()
  return createPortal(
    <div className="flex h-full flex-col justify-center gap-2 p-3">
      <div className="flex items-center gap-3">
        <Cover src={st.cover} alt={st.title} className="w-12 shrink-0 rounded-md" />
        <div className="min-w-0"><p className="truncate text-sm font-semibold">{chapterOf(st).cur?.title || st.title}</p><p className="truncate text-xs text-muted">{st.title}</p></div>
      </div>
      <Controls st={st} size="small" />
    </div>, win.document.body)
}

// ---------- Tastatur ----------

export function usePlayerKeys(active: boolean) {
  useEffect(() => {
    if (!active) return
    const key = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement
      if (e.ctrlKey || e.metaKey || e.altKey || el.closest('input, textarea, select, [contenteditable="true"]')) return
      const s = getSettings()
      if (e.key === ' ' && !el.closest('button, a')) { e.preventDefault(); toggle() }
      else if (e.key === 'ArrowLeft') skip(-s.skipBack)
      else if (e.key === 'ArrowRight') skip(s.skipForward)
      else if (e.key === 'b' || e.key === 'B') addBookmark(t('Lesezeichen')).catch(() => undefined)
      else if (e.key === '[') setSpeed(getState().speed - 0.05)
      else if (e.key === ']') setSpeed(getState().speed + 0.05)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [active])
}
