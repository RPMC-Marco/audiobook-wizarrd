import { Link } from 'react-router-dom'
import { ArrowDown, ArrowUp, ArrowUpToLine, ChevronRight, CircleMinus, GripVertical, Hourglass, LibraryBig, Pause, Play, Plus, Send, SlidersHorizontal, Sparkles, Star, Undo2, WifiOff, X, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { api, fmtDate, prefetch, useData } from '../api'
import { useFeature } from '../session'
import { Cover, ErrorBox } from '../ui'
import { t } from '../i18n'
import { cue, play, toggle, usePlayer } from '../player/store'
import { openPlayer } from '../player/host'
import { endsAt, hoursLeft, useCoverColor } from '../player/ui'
import { type Entry, type Overview } from './ToReadPage'
import { OfflineMark, PinButton, PinRow } from '../player/offline'
import { GoalsCard } from '../Goals'
import { listName, ListSettingsSheet, NewListSheet, useLists, type PlayList } from '../Lists'

const FIRST = 8  // so viele Serien stehen da, bevor «Alle zeigen» kommt
const hm = (min: number | null) => !min ? '' : min < 60 ? t('{{n}} min', { n: min }) : t('{{h}} h {{m}}', { h: Math.floor(min / 60), m: String(min % 60).padStart(2, '0') })
const nameOf = (x: Entry) => x.series ?? x.book.title
const leftOf = (x: Entry) => {
  const p = x.book.finished ? 0 : x.book.progress ?? 0, min = x.book.runtime_min
  return min && p > 0 ? t('noch {{v0}}', { v0: hm(Math.max(1, Math.round(min * (1 - p)))) }) : hm(min)
}
const volOf = (x: Entry) => x.series && x.book.sequence ? t('Band {{v0}} von {{v1}}', { v0: x.book.sequence, v1: x.stats.total }) : null
const contains = (x: Entry, bookId: number | null) => !!bookId && (x.book.id === bookId || !!x.vols?.some(v => v.id === bookId))

/** Startseite «Hören»: oben die Wiedergabelisten, darunter das aktuelle Buch der gewählten Liste und was danach kommt.
 *  Alles kommt zuerst aus dem Zwischenspeicher des Geräts und wird danach still aufgefrischt. */
export default function HoerenPage() {
  const { state: st } = usePlayer()
  const { state, error: listsError, lists, reload: reloadLists, put } = useLists()
  const [sel, setSel] = useState<number | null>(null)
  const [adding, setAdding] = useState(false)
  const [setting, setSetting] = useState(false)
  const [playedFrom, setPlayedFrom] = useState<number | null>(null)
  const cur = lists.find(x => x.id === sel) ?? lists.find(x => x.current) ?? null
  const { data, error, reload } = useData<Overview>(cur ? `/toread?list=${cur.id}` : null, 60000, true)
  // Die übrigen Listen im Hintergrund holen, damit der Wechsel sofort da ist
  const others = lists.filter(x => x.id !== cur?.id).map(x => x.id).join()
  const ready = !!data
  useEffect(() => {
    if (!ready || !others) return
    const id = setTimeout(async () => { for (const x of others.split(',')) await prefetch(`/toread?list=${x}`) }, 1200)
    return () => clearTimeout(id)
  }, [ready, others])
  // Von der Liste genommen: ein paar Sekunden lang rückgängig zu machen, mit der alten Reihenfolge
  const [gone, setGone] = useState<{ x: Entry; list: number; keys: string[] } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    if (!gone) return
    const id = setTimeout(() => setGone(null), 10000)
    return () => clearTimeout(id)
  }, [gone])
  const refresh = () => { reload(); reloadLists() }
  const remove = async (x: Entry) => {
    if (!cur) return
    setErr(null)
    try {
      await api(`/toread/${x.kind}/${x.key.slice(1)}?list=${cur.id}`, { method: 'DELETE' })
      setGone({ x, list: cur.id, keys: cur.keys }); refresh()
    } catch (e) { setErr((e as Error).message) }
  }
  const putBack = async () => {
    if (!gone) return
    const { x, list, keys } = gone
    setGone(null); setErr(null)
    try {
      await api('/toread', { method: 'POST', body: JSON.stringify({ kind: x.kind, id: Number(x.key.slice(1)), list }) })
      await api('/toread/order', { method: 'PUT', body: JSON.stringify({ keys, list_id: list }) })
    } catch (e) { setErr((e as Error).message) }
    refresh()
  }
  const online = useOnline()
  // Ein anderes Buch läuft oder das laufende ist fertig: Liste und Reihenfolge haben sich verschoben
  const book = useRef(st.bookId)
  useEffect(() => { if (book.current !== st.bookId) { book.current = st.bookId; reload(); reloadLists() } })
  const start = async (id: number) => {
    play(id); openPlayer()
    if (!cur) return
    setPlayedFrom(cur.id)
    try { put(await api(`/lists/${cur.id}/play`, { method: 'POST' })) } catch { /* ohne Netz: der Server merkt es am Hörstand */ }
  }
  const next = data?.next ?? []
  const running = next.find(x => contains(x, st.bookId))
  // Der Player zeigt sein Buch hier, wenn es auf dieser Liste steht oder es nur eine Liste gibt; sonst gilt die Liste
  const showPlayer = !!st.bookId && (!!running || lists.length < 2 || (st.playing && !!cur?.current))
  const head = showPlayer ? running ?? null : next[0] ?? (cur?.current !== false ? data?.resume ?? null : null)
  const rest = next.filter(x => x !== head)
  const removeHead = head && next.includes(head) ? () => void remove(head) : undefined
  const liveList = !st.playing ? null : playedFrom ?? lists.find(x => x.current)?.id ?? null
  return (
    <main className="anim-page mx-auto w-full max-w-6xl px-4 pb-16 pt-5 sm:px-6 lg:px-8">
      <h1 className="text-[2rem] font-bold leading-tight">{t('Hören')}</h1>
      <Tabs lists={lists} cur={cur} live={liveList} onPick={setSel} onNew={() => setAdding(true)} />
      {!online && (
        <p className="mt-3 flex items-center gap-2 rounded-2xl bg-surface px-4 py-3 text-sm text-muted">
          <WifiOff size={16} aria-hidden className="shrink-0" />{st.offline ? t('Kein Netz: Es spielen nur offline geladene Bücher. Gehörtes wird später übertragen.') : t('Kein Netz: Die Übersicht zeigt den letzten Stand.')}
        </p>
      )}
      {state?.changed_outside && <ChangedNote onSeen={put} />}
      {!data && (error || (!state && listsError)) && <div className="mt-3"><ErrorBox message={(error || listsError)!} onRetry={() => { reloadLists(); reload() }} /></div>}
      {err && <ErrorBox message={err} plain />}
      <div className="mt-3.5 lg:grid lg:grid-cols-[24rem_minmax(0,1fr)] lg:grid-rows-[auto_1fr] lg:gap-x-11">
        <div>
          {showPlayer ? <PlayerHero x={head} onRemove={removeHead} onSettings={cur ? () => setSetting(true) : undefined} />
            : head ? <ListHero x={head} onRemove={removeHead} onPlay={() => void start(head.book.id)} onSettings={cur ? () => setSetting(true) : undefined} />
            : !data && cur?.keys.length !== 0 ? !error && !listsError && <HeroSkeleton />
            : <EmptyList onSettings={cur ? () => setSetting(true) : undefined} />}
        </div>
        <div className="lg:col-start-2 lg:row-span-2 lg:row-start-1">
          {rest.length > 0 && data && <Queue key={data.list_id} items={rest} fixed={head && next.includes(head) ? head : null} listId={data.list_id} onPlay={id => void start(id)} onRemove={x => void remove(x)} onChange={refresh} />}
        </div>
        <More data={data} list={cur} />
      </div>
      {adding && <NewListSheet onClose={() => setAdding(false)} onCreated={setSel} />}
      {setting && cur && <ListSettingsSheet list={cur} onClose={() => { setSetting(false); reload() }} onDeleted={() => setSel(null)} />}
      {gone && (
        <div role="status" className="anim-rise sticky bottom-3 z-10 mx-auto mt-4 flex max-w-md items-center gap-2 rounded-2xl bg-text py-1.5 pl-4 pr-1.5 text-sm text-bg shadow-2xl">
          <span className="min-w-0 flex-1 truncate">{t('Entfernt: {{v0}}', { v0: nameOf(gone.x) })}</span>
          <button type="button" onClick={() => void putBack()} className="flex min-h-11 shrink-0 items-center gap-1.5 rounded-xl px-3 font-semibold"><Undo2 size={17} aria-hidden />{t('Rückgängig')}</button>
        </div>
      )}
    </main>
  )
}

function HeroSkeleton() {
  return <div className="rounded-3xl bg-surface p-4" aria-hidden><div className="flex items-center gap-4"><div className="skeleton h-[7.75rem] w-[7.75rem] rounded-2xl" /><div className="flex-1"><div className="skeleton h-6 rounded-lg" /><div className="skeleton mt-2.5 h-4 w-2/3 rounded-lg" /></div></div><div className="skeleton mt-4 h-13 rounded-full" /></div>
}

function useOnline() {
  const [online, setOnline] = useState(() => navigator.onLine)
  useEffect(() => {
    const on = () => setOnline(navigator.onLine)
    window.addEventListener('online', on)
    window.addEventListener('offline', on)
    return () => { window.removeEventListener('online', on); window.removeEventListener('offline', on) }
  }, [])
  return online
}

function Equalizer() {
  return <span className="eq flex h-3.5 shrink-0 items-end gap-0.5" aria-hidden>{[100, 65, 85].map((h, i) => <i key={i} className="w-[3px] rounded-sm bg-current" style={{ height: `${h}%`, animationDelay: `${i * -0.3}s` }} />)}</span>
}

function Tabs({ lists, cur, live, onPick, onNew }: { lists: PlayList[]; cur: PlayList | null; live: number | null; onPick: (id: number) => void; onNew: () => void }) {
  return (
    <div className="no-bar -mx-4 mt-3 flex gap-2 overflow-x-auto px-4 py-1 sm:mx-0 sm:px-0" role="group" aria-label={t('Wiedergabelisten')}>
      {lists.map(x => {
        const on = x.id === cur?.id
        return (
          <button key={x.id} type="button" aria-pressed={on} onClick={e => { e.currentTarget.scrollIntoView({ inline: 'center', block: 'nearest', behavior: 'smooth' }); onPick(x.id) }}
            className={`flex h-11 shrink-0 items-center gap-2 rounded-full px-3.5 text-sm font-semibold transition-colors ${on ? 'bg-text text-bg' : 'bg-surface-2 text-muted hover:text-text'}`}>
            {live === x.id && <><Equalizer /><span className="sr-only">{t('Läuft')}</span></>}{listName(x)}
          </button>
        )
      })}
      <button type="button" onClick={onNew} aria-label={t('Neue Liste anlegen')} title={t('Neue Liste anlegen')} className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-surface-2 text-muted hover:text-text"><Plus size={20} aria-hidden /></button>
    </div>
  )
}

/** In Audiobookshelf hat jemand eine Liste aus ABW geändert; ABW hat sie wieder angeglichen. */
function ChangedNote({ onSeen }: { onSeen: (s: never) => void }) {
  return (
    <div role="status" className="mt-3 flex items-start gap-2 rounded-2xl py-3 pl-4 pr-1.5 text-sm" style={{ background: 'color-mix(in srgb, var(--warn) 16%, var(--bg))' }}>
      <p className="min-w-0 flex-1 py-0.5"><b className="block font-semibold">{t('Änderungen in Audiobookshelf erkannt')}</b>
        {t('Sie gelten nicht für Listen aus ABW und wurden zurückgesetzt. Ändere die Liste hier oder lege in Audiobookshelf eine eigene Playlist an.')}</p>
      <button type="button" aria-label={t('Hinweis schliessen')} onClick={() => void api<never>('/lists/seen', { method: 'POST' }).then(onSeen, () => {})}
        className="grid h-11 w-11 shrink-0 place-items-center rounded-full"><X size={18} aria-hidden /></button>
    </div>
  )
}

const heroBtn = 'grid h-13 w-13 shrink-0 place-items-center rounded-full bg-text/12 transition active:scale-95 hover:bg-text/20'

function Hero({ cover, over, title, sub, foot, pct, onOpen, action, onSettings, children }: {
  cover: string | null; over: string | null; title: React.ReactNode; sub: string; foot?: string; pct: number; onOpen: () => void; action: React.ReactNode; onSettings?: () => void; children?: React.ReactNode
}) {
  const color = useCoverColor(cover, true)
  return (
    <section className="hero rounded-3xl p-4 transition-colors duration-500" style={{ backgroundColor: `color-mix(in oklab, ${color ? `rgb(${color})` : 'var(--surface-2)'} var(--mix), var(--surface))` }}>
      {/* Ein Tipp auf Cover und Titel öffnet den Player, ohne abzuspielen */}
      <button type="button" onClick={onOpen} className="flex w-full items-center gap-4 text-left" aria-label={t('Player öffnen')}>
        <Cover src={cover} alt="" className="w-[7.75rem] shrink-0 rounded-2xl shadow-lg shadow-black/40 lg:w-36" />
        <span className="min-w-0 flex-1">
          {over && <span className="block truncate text-sm">{over}</span>}
          <span className="line-clamp-3 font-[family-name:var(--font-display)] text-[1.4rem] font-bold leading-[1.15] tracking-tight">{title}</span>
          <span className="tabular mt-1 block text-sm">{sub}</span>
        </span>
      </button>
      {pct > 0 && <span className="mt-4 block h-[5px] overflow-hidden rounded-full bg-text/20"><span className="block h-full rounded-full bg-text" style={{ width: `${pct}%` }} /></span>}
      {foot && <p className="tabular mt-1.5 text-[0.8125rem]">{foot}</p>}
      <div className="mt-3.5 flex gap-2.5">
        {action}
        {onSettings && <button type="button" onClick={onSettings} aria-label={t('Diese Liste einstellen')} title={t('Diese Liste einstellen')} className={heroBtn}><SlidersHorizontal size={20} aria-hidden /></button>}
      </div>
      {children}
    </section>
  )
}

const bigBtn = 'flex h-13 min-w-0 flex-1 items-center justify-center gap-2.5 rounded-full bg-text px-5 font-semibold text-bg transition active:scale-[.97]'

function ListHero({ x, onPlay, onSettings, onRemove }: { x: Entry; onPlay: () => void; onSettings?: () => void; onRemove?: () => void }) {
  const b = x.book, pct = b.finished ? 0 : Math.round((b.progress ?? 0) * 100)
  return (
    <Hero cover={b.cover ?? x.cover} over={x.series} title={<>{b.title} <OfflineMark bookId={b.id} /></>} sub={[volOf(x) ?? x.author, leftOf(x)].filter(Boolean).join(', ')} pct={pct}
      onOpen={() => { cue(b.id); openPlayer() }} onSettings={onSettings}
      action=<button type="button" onClick={onPlay} className={bigBtn}><Play size={19} fill="currentColor" aria-hidden />{pct > 0 ? t('Weiterhören') : t('Anhören')}</button>>
      <Following x={x} after={b.id} />
      {onRemove && <RemoveRow onClick={onRemove} />}
    </Hero>
  )
}

function PlayerHero({ x, onSettings, onRemove }: { x: Entry | null; onSettings?: () => void; onRemove?: () => void }) {
  const { state: st } = usePlayer()
  const left = (st.durationMs - st.positionMs) / st.speed
  const vol = x?.vols?.find(v => v.id === st.bookId)
  const seq = vol?.sequence ?? st.info?.sequence
  return (
    <Hero cover={st.cover ?? x?.book.cover ?? null} over={x?.series ?? st.info?.series ?? null} title={st.title || x?.book.title}
      sub={[seq && x ? t('Band {{v0}} von {{v1}}', { v0: seq, v1: x.stats.total }) : seq ? t('Band {{v0}}', { v0: seq }) : st.author, st.durationMs ? t('noch {{v0}}', { v0: hoursLeft(left) }) : ''].filter(Boolean).join(', ')}
      foot={st.durationMs ? t('Buch endet {{v0}}', { v0: endsAt(left) }) : undefined} pct={st.durationMs ? (st.positionMs / st.durationMs) * 100 : 0} onOpen={openPlayer} onSettings={onSettings}
      action={<button type="button" onClick={toggle} className={bigBtn}>{st.playing ? <Pause size={19} fill="currentColor" aria-hidden /> : <Play size={19} fill="currentColor" aria-hidden />}{st.playing ? t('Pause') : t('Weiterhören')}</button>}>
      {x && <Following x={x} after={st.bookId} />}
      {onRemove && <RemoveRow onClick={onRemove} />}
    </Hero>
  )
}

function RemoveRow({ onClick }: { onClick: () => void }) {
  return <button type="button" onClick={onClick} className="flex min-h-11 w-full items-center gap-1.5 text-sm font-medium"><CircleMinus size={16} aria-hidden />{t('Von der Liste nehmen')}</button>
}

/** Die weiteren Bände der Serie, eingeklappt. */
function Following({ x, after }: { x: Entry; after: number | null }) {
  const [open, setOpen] = useState(false)
  const i = x.vols?.findIndex(v => v.id === after) ?? -1
  const vols = (x.vols ?? []).slice(i + 1), n = Math.max(0, (x.vols_n ?? 0) - i - 1)
  if (!vols.length) return null
  return (
    <div className="mt-2">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex min-h-11 w-full items-center gap-1 text-sm font-medium">
        <ChevronRight size={17} aria-hidden className={`transition-transform ${open ? 'rotate-90' : ''}`} />{n === 1 ? t('Noch 1 Band dieser Serie') : t('Noch {{n}} Bände dieser Serie', { n })}
      </button>
      {open && <Volumes vols={vols} more={n - vols.length} />}
    </div>
  )
}

function Volumes({ vols, more, pin }: { vols: NonNullable<Entry['vols']>; more: number; pin?: boolean }) {
  return (
    <ol className="anim-fade text-sm">
      {vols.map(v => (
        <li key={v.id} className={`flex gap-2.5 ${pin ? 'items-center' : 'items-baseline py-1.5'}`}>
          <b className="tabular min-w-6 font-semibold">{v.sequence}</b><span className="min-w-0 flex-1">{v.title}</span><span className="tabular shrink-0 text-[0.8125rem] opacity-80">{hm(v.runtime_min)}</span>
          {pin && <><OfflineMark bookId={v.id} /><PinButton bookId={v.id} title={v.title} /></>}
        </li>
      ))}
      {more > 0 && <li className="py-1.5 opacity-80">{t('und {{n}} weitere', { n: more })}</li>}
    </ol>
  )
}

function EmptyList({ onSettings }: { onSettings?: () => void }) {
  return (
    <section className="rounded-3xl bg-surface p-5">
      <h2 className="text-lg font-bold">{t('Noch nichts auf dieser Liste')}</h2>
      <p className="mt-1 text-muted">{t('Tippe bei einer Serie oder einem Buch auf «Auf die Liste», dann steht es hier zum Abspielen bereit.')}</p>
      <div className="mt-4 flex gap-2.5">
        <Link to="/" className="flex min-h-12 items-center rounded-full bg-accent-strong px-5 font-semibold text-on-accent">{t('Zur Bibliothek')}</Link>
        {onSettings && <button type="button" onClick={onSettings} aria-label={t('Diese Liste einstellen')} className="grid h-12 w-12 place-items-center rounded-full bg-surface-2"><SlidersHorizontal size={20} aria-hidden /></button>}
      </div>
    </section>
  )
}

interface Drag { from: number; to: number; h: number }
/** So weit weicht eine Zeile der gezogenen aus. */
const shiftOf = (d: Drag, i: number) => i > d.from && i <= d.to ? -d.h : i < d.from && i >= d.to ? d.h : 0

/** Zeilen einer Liste am Griff verschieben, mit Finger oder Maus. Die Zeilen bleiben bis zum Loslassen an ihrem Platz im
 *  Dokument und weichen nur sichtbar aus; am Rand des Bildschirms rollt die Seite mit. */
function useDragRows(onBegin: () => void, onDrop: (from: number, to: number) => void) {
  const ul = useRef<HTMLUListElement>(null)
  const [drag, setDrag] = useState<Drag | null>(null)
  const stop = useRef<(() => void) | null>(null)
  const drop = useRef(onDrop)
  useEffect(() => { drop.current = onDrop })
  useEffect(() => () => stop.current?.(), [])
  const begin = (e: React.PointerEvent, from: number) => {
    const box = ul.current
    if (!box || e.button !== 0 || stop.current) return
    const id = e.pointerId, row = box.children[from] as HTMLElement
    const grab = e.clientY - row.getBoundingClientRect().top
    let y = e.clientY, to = from, frame = 0
    flushSync(() => { onBegin(); setDrag({ from, to: from, h: row.offsetHeight }) })
    // offsetTop zählt Verschiebungen durch transform nicht mit
    const rows = [...box.children].map(li => ({ top: (li as HTMLElement).offsetTop - (box.children[0] as HTMLElement).offsetTop, h: (li as HTMLElement).offsetHeight }))
    const me = rows[from], end = rows[rows.length - 1].top + rows[rows.length - 1].h - me.h
    const off = Math.min(grab, me.h)
    const pane = document.getElementById('abw-scroll')
    const inner = !!pane && getComputedStyle(pane).overflowY !== 'visible'
    const place = () => {
      const top = Math.max(0, Math.min(end, y - box.getBoundingClientRect().top - off)), low = top + me.h
      row.style.transform = `translateY(${top - me.top}px)`
      let n = from
      while (n > 0 && top < rows[n - 1].top + rows[n - 1].h / 2) n--
      while (n < rows.length - 1 && low > rows[n + 1].top + rows[n + 1].h / 2) n++
      if (n !== to) { to = n; setDrag({ from, to, h: me.h }) }
    }
    const roll = () => {
      const r = inner ? pane.getBoundingClientRect() : { top: 60, bottom: window.innerHeight }
      const near = 72, up = r.top + near - y, down = y - (r.bottom - near)
      const by = up > 0 ? -Math.min(up, near) / 5 : down > 0 ? Math.min(down, near) / 5 : 0
      const b = box.getBoundingClientRect()
      // Nur so weit rollen, wie die Liste reicht
      if ((by < 0 && b.top < r.top + near) || (by > 0 && b.bottom > r.bottom - near)) { (inner ? pane : window).scrollBy(0, by); place() }
      frame = requestAnimationFrame(roll)
    }
    const move = (ev: PointerEvent) => { if (ev.pointerId === id) { y = ev.clientY; place() } }
    const finish = (keep: boolean) => {
      stop.current = null
      cancelAnimationFrame(frame)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', cancel)
      window.removeEventListener('keydown', esc)
      row.style.transform = ''
      setDrag(null)
      if (keep && to !== from) drop.current(from, to)
    }
    const up = (ev: PointerEvent) => { if (ev.pointerId === id) finish(true) }
    const cancel = (ev: PointerEvent) => { if (ev.pointerId === id) finish(false) }
    const esc = (ev: KeyboardEvent) => { if (ev.key === 'Escape') finish(false) }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', cancel)
    window.addEventListener('keydown', esc)
    stop.current = () => finish(false)
    frame = requestAnimationFrame(roll)
  }
  return { ul, drag, begin }
}

/** «Danach»: was auf der Liste noch folgt, eine Zeile je Serie. */
function Queue({ items, fixed, listId, onPlay, onRemove, onChange }: { items: Entry[]; fixed: Entry | null; listId: number; onPlay: (id: number) => void; onRemove: (x: Entry) => void; onChange: () => void }) {
  const [sort, setSort] = useState(false)
  const [all, setAll] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  const [order, setOrder] = useState<string[] | null>(null)  // Reihenfolge während und direkt nach dem Verschieben
  const [err, setErr] = useState<string | null>(null)
  const saves = useRef({ open: 0, last: Promise.resolve() })
  const now = items.map(x => x.key), nowKey = now.join()
  // Neuer Stand vom Server: Er gilt, sobald nichts mehr zu speichern ist
  useEffect(() => { if (!saves.current.open) setOrder(null) }, [nowKey])
  const keys = order && order.length === now.length && order.every(k => now.includes(k)) ? order : now
  const list = keys.map(k => items.find(x => x.key === k)!)
  // Schnell hintereinander verschoben: der Reihe nach speichern, damit die letzte Reihenfolge gewinnt
  const save = (k: string[]) => {
    const s = saves.current
    setOrder(k); setErr(null); s.open++
    s.last = s.last.then(async () => {
      try {
        await api('/toread/order', { method: 'PUT', body: JSON.stringify({ keys: [...(fixed ? [fixed.key] : []), ...k], list_id: listId }) })
        s.open--
        if (!s.open) onChange()
      } catch (e) { s.open--; setErr((e as Error).message); setOrder(null) }
    })
  }
  const move = (i: number, to: number) => { const k = [...keys]; const [x] = k.splice(i, 1); k.splice(to, 0, x); save(k) }
  // Beim Ziehen steht die ganze Liste da, sonst liesse sich nichts hinter die ersten Einträge schieben
  const { ul, drag, begin } = useDragRows(() => { setOpen(null); setAll(true) }, move)
  const shown = sort || all || list.length <= FIRST + 2 ? list : list.slice(0, FIRST)
  const icon = 'grid h-11 w-11 shrink-0 place-items-center rounded-full text-accent hover:bg-surface-2 disabled:opacity-30'
  return (
    <section className="mt-6 lg:mt-0" aria-labelledby="queue-h">
      <div className="mb-1 flex items-center justify-between">
        <h2 id="queue-h" className="text-xl font-bold">{t('Danach')}</h2>
        {<button type="button" onClick={() => { setSort(!sort); setOpen(null) }} className="min-h-11 px-1 text-sm font-semibold text-accent">{sort ? t('Fertig') : t('Bearbeiten')}</button>}
      </div>
      {err && <ErrorBox message={err} plain />}
      <ul ref={ul}>
        {shown.map((x, i) => (
          <li key={x.key} style={drag && i !== drag.from ? { transform: `translateY(${shiftOf(drag, i)}px)`, transition: 'transform .18s ease-out' } : undefined}
            className={`border-b border-line ${drag?.from === i ? 'relative z-10 rounded-xl bg-surface-2 shadow-2xl' : ''}`}>
            <div className="flex items-center">
              {list.length > 1 && (
                <button type="button" onPointerDown={e => begin(e, i)} onContextMenu={e => e.preventDefault()} aria-label={t('{{v0}} verschieben, Platz {{v1}} von {{v2}}', { v0: nameOf(x), v1: i + 1, v2: list.length })} title={t('Ziehen zum Verschieben')}
                  onKeyDown={e => {
                    const to = e.key === 'ArrowUp' ? i - 1 : e.key === 'ArrowDown' ? i + 1 : -1
                    if (e.key.startsWith('Arrow')) e.preventDefault()
                    if (to >= 0 && to < list.length) { setAll(true); move(i, to) }
                  }}
                  className="-ml-3 grid min-h-14 w-9 shrink-0 cursor-grab touch-none select-none place-items-center self-stretch text-faint hover:text-text active:cursor-grabbing"><GripVertical size={20} aria-hidden /></button>
              )}
              {sort && <button type="button" className={`${icon} -ml-1.5 mr-0.5`} style={{ color: 'var(--bad)' }} onClick={() => onRemove(x)} aria-label={t('{{v0}} von der Liste nehmen', { v0: nameOf(x) })} title={t('Von der Liste nehmen')}><CircleMinus size={21} aria-hidden /></button>}
              <button type="button" disabled={sort} aria-expanded={sort ? undefined : open === x.key} onClick={() => setOpen(open === x.key ? null : x.key)} className="flex min-w-0 flex-1 cursor-pointer items-center gap-3.5 py-2.5 text-left">
                <Cover src={x.book.cover ?? x.cover} alt="" className={`w-[3.625rem] shrink-0 rounded-xl ${sort ? 'max-sm:hidden' : ''}`} />
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-1.5 font-semibold leading-tight"><span className="truncate">{nameOf(x)}</span><OfflineMark bookId={x.book.id} /></span>
                  <span className="tabular mt-0.5 block truncate text-[0.8125rem] text-muted">{[volOf(x) ?? x.author, leftOf(x)].filter(Boolean).join(', ')}</span>
                </span>
              </button>
              {sort ? <>
                <button type="button" className={icon} disabled={i === 0} onClick={() => move(i, 0)} aria-label={t('{{v0}} zuoberst', { v0: nameOf(x) })}><ArrowUpToLine size={19} aria-hidden /></button>
                <button type="button" className={icon} disabled={i === 0} onClick={() => move(i, i - 1)} aria-label={t('{{v0}} nach oben', { v0: nameOf(x) })}><ArrowUp size={19} aria-hidden /></button>
                <button type="button" className={icon} disabled={i === list.length - 1} onClick={() => move(i, i + 1)} aria-label={t('{{v0}} nach unten', { v0: nameOf(x) })}><ArrowDown size={19} aria-hidden /></button>
              </> : <button type="button" className={icon} onClick={() => onPlay(x.book.id)} aria-label={t('{{v0}} abspielen', { v0: nameOf(x) })}><Play size={19} fill="currentColor" aria-hidden /></button>}
            </div>
            {open === x.key && !sort && (
              <div className="pb-3.5 pl-[4.5rem]">
                {!!x.vols?.length && <Volumes vols={x.vols} more={(x.vols_n ?? 0) - x.vols.length} pin />}
                {x.eta && <p className="py-1 text-[0.8125rem] text-muted" title={t('Geschätzt aus deinem Hörtempo der letzten 30 Tage, in der Reihenfolge der Liste')}>{t('Alles gehört etwa am {{v0}}', { v0: fmtDate(x.eta) })}</p>}
                <div className="mt-2 flex flex-wrap gap-2">
                  {!x.vols?.length && <PinRow bookId={x.book.id} className="flex min-h-11 items-center gap-2 rounded-full bg-surface-2 px-4 text-sm font-semibold hover:text-accent" />}
                  {x.series_id && <Link to={`/serie/${x.series_id}`} className="flex min-h-11 items-center rounded-full bg-surface-2 px-4 text-sm font-semibold hover:text-accent">{t('Serie öffnen')}</Link>}
                  <button type="button" onClick={() => { setOpen(null); onRemove(x) }} className="min-h-11 rounded-full bg-surface-2 px-4 text-sm font-semibold hover:text-accent">{t('Von der Liste nehmen')}</button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
      {shown.length < list.length && <button type="button" onClick={() => setAll(true)} className="mt-3.5 min-h-12 w-full rounded-full bg-surface-2 font-semibold hover:text-accent">{t('Alle {{n}} zeigen', { n: list.length })}</button>}
    </section>
  )
}

function MoreRow({ to, icon: Icon, label, hint }: { to: string; icon: LucideIcon; label: string; hint?: string }) {
  return (
    <Link to={to} className="flex min-h-14 items-center gap-3.5 border-b border-line py-2 last:border-b-0 hover:text-accent">
      <Icon size={21} aria-hidden className="shrink-0 text-accent" />
      <span className="min-w-0 flex-1"><span className="block font-medium">{label}</span>{hint && <span className="block text-[0.8125rem] text-muted">{hint}</span>}</span>
      <ChevronRight size={18} aria-hidden className="shrink-0 text-faint" />
    </Link>
  )
}

function More({ data, list }: { data: Overview | null; list: PlayList | null }) {
  const ratings = useFeature('ratings')
  const open = useData<{ open: number }>(ratings ? '/ratings/count' : null, 30000).data?.open ?? 0
  // Vorschläge für eine eigene Liste brauchen beim ersten Mal länger: schon einmal holen
  const own = list && !list.std ? list.id : null
  useEffect(() => {
    if (!own) return
    const id = setTimeout(() => void prefetch(`/lists/${own}/suggest`), 2500)
    return () => clearTimeout(id)
  }, [own])
  const q = list ? `?liste=${list.id}` : ''
  const wait = data?.waiting.length ?? 0, sug = (data?.recommended.length ?? 0) + (data?.suggested.length ?? 0)
  return (
    <section className="mt-7" aria-labelledby="more-h">
      <GoalsCard />
      <h2 id="more-h" className="mb-1 text-xl font-bold">{t('Ausserdem')}</h2>
      {wait > 0 && <MoreRow to={`/hoeren/wartet${q}`} icon={Hourglass} label={t('Wartet auf den nächsten Band')} hint={wait === 1 ? t('1 Eintrag') : t('{{n}} Einträge', { n: wait })} />}
      <MoreRow to={`/hoeren/vorschlaege${q}`} icon={Sparkles} label={t('Empfohlen und Vorschläge')} hint={list && !list.std ? t('Passend zu «{{v0}}»', { v0: listName(list) }) : data?.recommended.length ? t('{{n}} von anderen empfohlen', { n: data.recommended.length }) : sug ? sug === 1 ? t('1 Vorschlag') : t('{{n}} Vorschläge', { n: sug }) : undefined} />
      <MoreRow to="/hoeren/regale" icon={LibraryBig} label={t('Regale')} />
      {ratings && <MoreRow to="/bewertungen" icon={Star} label={t('Bewerten')} hint={open ? t('{{n}} Bücher warten auf deine Bewertung', { n: open }) : t('Alle gehörten Bücher sind bewertet')} />}
      <MoreRow to="/to-read/empfehlen" icon={Send} label={t('Weiterempfehlen')} hint={t('Gehörte Serien anderen empfehlen')} />
    </section>
  )
}
