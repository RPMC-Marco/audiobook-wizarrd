import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Ban, ChevronDown, Download, Eye, EyeOff, RefreshCw, Search, X } from 'lucide-react'
import { api, fmtDate, fmtDateTime, langName, type Book } from './api'
import { ask, Button, ErrorBox, tell } from './ui'
import { locale, t } from './i18n'
import { fmtTime, weekday } from './dates'

interface Reason { points: number; text: string }
interface Result {
  source: string; seeders?: number | null; guid: string; title: string; indexer: string | null; size: number | null; age_days: number | null; grabs: number | null
  score: number; verdict: 'sicher' | 'möglich' | 'unsicher' | 'verworfen'; reasons: Reason[]; hidden_until?: string
}
interface BookInfo {
  id: number; title: string; author: string | null; narrator: string | null; sequence: string | null; series: string | null
  lang: string | null; release_date: string | null; runtime_min: number | null
}
interface Source { key: string; name: string; active: boolean }
interface Paused { indexer: string; until: string }
/** Start der Suche: Quellen in Reihenfolge und die zuletzt gespeicherten Treffer, noch ohne Abfrage */
interface Plan {
  book?: BookInfo; results: Result[]; errors: string[]; queries: string[]; can_start: boolean; searched_at: string | null; cached: boolean; listed: boolean
  sources: Source[]; blocked?: string | null; paused?: Paused[]; stop_score: number
}
interface SourceReply { results: Result[]; errors: string[]; paused: Paused[]; skipped: boolean; searched_at: string; listed?: boolean }
type Phase = 'loading' | 'running' | 'stopped' | 'done'
type SrcState = 'wait' | 'active' | 'done' | 'error' | 'skipped' | 'unasked'
type Row = Result & { old?: boolean }

const VERDICT = {
  sicher: t('Sicherer Treffer'),
  möglich: t('Möglicher Treffer'),
  unsicher: t('Unsicher'),
  verworfen: t('Verworfen'),
}
const RANK = { sicher: 0, möglich: 1, unsicher: 2, verworfen: 3 }
const byRank = (a: Result, b: Result) => RANK[a.verdict] - RANK[b.verdict] || b.score - a.score
/** Farbe nach Punktzahl: grün ab 70, gelb ab 40, darunter gedämpft */
const tone = (score: number) => score >= 70 ? 'var(--ok)' : score >= 40 ? 'var(--warn)' : 'var(--muted)'
/** Hält die Suche an: genug Punkte, nicht verworfen und nicht von dir ausgeblendet */
const isHit = (r: Result, stop: number) => r.score >= stop && r.verdict !== 'verworfen' && !r.hidden_until
const DAY = 86_400_000
// Kleinbuchstaben ohne Akzente und Satzzeichen, damit «Spider-Man» auch «spider man» findet
const fold = (tx: string) => tx.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^\p{L}\p{N}]+/gu, ' ').trim()
/** Hochgeladen vor dem Erscheinen des Buchs? Ein Tag Spielraum für Zeitzonen; ohne Datum nie. */
const tooOld = (r: Result, book: BookInfo | undefined, searchedAt: string) => {
  if (r.age_days == null || !book?.release_date) return false
  const uploaded = new Date(searchedAt).getTime() - r.age_days * DAY
  return uploaded < new Date(book.release_date).getTime() - DAY
}
const size = (b: number | null) => !b ? '–' : b > 1e9 ? t('{{v0}} GB', { v0: (b / 1e9).toLocaleString(locale(), { maximumFractionDigits: 1 }) }) : t('{{v0}} MB', { v0: Math.round(b / 1e6) })
const age = (d: number | null) => d == null ? '' : d < 1 ? t('heute') : d < 60 ? t('vor {{v0}} Tagen', { v0: d }) : d < 730 ? t('vor {{v0}} Monaten', { v0: Math.round(d / 30) }) : t('vor {{v0}} Jahren', { v0: Math.round(d / 365) })
const names = (xs: string[]) => xs.length < 2 ? xs.join('') : t('{{v0}} und {{v1}}', { v0: xs.slice(0, -1).join(', '), v1: xs[xs.length - 1] })

/** Zahl zählt weich zum Ziel hoch (ohne Bewegung bei «weniger Bewegung») */
function useCountUp(target: number) {
  const [value, setValue] = useState(0)
  const from = useRef(0)
  useEffect(() => {
    const a = from.current, d = target - a
    if (!d) return
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) { from.current = target; setValue(target); return }
    const start = performance.now()
    let raf = 0
    const step = (now: number) => {
      const p = Math.min(1, (now - start) / 700)
      const x = Math.round(a + d * (1 - Math.pow(1 - p, 3)))
      from.current = x; setValue(x)
      if (p < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [target])
  return value
}

/** Punkte-Ring des besten Treffers; die Marke zeigt die Schwelle, ab der die Suche anhält */
function Gauge({ score, stop, busy, size: px }: { score: number | null; stop: number; busy: boolean; size: number }) {
  const shown = useCountUp(score ?? 0)
  const C = 2 * Math.PI * 58
  return (
    <div className="relative shrink-0" style={{ width: px, height: px }}>
      <svg viewBox="0 0 140 140" width={px} height={px} aria-hidden>
        <circle cx="70" cy="70" r="58" fill="none" stroke="var(--surface-2)" strokeWidth="10" />
        <circle cx="70" cy="70" r="58" fill="none" stroke={score == null ? 'transparent' : tone(shown)} strokeWidth="10" strokeLinecap="round"
          strokeDasharray={`${(shown / 100) * C} ${C}`} transform="rotate(-90 70 70)" style={{ transition: 'stroke .4s' }} />
        <line x1="70" y1="3" x2="70" y2="21" stroke="var(--text)" strokeWidth="2.5" strokeLinecap="round" opacity="0.75" transform={`rotate(${stop * 3.6} 70 70)`} />
      </svg>
      {busy && (
        <svg viewBox="0 0 140 140" width={px} height={px} aria-hidden className="absolute inset-0 animate-spin [animation-duration:1.1s]">
          <circle cx="70" cy="70" r="67" fill="none" stroke="var(--search)" strokeWidth="3" strokeLinecap="round" strokeDasharray="70 351" />
        </svg>
      )}
      <div className="absolute inset-0 flex flex-col items-center justify-center" aria-label={score == null ? undefined : t('{{v0}} von 100 Punkten', { v0: score })}>
        <span className="tabular font-display font-bold leading-none" style={{ fontSize: px * 0.29, color: score == null ? 'var(--faint)' : tone(shown) }}>{score == null ? '–' : shown}</span>
        <span className="mt-1 text-[11px] text-muted">{score == null ? t('Punkte') : t('von 100')}</span>
      </div>
    </div>
  )
}

function Reasons({ reasons }: { reasons: Reason[] }) {
  return (
    <ul className="space-y-1 text-xs">
      {reasons.map((x, i) => (
        <li key={i} className="flex gap-2">
          <span className="tabular w-9 shrink-0 text-right font-semibold" style={{ color: x.points > 0 ? 'var(--ok)' : x.points < 0 ? 'var(--bad)' : 'var(--faint)' }}>
            {x.points > 0 ? t('+{{v0}}', { v0: x.points }) : x.points}
          </span>
          <span className="text-muted">{x.text}</span>
        </li>
      ))}
    </ul>
  )
}

function Meta({ r, srcName, busy }: { r: Row; srcName: string; busy?: boolean }) {
  return (
    <p className="flex flex-wrap gap-x-2.5 text-xs text-muted">
      <span className="font-semibold text-text">{srcName}</span>
      <span className="tabular">{size(r.size)}</span>
      {r.indexer && r.indexer !== srcName && <span>{r.indexer}</span>}
      {r.age_days != null && <span>{age(r.age_days)}</span>}
      {r.hidden_until && <span>{t('ausgeblendet bis')}{' '}{fmtDate(r.hidden_until)}</span>}
      {r.old && <span style={{ color: 'var(--warn)' }}>{busy ? t('gespeichert, wird aufgefrischt') : t('aus früherer Suche')}</span>}
    </p>
  )
}

function HitRow({ r, srcName, busy, canStart, onStart, onHide }: { r: Row; srcName: string; busy: boolean; canStart: boolean; onStart: () => void; onHide: () => void }) {
  const [open, setOpen] = useState(false)
  const c = tone(r.score)
  return (
    <li className={`anim-rise rounded-xl border border-line bg-surface ${r.old ? 'opacity-45' : 'search-new'} ${r.verdict === 'verworfen' || r.hidden_until ? 'opacity-70' : ''}`}>
      <div className="flex items-center gap-3 py-1.5 pl-2.5 pr-1.5">
        <span className="tabular inline-flex h-[26px] min-w-[38px] shrink-0 items-center justify-center rounded-full px-1.5 text-[13px] font-bold"
          style={{ background: `color-mix(in srgb, ${c} 16%, transparent)`, color: c }} aria-label={t('{{v0}} von 100 Punkten', { v0: r.score })}>{r.score}</span>
        <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="min-w-0 flex-1 py-1 text-left">
          <span className="line-clamp-2 break-words text-[13px] font-semibold leading-snug sm:line-clamp-1">{r.title}</span>
          <Meta r={r} srcName={srcName} busy={busy} />
        </button>
        <button type="button" onClick={onStart} disabled={!canStart} aria-label={t('«{{v0}}» herunterladen', { v0: r.title })}
          title={canStart ? (r.verdict === 'verworfen' ? t('Trotzdem herunterladen') : t('Herunterladen')) : t('Kein Download-Programm eingerichtet')}
          className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-line text-text hover:border-faint disabled:opacity-45">
          <Download size={17} aria-hidden />
        </button>
      </div>
      {open && (
        <div className="border-t border-line px-3 py-2">
          <p className="mb-1.5 text-xs font-semibold" style={{ color: c }}>{VERDICT[r.verdict]}</p>
          <Reasons reasons={r.reasons} />
          <button type="button" onClick={onHide} className="mt-1 inline-flex min-h-9 items-center gap-1 text-xs font-medium text-muted hover:text-text"
            title={r.hidden_until ? undefined : t('Einen Monat nicht mehr anzeigen. Die Automatik startet ihn in dieser Zeit nicht.')}>
            {r.hidden_until ? <><Eye size={14} aria-hidden />{t('Wieder einblenden')}</> : <><EyeOff size={14} aria-hidden />{t('1 Monat ausblenden')}</>}
          </button>
        </div>
      )}
    </li>
  )
}

/** Geführte Suche: fragt die Quellen einzeln in der eingestellten Reihenfolge und hält an, sobald eine einen Treffer ab
 *  der Schwelle bringt. «Weitersuchen» fragt die nächste Quelle. Gespeicherte Treffer stehen blass da, bis ihre Quelle frisch geantwortet hat. */
export function SearchDialog({ books, initial, onClose, onStarted, kind = 'audio' }: { books: Book[]; initial: number; onClose: () => void; onStarted: () => void; kind?: 'audio' | 'ebook' }) {
  const ebook = kind === 'ebook'
  const base = ebook ? 'ebook/' : ''
  const ref = useRef<HTMLDialogElement>(null)
  const run = useRef(0)  // jede neue Runde zählt hoch; Antworten älterer Runden fallen weg
  const [bookId, setBookIdRaw] = useState(initial)
  const [plan, setPlan] = useState<Plan | null>(null)
  const [fresh, setFresh] = useState<Record<string, Result[]>>({})
  const [states, setStates] = useState<Record<string, SrcState>>({})
  const [phase, setPhase] = useState<Phase>('loading')
  const [next, setNext] = useState(0)
  const [errors, setErrors] = useState<string[]>([])
  const [paused, setPaused] = useState<Paused[]>([])
  const [listed, setListed] = useState(false)
  const [searchedAt, setSearchedAt] = useState(() => new Date().toISOString())
  const [error, setError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [nonce, setNonce] = useState(0)
  const [text, setText] = useState('')
  const [hideOld, setHideOld] = useState(true)
  const [showHidden, setShowHidden] = useState(false)
  const [why, setWhy] = useState(false)
  const setBookId = (id: number) => { setNonce(0); setBookIdRaw(id) }
  const [away, setAway] = useState(false)  // ausgeblendet, solange ein Start läuft
  useEffect(() => { if (!away) ref.current?.showModal() }, [away])

  const mark = (key: string, s: SrcState) => setStates(m => ({ ...m, [key]: s }))
  // Quellen ab Position «from» nacheinander fragen, bis eine einen Treffer ab der Schwelle bringt (nicht bei der letzten)
  const ask_ = async (p: Plan, from: number, id: number, book: number) => {
    setPhase('running')
    for (let i = from; i < p.sources.length; i++) {
      const s = p.sources[i]
      if (!s.active) { mark(s.key, 'skipped'); continue }
      const last = !p.sources.slice(i + 1).some(x => x.active)
      mark(s.key, 'active')
      try {
        const r = await api<SourceReply>(`/books/${book}/${base}search/source/${encodeURIComponent(s.key)}?final=${last ? 1 : 0}`)
        if (run.current !== id) return
        setFresh(f => ({ ...f, [s.key]: r.results }))
        setSearchedAt(r.searched_at)
        if (r.errors.length) setErrors(e => [...e, ...r.errors])
        if (s.key === 'usenet') setPaused(r.paused)
        if (r.listed !== undefined) setListed(r.listed)
        mark(s.key, 'done')
        if (!last && r.results.some(x => isHit(x, p.stop_score))) { setNext(i + 1); setPhase('stopped'); return }
      } catch (e) {
        if (run.current !== id) return
        setErrors(er => [...er, `${s.name}: ${(e as Error).message}`])
        mark(s.key, 'error')
      }
    }
    setPhase('done')
  }
  useEffect(() => {
    const id = ++run.current
    setPlan(null); setFresh({}); setStates({}); setErrors([]); setPaused([]); setError(null); setActionError(null); setPhase('loading'); setWhy(false)
    api<Plan>(`/books/${bookId}/${base}search/plan`).then(p => {
      if (run.current !== id) return
      setPlan(p); setPaused(p.paused ?? []); setListed(p.listed)
      ask_(p, 0, id, bookId)
    }).catch(e => run.current === id && setError((e as Error).message))
    return () => { run.current++ }
  }, [bookId, nonce])  // eslint-disable-line react-hooks/exhaustive-deps
  const more = () => { if (plan) ask_(plan, next, run.current, bookId) }

  // Fenster sofort ausblenden, der Start läuft im Hintergrund weiter; ein Fehler kommt danach als Hinweis. Je nach Fehler
  // bietet der Hinweis einen zweiten Versuch an, bei schon verworfenen Treffern auch trotz der Prüfung (etwa wenn der
  // erste Download nur hängen blieb), oder eine frische Suche, wenn es den Treffer nicht mehr gibt oder sein Indexer
  // gesperrt ist (die neue Suche lässt ihn weg).
  const start = (r: Result, retry = false) => {
    const title = books.find(b => b.id === bookId)?.title ?? r.title
    setAway(true)
    api(`/books/${bookId}/${base}grab`, { method: 'POST', body: JSON.stringify({ ...r, retry }) })
      .then(() => { onStarted(); onClose() })
      .catch(async e => {
        const msg = t('«{{v0}}» liess sich nicht starten: {{v1}}', { v0: title, v1: (e as Error).message })
        const code = (e as { code?: string }).code
        const again = { rejected: t('Trotzdem nochmals versuchen'), retry: t('Nochmals versuchen'), gone: t('Neu suchen'), locked: t('Neu suchen') }[code ?? '']
        if (!again) await tell(msg)
        else if (await ask(msg, again)) {
          if (code !== 'gone' && code !== 'locked') { start(r, code === 'rejected'); return }
          setNonce(n => n + 1)
          setAway(false)
          return
        }
        onClose()
      })
  }
  // Ausblenden gilt einen Monat für diesen Band; die Liste ändert sich sofort, ohne neue Suche
  const toggleHide = async (r: Result) => {
    setActionError(null)
    try {
      const res = await api<{ until?: string }>(`/books/${bookId}/${r.hidden_until ? 'unhide' : 'hide'}`, { method: 'POST', body: JSON.stringify({ guid: r.guid }) })
      const flip = (xs: Result[]) => xs.map(x => x.guid === r.guid ? { ...x, hidden_until: res.until } : x)
      setFresh(f => Object.fromEntries(Object.entries(f).map(([k, xs]) => [k, flip(xs)])))
      setPlan(p => p && { ...p, results: flip(p.results) })
    } catch (e) { setActionError((e as Error).message) }
  }
  const dismiss = async () => {
    setActionError(null)
    try { await api(`/books/${bookId}/dismiss`, { method: 'POST' }); onStarted(); onClose() } catch (e) { setActionError((e as Error).message) }
  }

  const book = books.find(b => b.id === bookId)
  const info: BookInfo | undefined = plan?.book ?? (book && { id: book.id, title: book.title, author: book.author ?? null, narrator: book.narrator ?? null,
    sequence: book.sequence, series: null, lang: null, release_date: book.release_date ?? null, runtime_min: book.runtime_min ?? null })
  const stop = plan?.stop_score ?? 60
  const running = phase === 'loading' || phase === 'running'
  const srcName = (key: string) => plan?.sources.find(s => s.key === key)?.name ?? key
  // E-Books erscheinen oft vor dem Hörbuch: dort gilt der Datumsfilter nicht
  const dateFilter = !ebook
  const visible = (r: Result, at: string) => (showHidden || !r.hidden_until) && !(dateFilter && hideOld && tooOld(r, info, at))
  const freshAll = Object.values(fresh).flat().sort(byRank)
  const stored: Row[] = plan ? plan.results.filter(r => !(r.source in fresh)).map(r => ({ ...r, old: true })) : []
  const top = freshAll.find(r => !r.hidden_until && visible(r, searchedAt))
  const good = !!top && isHit(top, stop)
  const words = fold(text).split(' ').filter(Boolean)
  const matches = (r: Result) => !words.length || words.every(w => fold(r.title).includes(w))
  const rows: Row[] = [
    ...freshAll.filter(r => r !== top && visible(r, searchedAt) && matches(r)),
    ...stored.filter(r => visible(r, plan?.searched_at ?? searchedAt) && matches(r)),
  ]
  const all = [...freshAll, ...stored]
  const hiddenByMe = all.filter(r => r.hidden_until).length
  const old = dateFilter ? all.filter(r => tooOld(r, info, searchedAt)).length : 0
  const filtered = all.length - rows.length - (top ? 1 : 0)
  const curKey = plan?.sources.find(s => states[s.key] === 'active')?.key
  const cur = curKey ? srcName(curKey) : plan?.sources.find(s => s.active)?.name ?? ''
  const rest = plan ? plan.sources.slice(next).filter(s => s.active).map(s => s.name) : []
  const nextName = rest[0] ?? ''
  const nothing = phase === 'done' && all.length === 0
  const view = (plan?.sources ?? []).map((s, i) => {
    const st: SrcState = states[s.key] ?? (!s.active ? 'skipped' : running ? 'wait' : 'unasked')
    const hits = fresh[s.key] ?? []
    const best = hits.length ? Math.max(...hits.map(h => h.score)) : null
    const halt = st === 'done' && hits.some(h => isHit(h, stop))
    const first = i === plan!.sources.findIndex(x => x.active)
    const status = {
      wait: first ? t('zuerst') : t('wartet'), active: t('sucht …'), error: t('Fehler'), unasked: t('nicht gefragt'),
      skipped: ebook ? t('nicht eingerichtet') : t('nicht durchsucht'),
      done: halt ? t('{{v0}} Treffer · Halt', { v0: hits.length }) : t('{{v0}} Treffer', { v0: hits.length }),
    }[st]
    const title = st === 'skipped' && !ebook ? t('Für diesen Band nicht durchsucht (Quelle passt nicht zur Sprache oder ist aus)') : undefined
    const short = st === 'done' ? (halt ? t('Halt') : t('{{v0}} Treffer', { v0: hits.length })) : status
    return { ...s, st, best, halt, status, short, title }
  })

  let kicker: string, heroTitle: string, heroSub: string, kickerColor = 'var(--search)'
  if (!top) {
    kicker = error ? t('Fehler') : phase === 'loading' ? t('Startet') : running ? t('Sucht in {{v0}}', { v0: cur }) : t('Kein Treffer')
    kickerColor = running ? 'var(--search)' : 'var(--warn)'
    heroTitle = phase === 'loading' ? t('Fragt zuerst {{v0}}', { v0: cur || t('die erste Quelle') }) : running ? t('{{v0}} wird gefragt …', { v0: cur })
      : nothing ? t('Kein Treffer in den Quellen') : t('Kein Treffer passt zu den Filtern')
    heroSub = running ? t('Der beste Treffer erscheint hier, sobald er da ist.')
      : nothing ? t('Gesucht wurde nach: {{v0}}.', { v0: (plan?.queries ?? []).join(' · ') }) + (ebook ? '' : t(' Die Automatik versucht es später erneut, sobald sie eingeschaltet ist.'))
        : t('Gespeicherte und ausgeblendete Treffer stehen unten.')
  } else if (running) {
    kicker = good ? t('Guter Treffer, {{v0}} antwortet noch', { v0: cur }) : t('Bisher bester Treffer')
    kickerColor = good ? 'var(--ok)' : 'var(--warn)'
    heroTitle = top.title
    heroSub = good ? '' : t('Unter {{v0}} Punkten, darum sucht ABW weiter in {{v1}}.', { v0: stop, v1: cur })
  } else {
    kicker = good ? (phase === 'done' ? t('Bester Treffer aus allen Quellen') : t('Guter Treffer gefunden')) : t('Nichts ab {{v0}} Punkten', { v0: stop })
    kickerColor = good ? 'var(--ok)' : 'var(--warn)'
    heroTitle = top.title
    heroSub = good ? '' : t('Bester aus allen Quellen, aber unter der Schwelle.')
  }
  const showDismiss = !ebook && plan && (listed || all.some(r => r.verdict === 'unsicher'))
  if (away) return null

  return (
    <dialog ref={ref} onClose={onClose} onClick={e => e.target === ref.current && onClose()}
      className="anim-sheet mx-0 mb-0 mt-auto h-[94dvh] max-h-none w-full max-w-none rounded-t-2xl border border-line bg-bg p-0 text-text shadow-2xl backdrop:bg-black/70 sm:m-auto sm:h-[min(880px,92dvh)] sm:w-[min(960px,calc(100vw-24px))] sm:rounded-2xl">
      <div className="flex h-full flex-col">
        <div className="flex justify-center pt-2 sm:hidden" aria-hidden><span className="h-[5px] w-10 rounded-full bg-line" /></div>
        <header className="flex items-start gap-3 px-4 pb-3 pt-2 sm:border-b sm:border-line sm:p-4">
          <div className="min-w-0 flex-1">
            <h2 className="text-lg font-semibold">{ebook ? t('EPUB von Hand wählen') : t('Geführte Suche')}</h2>
            {info && (
              <p className="mt-0.5 line-clamp-2 text-xs text-muted sm:line-clamp-none">
                <span className="font-medium text-text">{info.title}</span>
                {info.author && <span>{' · '}{info.author}</span>}
                {info.series && <span>{' · '}{info.series}{info.sequence ? t(' · Band {{v0}}', { v0: info.sequence }) : ''}</span>}
                {info.narrator && <span>{' · '}{t('gelesen von')}{' '}{info.narrator}</span>}
                {info.lang && <span className="hidden sm:inline">{' · '}{langName(info.lang)}</span>}
                {info.release_date && <span className="hidden sm:inline">{' · '}{t('erschienen')}{' '}{fmtDate(info.release_date)}</span>}
              </p>
            )}
            {books.length > 1 && <>
              <label htmlFor="search-book" className="sr-only">{t('Band auswählen')}</label>
              <select id="search-book" value={bookId} onChange={e => setBookId(Number(e.target.value))}
                className="mt-2 h-10 w-full rounded-lg border border-line bg-surface px-3 text-sm">
                {books.map(b => <option key={b.id} value={b.id}>{b.sequence ? t('Band {{v0}}: ', { v0: b.sequence }) : ''}{b.title}</option>)}
              </select>
            </>}
          </div>
          <button type="button" onClick={() => setNonce(nonce + 1)} disabled={running} aria-label={t('Neu suchen')} title={t('Neu suchen')}
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-surface hover:text-text disabled:opacity-40"><RefreshCw size={17} aria-hidden /></button>
          <button type="button" onClick={onClose} aria-label={t('Suche schliessen')} className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-surface hover:text-text"><X size={18} aria-hidden /></button>
        </header>

        {/* Handy: Quellen als Balken nebeneinander */}
        <ol aria-label={t('Quellen in Suchreihenfolge')} className="grid gap-1.5 border-b border-line px-3 pb-3 sm:hidden" style={{ gridTemplateColumns: `repeat(${Math.max(1, view.filter(s => s.active).length)}, minmax(0, 1fr))` }}>
          {view.filter(s => s.active).map(s => (
            <li key={s.key} className="min-w-0" title={s.title}>
              <div className={`relative h-1.5 overflow-hidden rounded-full ${s.st === 'unasked' || s.st === 'skipped' ? 'border border-dashed border-line' : 'bg-surface-2'}`}>
                <div className="h-full rounded-full transition-all duration-500" style={{
                  width: s.st === 'done' || s.st === 'error' ? '100%' : s.st === 'active' ? '35%' : '0%',
                  background: s.st === 'error' ? 'var(--bad)' : s.halt ? 'var(--ok)' : s.st === 'active' ? 'color-mix(in srgb, var(--search) 45%, transparent)' : 'var(--faint)',
                }} />
                {s.st === 'active' && <span className="search-sweep absolute inset-y-0 left-0 w-2/5" style={{ background: 'linear-gradient(90deg, transparent, var(--search), transparent)' }} />}
              </div>
              <p className="mt-1.5 flex justify-between gap-1 text-xs font-semibold">
                <span className={`truncate ${s.st === 'done' || s.st === 'active' ? 'text-text' : 'text-muted'}`}>{s.name}</span>
                {s.best != null && <span className="tabular" style={{ color: tone(s.best) }}>{s.best}</span>}
              </p>
              <p className="truncate text-[11px] leading-tight" style={{ color: s.st === 'active' ? 'var(--search)' : s.halt ? 'var(--ok)' : s.st === 'error' ? 'var(--bad)' : 'var(--muted)' }}>{s.short}</p>
            </li>
          ))}
        </ol>

        <div className="grid min-h-0 flex-1 sm:grid-cols-[236px_minmax(0,1fr)]">
          {/* Desktop: Quellen als Zeitleiste */}
          <aside aria-label={t('Quellen in Suchreihenfolge')} className="hidden flex-col gap-3 border-r border-line p-4 sm:flex" style={{ background: 'color-mix(in srgb, var(--surface) 55%, var(--bg))' }}>
            <p className="mx-1.5 text-[11px] font-bold uppercase tracking-wider text-muted">{t('Quellen')}</p>
            <ol>
              {view.map((s, i) => (
                <li key={s.key} title={s.title} className={`relative flex gap-3 rounded-xl px-2 py-2.5 transition-colors duration-300 ${s.st === 'active' ? 'bg-surface-2' : ''}`}
                  style={s.halt ? { background: 'color-mix(in srgb, var(--ok) 8%, transparent)' } : undefined}>
                  {s.st === 'active' && <span className="pointer-events-none absolute inset-0 overflow-hidden rounded-xl"><span className="search-sweep absolute inset-y-0 left-0 w-1/3" style={{ background: 'linear-gradient(90deg, transparent, color-mix(in srgb, var(--search) 12%, transparent), transparent)' }} /></span>}
                  <div className="relative flex w-4 flex-col items-center pt-1">
                    <span className="relative h-3.5 w-3.5">
                      {s.st === 'active' && <span className="absolute inset-0 animate-ping rounded-full" style={{ background: 'var(--search)' }} />}
                      <span className={`absolute inset-0 rounded-full transition-colors duration-300 ${s.st === 'wait' ? 'border-2 border-line' : s.st === 'unasked' || s.st === 'skipped' ? 'border-2 border-dashed border-line' : ''}`}
                        style={{ background: s.st === 'active' ? 'var(--search)' : s.halt ? 'var(--ok)' : s.st === 'error' ? 'var(--bad)' : s.st === 'done' ? 'var(--faint)' : undefined }} />
                    </span>
                    {i < view.length - 1 && <span className="absolute -bottom-3.5 top-6 w-0.5 rounded-full" style={{ background: s.st === 'done' || s.st === 'error' ? 'var(--faint)' : 'var(--line)' }} />}
                  </div>
                  <div className="relative min-w-0 flex-1">
                    <p className="flex justify-between gap-2 text-sm font-semibold">
                      <span className={`truncate ${s.st === 'done' || s.st === 'active' ? 'text-text' : 'text-muted'}`}>{s.name}</span>
                      {s.best != null && <span className="tabular text-xs" style={{ color: tone(s.best) }}>{s.best}</span>}
                    </p>
                    <p className="text-xs" style={{ color: s.st === 'active' ? 'var(--search)' : s.halt ? 'var(--ok)' : s.st === 'error' ? 'var(--bad)' : 'var(--muted)', fontWeight: s.halt ? 600 : undefined }}>{s.status}</p>
                  </div>
                </li>
              ))}
            </ol>
            <div className="mt-auto rounded-xl border border-line bg-bg p-3">
              <p className="text-[13px] font-semibold">{t('Halt ab {{v0}} Punkten', { v0: stop })}</p>
              <p className="mt-1 text-xs leading-relaxed text-muted">{t('Bringt eine Quelle einen Treffer ab {{v0}} Punkten, hält die Suche an. Sonst fragt ABW die nächste. Ändern unter Einstellungen, Reihenfolge der Quellen.', { v0: stop })}</p>
            </div>
          </aside>

          <main className="min-h-0 overflow-y-auto px-3 pt-3 sm:px-[18px] sm:pt-[18px]">
            {error && <div className="mb-3"><ErrorBox message={error} /></div>}
            <section aria-live="polite" className={`rounded-2xl border border-line bg-surface p-3.5 transition-colors sm:p-5 ${!running && good ? 'search-glow' : ''}`}>
              <div className="flex items-center gap-3.5 sm:gap-5">
                <span className="sm:hidden"><Gauge score={top?.score ?? null} stop={stop} busy={running && !error} size={104} /></span>
                <span className="hidden sm:block"><Gauge score={top?.score ?? null} stop={stop} busy={running && !error} size={140} /></span>
                <div className="min-w-0 flex-1">
                  <p className="text-[11px] font-bold uppercase tracking-wider" style={{ color: kickerColor }}>{kicker}</p>
                  <p className="mt-1 line-clamp-3 break-words font-display text-base font-bold leading-snug sm:text-[19px]">{heroTitle}</p>
                  {top && <div className="mt-1.5 hidden sm:block"><Meta r={top} srcName={srcName(top.source)} /></div>}
                  {heroSub && <p className="mt-1.5 hidden text-[13px] text-muted sm:block">{heroSub}</p>}
                  {top && !running && (
                    <div className="anim-rise mt-3.5 hidden flex-wrap gap-2 sm:flex">
                      <Button variant={good ? 'primary' : 'ghost'} disabled={!plan?.can_start} onClick={() => start(top)} title={plan?.can_start ? undefined : t('Kein Download-Programm eingerichtet')}>
                        <Download size={15} aria-hidden />{top.verdict === 'verworfen' ? t('Trotzdem herunterladen') : t('Herunterladen')}
                      </Button>
                      <Button onClick={() => setWhy(!why)}><ChevronDown size={15} aria-hidden className={`transition-transform ${why ? 'rotate-180' : ''}`} />{t('Begründung')}</Button>
                    </div>
                  )}
                </div>
              </div>
              {top && <div className="mt-2.5 sm:hidden"><Meta r={top} srcName={srcName(top.source)} /></div>}
              {heroSub && <p className="mt-1.5 text-[13px] text-muted sm:hidden">{heroSub}</p>}
              {top && !running && <button type="button" onClick={() => setWhy(!why)} aria-expanded={why} className="mt-1 inline-flex min-h-9 items-center gap-1 text-xs font-medium text-muted hover:text-text sm:hidden">
                <ChevronDown size={14} aria-hidden className={`transition-transform ${why ? 'rotate-180' : ''}`} />{t('Begründung')}</button>}
              {top && why && (
                <div className="anim-rise mt-3 border-t border-line pt-3">
                  <p className="mb-1.5 text-xs font-semibold" style={{ color: tone(top.score) }}>{VERDICT[top.verdict]}</p>
                  <Reasons reasons={top.reasons} />
                  <button type="button" onClick={() => toggleHide(top)} className="mt-1 inline-flex min-h-9 items-center gap-1 text-xs font-medium text-muted hover:text-text">
                    <EyeOff size={14} aria-hidden />{t('1 Monat ausblenden')}
                  </button>
                </div>
              )}
            </section>

            {phase === 'stopped' && (
              <div className="anim-rise mt-2.5 hidden items-center gap-3 rounded-xl border border-dashed border-line py-2.5 pl-4 pr-3 sm:flex">
                <p className="flex-1 text-[13px] text-muted"><span className="font-semibold text-text">{t('Nicht das Richtige?')}</span>{' '}{t('{{v0}} noch nicht gefragt.', { v0: names(rest) })}</p>
                <Button onClick={more}>{t('In {{v0}} weitersuchen', { v0: nextName })}<ArrowRight size={15} aria-hidden /></Button>
              </div>
            )}

            <div className="mt-3 space-y-2 text-sm">
              {plan?.blocked && <p style={{ color: 'var(--warn)' }}>{t('Kein Download möglich:')}{' '}{plan.blocked}.</p>}
              {ebook && all.length > 0 && !plan?.blocked && <p className="text-muted">{t('Deine Wahl gilt: liegt im Download genau ein gültiges EPUB, legt ABW es in den Buchordner, auch wenn Titel oder Bandnummer nicht sicher passen.')}</p>}
              {actionError && <ErrorBox plain message={actionError} />}
              {paused.length > 0 && <p style={{ color: 'var(--warn)' }}>{t('Nicht gefragt, weil Prowlarr sie wegen des API-Limits gesperrt hat:')}{' '}{paused.map(p => t('{{v0}} (bis {{v1}})', { v0: p.indexer, v1: `${weekday(p.until)} ${fmtTime(p.until)}` })).join(', ')}.{ebook ? '' : t(' Die Automatik sucht nach Ende der Sperre erneut.')}</p>}
              {errors.length > 0 && <p style={{ color: 'var(--warn)' }}>{t('Ein Teil der Suche ist fehlgeschlagen:')}{' '}{errors.join('; ')}</p>}
              {plan?.cached && stored.length > 0 && plan.searched_at && <p className="text-muted">{running ? t('Blass: gespeicherte Suche vom {{v0}}. Sie wird Quelle für Quelle ersetzt.', { v0: fmtDateTime(plan.searched_at) })
                : t('Blass: Treffer aus der Suche vom {{v0}}, deren Quelle diesmal nicht gefragt wurde.', { v0: fmtDateTime(plan.searched_at) })}</p>}
            </div>

            <div className="mb-2 mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
              <h3 className="font-display text-[15px] font-bold">{t('Weitere Treffer')}</h3>
              <span className="text-xs text-muted">{t('{{v0}} angezeigt', { v0: rows.length })}{filtered > 0 ? t(' ({{v0}} ausgeblendet)', { v0: filtered }) : ''}</span>
              {all.length > 1 && (
                <div className="flex w-full flex-wrap items-center gap-x-4 gap-y-1">
                  <label className="relative min-w-0 flex-1 basis-56">
                    <span className="sr-only">{t('Treffer filtern')}</span>
                    <Search size={14} aria-hidden className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-faint" />
                    <input type="search" value={text} onChange={e => setText(e.target.value)} placeholder={t('Treffer filtern, z. B. Sprecher oder Format')}
                      className="h-10 w-full rounded-lg border border-line bg-surface pl-8 pr-3 text-sm" />
                  </label>
                  {dateFilter && (
                    <label className="inline-flex min-h-10 items-center gap-2 text-sm text-muted" title={info?.release_date ? t('Erschienen {{v0}}. Treffer ohne Datum bleiben sichtbar.', { v0: fmtDate(info.release_date) }) : t('Erscheinungsdatum unbekannt, der Filter wirkt nicht')}>
                      <input type="checkbox" checked={hideOld} onChange={e => setHideOld(e.target.checked)} className="h-4 w-4 accent-[var(--accent)]" />
                      {t('Älter als das Buch ausblenden')}{old ? t(' ({{v0}})', { v0: old }) : ''}
                    </label>
                  )}
                  {(hiddenByMe > 0 || showHidden) && (
                    <label className="inline-flex min-h-10 items-center gap-2 text-sm text-muted">
                      <input type="checkbox" checked={showHidden} onChange={e => setShowHidden(e.target.checked)} className="h-4 w-4 accent-[var(--accent)]" />
                      {t('Ausgeblendete zeigen (')}{hiddenByMe})
                    </label>
                  )}
                </div>
              )}
            </div>
            <ul className="space-y-1.5 pb-4">
              {rows.map(r => <HitRow key={(r.old ? 'alt-' : '') + r.guid} r={r} srcName={srcName(r.source)} busy={running} canStart={!!plan?.can_start} onStart={() => start(r)} onHide={() => toggleHide(r)} />)}
              {rows.length === 0 && (
                <li className="rounded-xl border border-dashed border-line px-4 py-5 text-center text-[13px] text-muted">
                  {running ? t('Hier sammeln sich die übrigen Treffer, beste zuerst.') : t('Keine weiteren Treffer.')}
                </li>
              )}
            </ul>
            {showDismiss && !running && (
              <div className="mb-4 flex flex-wrap items-center justify-end gap-3 border-t border-line pt-3">
                <span className="text-xs text-muted">{all.some(r => r.verdict === 'unsicher') ? t('Unsichere Treffer bekommen 5 Punkte Abzug') : t('Nimmt den Band aus «Treffer wählen»')}{t('; er wird weiter gesucht.')}</span>
                <button type="button" onClick={dismiss} title={t('Die unsicheren Treffer gelten als abgelehnt und bekommen bei diesem Band 5 Punkte Abzug. ABW sucht den Band weiter und meldet sich erst bei einem neuen Treffer wieder.')}
                  className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-line px-3 text-sm font-semibold hover:border-faint">
                  <Ban size={14} aria-hidden />{t('Kein Treffer passt')}
                </button>
              </div>
            )}
          </main>
        </div>

        {/* Handy: Knöpfe unten am Daumen */}
        <footer className="border-t border-line px-3 pb-[max(1rem,env(safe-area-inset-bottom))] pt-2.5 sm:hidden" style={{ background: 'color-mix(in srgb, var(--surface) 55%, var(--bg))' }}>
          {running ? (
            <p className="flex min-h-12 items-center justify-center gap-2 text-[13px] text-muted">
              <RefreshCw size={14} aria-hidden className="animate-spin" style={{ color: 'var(--search)' }} />
              {t('Sucht in {{v0}} · hält an ab {{v1}} Punkten', { v0: cur, v1: stop })}
            </p>
          ) : (
            <div className="anim-rise flex gap-2">
              {top && (
                <button type="button" onClick={() => start(top)} disabled={!plan?.can_start}
                  className={`flex min-h-12 flex-[1.25] items-center justify-center gap-2 rounded-xl text-[14.5px] font-semibold disabled:opacity-45 ${good ? 'bg-accent-strong text-on-accent' : 'border border-line bg-surface'}`}>
                  <Download size={17} aria-hidden />{top.verdict === 'verworfen' ? t('Trotzdem laden') : t('Herunterladen')}
                </button>
              )}
              {phase === 'stopped' ? (
                <button type="button" onClick={more} className="flex min-h-12 flex-1 flex-col items-center justify-center rounded-xl border border-line bg-surface text-[13.5px] font-semibold leading-tight">
                  {t('Weitersuchen')}<span className="text-[11px] font-medium text-muted">{t('in {{v0}}', { v0: nextName })}</span>
                </button>
              ) : (
                <button type="button" onClick={() => setNonce(nonce + 1)} className="flex min-h-12 flex-1 items-center justify-center gap-1.5 rounded-xl border border-line bg-surface text-[13.5px] font-semibold">
                  <RefreshCw size={15} aria-hidden />{t('Neu suchen')}
                </button>
              )}
            </div>
          )}
        </footer>
      </div>
    </dialog>
  )
}
