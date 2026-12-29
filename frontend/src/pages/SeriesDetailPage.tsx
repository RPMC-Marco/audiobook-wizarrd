import { useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AlertTriangle, ArrowLeft, BookOpen, CalendarClock, CheckCircle2, ChevronRight, CircleHelp, Eye, EyeOff, Link2, Library, ListFilter, Loader2, Mic, Play, RefreshCw, Settings2, SkipForward, Unlink, WandSparkles, X } from 'lucide-react'
import { api, cached, fmtDate, langName, langWord, useData, type Book, type Candidate, type Edition, type Lang, type Series, type SeriesDetail } from '../api'
import { AuthorLink, Badge, Cover, ErrorBox, Page, Section, ask, roundBtn, rowBtn, shownFlags, tell } from '../ui'
import { SearchDialog } from '../SearchDialog'
import { RemoveSeries } from '../RemoveSeries'
import { VersionPanel } from '../Versions'
import { Switch } from '../Automation'
import { FollowButton } from '../Follow'
import { useAdmin, useFeature } from '../session'
import { ToReadButton, ToReadKeys } from '../ToRead'
import { pickLibrary } from '../Watch'
import { GoalButton } from '../Goals'
import { BookRow, SEARCHABLE } from '../BookRow'
import { shortTitles } from '../shortTitles'
import { t, uiLang, volWord } from '../i18n'
import { play, usePlayer } from '../player/store'
import { openPlayer } from '../player/host'
import { Sheet, useCoverColor } from '../player/ui'

function Candidates({ lang, items, sid, onChange }: { lang: Lang; items: Candidate[]; sid: number; onChange: () => void }) {
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const link = async (c: Candidate) => {
    setBusy(c.series_asin); setErr(null)
    try { await api(`/series/${sid}/link`, { method: 'POST', body: JSON.stringify({ lang, series_asin: c.series_asin, title: c.series_title }) }); onChange() }
    catch (e) { setErr(t('Die Verknüpfung hat nicht geklappt. {{v0}}', { v0: (e as Error).message })) } finally { setBusy(null) }
  }
  return (
    <Section title={t('Fassung auf {{v0}}', { v0: langWord(lang) })} hint={t('Noch nicht verknüpft')}>
      {items.length === 0 ? (
        <p className="rounded-xl border border-dashed border-line px-4 py-6 text-sm text-muted">
          {t('Bei Audible ist unter diesem Autor keine Serie auf {{v0}} gefunden worden. Der Autorenkatalog wird täglich neu geprüft.', { v0: langWord(lang) })}
        </p>
      ) : (
        <>
          <p className="mb-3 text-sm text-muted">{t('Übersetzte Serien heissen oft anders. Wähle die passende Serie desselben Autors, dann erscheint sie hier als zweite Sprache.')}</p>
          {err && <p role="alert" className="mb-3 text-sm" style={{ color: 'var(--bad)' }}>{err}</p>}
          <ul className="scroll-x flex gap-3 pb-2">
            {items.map(c => (
              <li key={c.series_asin} className="w-40 shrink-0 overflow-hidden rounded-xl border border-line bg-surface">
                <Cover src={c.cover_url} alt={c.series_title} />
                <div className="space-y-2 p-2.5">
                  <p className="line-clamp-2 min-h-10 text-sm font-semibold leading-snug">{c.series_title}</p>
                  <p className="text-xs text-muted">{c.book_count} {volWord(c.book_count)}</p>
                  {c.likely && <p className="text-xs font-semibold" style={{ color: 'var(--ok)' }} title={t('Die einzige Serie dieses Autors, die in beiden Sprachen noch keine zweite Fassung hat')}>{t('Passt wahrscheinlich')}</p>}
                  <button type="button" onClick={() => link(c)} disabled={busy !== null}
                    className="flex min-h-9 w-full items-center justify-center gap-1.5 rounded-lg border border-line text-xs font-semibold hover:border-accent hover:text-accent disabled:opacity-50">
                    <Link2 size={13} aria-hidden />{busy === c.series_asin ? t('Verknüpft…') : t('Verknüpfen')}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </Section>
  )
}

interface AutoItem { book_id: number; title: string; sequence: string | null; result: 'started' | 'unsure' | 'none' | 'skipped' | 'error'; text: string }
interface AutoState { running: boolean; total: number; done: number; items: AutoItem[] }

const AUTO_ICON = {
  started: { icon: CheckCircle2, color: 'var(--ok)' }, unsure: { icon: CircleHelp, color: 'var(--warn)' },
  none: { icon: X, color: 'var(--faint)' }, skipped: { icon: SkipForward, color: 'var(--faint)' }, error: { icon: AlertTriangle, color: 'var(--bad)' },
}

function AutoPanel({ state, onClose, onPick, canPick }: { state: AutoState; onClose: () => void; onPick: (id: number) => void; canPick: boolean }) {
  const started = state.items.filter(i => i.result === 'started').length
  return (
    <section className="mt-6 rounded-xl border border-line bg-surface p-4" aria-live="polite">
      <div className="flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-base font-semibold">
          {state.running && <Loader2 size={16} className="animate-spin" aria-hidden />}
          {state.running ? t('Automatische Suche läuft: {{v0}} von {{v1}} Bänden', { v0: state.done, v1: state.total || '…' }) : t('Automatische Suche beendet: {{v0}} von {{v1}} Bänden gestartet', { v0: started, v1: state.total })}
        </h2>
        <button type="button" onClick={onClose} aria-label={t('Ergebnis der automatischen Suche schliessen')} className="flex h-9 w-9 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-text"><X size={16} aria-hidden /></button>
      </div>
      {state.total > 0 && <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-surface-2"><div className="h-full rounded-full transition-[width] duration-500" style={{ width: `${(state.done / state.total) * 100}%`, background: 'var(--accent)' }} /></div>}
      <ul className="mt-3 space-y-1.5 text-sm">
        {state.items.map(i => {
          const Icon = AUTO_ICON[i.result].icon
          return (
            <li key={i.book_id} className="flex flex-wrap items-start gap-x-2 gap-y-1">
              <Icon size={15} aria-hidden className="mt-0.5 shrink-0" style={{ color: AUTO_ICON[i.result].color }} />
              <span className="font-medium">{i.sequence ? t('Band {{v0}}: ', { v0: i.sequence }) : ''}{i.title}</span>
              <span className="min-w-0 break-words text-muted">{i.text}</span>
              {canPick && i.result === 'unsure' && <button type="button" onClick={() => onPick(i.book_id)} className="text-accent underline-offset-4 hover:underline">{t('Treffer ansehen')}</button>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

interface LibChoice { lang: Lang; library: string | null; name: string | null; locked: boolean; multi: boolean; options: { id: string; name: string }[] }

/** Bibliothek je Sprachfassung; wählbar, solange noch kein Band im Bestand liegt und der Benutzer mehrere Bibliotheken sieht */
function SeriesLibrary({ sid, title }: { sid: number; title: string }) {
  const { data, reload } = useData<LibChoice[]>(`/series/${sid}/library`)
  const change = async (x: LibChoice) => {
    try {
      await pickLibrary({ lang: x.lang, series_id: sid, book_id: null, current: x.library, matched: [], options: x.options }, title, t('In welche Bibliothek soll «{{v0}}»?', { v0: title }))
      reload()
    } catch (e) { await tell((e as Error).message) }
  }
  return <>{(data ?? []).filter(x => x.multi).map(x => (
    <div key={x.lang}>
      <dt className="text-faint">{t('Bibliothek')}{data!.length > 1 ? ` · ${langName(x.lang)}` : ''}</dt>
      <dd className="font-semibold">
        {x.options.length
          ? <button type="button" onClick={() => change(x)} className="underline decoration-dotted underline-offset-4 hover:text-accent" title={t('Bibliothek ändern, solange noch kein Band geladen ist')}>{x.name ?? '?'}</button>
          : <span title={x.locked ? t('Bände liegen schon in dieser Bibliothek') : undefined}>{x.name ?? '?'}</span>}
      </dd>
    </div>
  ))}</>
}

const started = (b: Book) => !b.finished && (b.progress ?? 0) > 0.01
const playable = (b: Book) => b.state === 'owned' && !!b.abs_item_id

/** Wer die Fassung liest: ihr Name («Rufus Beck», «Full Cast»), sonst der Sprecher der meisten Bände. */
function readerOf(e: Edition): string | null {
  if (e.variant) return t(e.variant)
  const n = new Map<string, number>()
  const known = (e.books ?? []).filter(b => b.narrator)
  for (const b of known) { const who = b.narrator!.split(', ')[0]; n.set(who, (n.get(who) ?? 0) + 1) }
  const [name, count] = [...n].sort((a, b) => b[1] - a[1])[0] ?? [null, 0]
  return !name ? null : count * 2 > known.length ? name : t('Verschiedene Sprecher')
}

/** Zuerst gezeigte Fassung: die man gerade hört, sonst die in der Sprache der Oberfläche, sonst die mit den meisten Bänden. */
function firstEdition(eds: Edition[], book: number | null): Edition | undefined {
  return eds.find(e => book && e.books?.some(b => b.id === book))
    ?? eds.find(e => e.books?.some(started))
    ?? [...eds].sort((a, b) => Number(b.lang === uiLang() && b.owned > 0) - Number(a.lang === uiLang() && a.owned > 0) || Number(a.extra) - Number(b.extra) || b.owned - a.owned)[0]
}

const countOf = (e: Edition) => t('{{v0}} von {{v1}} Bänden', { v0: e.owned, v1: e.audible_asin ? e.total : '?' })
const segment = (on: boolean) => `min-h-10 shrink-0 whitespace-nowrap rounded-full px-3.5 text-sm font-semibold transition-colors ${on ? 'bg-surface-2 text-text shadow-[inset_0_0_0_1px_var(--line)]' : 'text-muted hover:text-text'}`
const Segments = ({ label, children }: { label: string; children: ReactNode }) => <div role="group" aria-label={label} className="flex w-max rounded-full bg-surface p-0.5">{children}</div>

/** Auswahl der Fassung. Zeigt nur so viel, wie die Serie hat: bis drei Fassungen alle nebeneinander, darüber zuerst die Sprache. */
function EditionPicker({ eds, cur, onPick, children }: { eds: Edition[]; cur: Edition; onPick: (e: Edition) => void; children?: ReactNode }) {
  const langs = [...new Set(eds.map(e => e.lang))].sort((a, b) => Number(b === uiLang()) - Number(a === uiLang()))
  const few = eds.length <= 3
  const shown = few ? eds : eds.filter(e => e.lang === cur.lang)
  const seg = !few && langs.length > 1 && (
    <Segments label={t('Sprache')}>{langs.map(l => <button key={l} type="button" aria-pressed={l === cur.lang} onClick={() => l !== cur.lang && onPick(eds.find(e => e.lang === l && e.owned > 0) ?? eds.find(e => e.lang === l)!)} className={segment(l === cur.lang)}>{langName(l)}</button>)}</Segments>
  )
  const two = shown.length === 2
  return (
    <section className="min-w-0 lg:sticky lg:top-20 lg:self-start">
      <div className="flex min-h-11 items-center justify-between gap-3">
        <h2 className="text-xl font-bold">{t('Gelesen von')}</h2>
        {langs.length === 2 && seg}
      </div>
      {langs.length > 2 && seg && <div className="scroll-x no-bar -mx-4 mt-1 px-4 sm:-mx-6 sm:px-6 lg:mx-0 lg:px-0">{seg}</div>}
      <div className={`mt-3 gap-2.5 ${shown.length > 3 ? 'scroll-x no-bar -mx-4 flex px-4 pb-1 sm:-mx-6 sm:px-6 lg:mx-0 lg:grid lg:grid-cols-3 lg:px-0' : two ? 'grid grid-cols-2' : 'grid grid-cols-3'}`}>
        {shown.map(e => (
          <button key={e.id} type="button" aria-pressed={e.id === cur.id} onClick={() => onPick(e)} title={e.name}
            className={`rounded-2xl text-left transition duration-200 ${shown.length > 3 ? 'w-28 shrink-0 lg:w-auto' : 'min-w-0'} ${two ? 'flex items-center gap-2.5 p-2.5' : 'p-2 pb-3'} ${
              e.id === cur.id ? 'bg-surface-2 shadow-[inset_0_0_0_2px_var(--accent)]' : 'bg-surface shadow-[inset_0_0_0_1px_var(--line)] hover:bg-surface-2'}`}>
            <Cover src={e.books?.find(b => b.cover)?.cover ?? null} alt="" className={`rounded-[10px] ${two ? 'w-14 shrink-0' : 'w-full'} ${e.monitored || e.owned ? '' : 'opacity-60'}`} />
            <span className={`block min-w-0 ${two ? '' : 'mt-2'}`}>
              <span className={`line-clamp-2 text-sm font-semibold leading-tight ${two ? '' : 'min-h-[2.2em]'}`}>{readerOf(e) ?? e.name}</span>
              {few && <span className="block truncate text-[0.8125rem] text-muted">{langName(e.lang)}</span>}
              <span className="tabular block truncate text-[0.8125rem] text-muted">{e.audible_asin && e.owned < e.total ? t('{{v0}} von {{v1}}', { v0: e.owned, v1: e.total }) : `${e.owned} ${volWord(e.owned)}`}</span>
            </span>
          </button>
        ))}
      </div>
      {children}
    </section>
  )
}

/** Drei Cover als Fächer, bei kürzeren Serien nur so viele, wie es gibt. */
function CoverFan({ books, fallback, name }: { books: Book[]; fallback: string | null; name: string }) {
  const covers = [...new Set(books.map(b => b.cover).filter((c): c is string => !!c))].slice(0, 3)
  const front = covers[0] ?? fallback
  const side = 'absolute inset-y-0 left-1/2 -ml-24 w-48 rounded-xl shadow-[var(--shadow)] lg:-ml-32 lg:w-64'
  return (
    <div className="relative h-48 w-full max-w-md lg:h-64" key={front}>
      {covers[1] && <div className={side}><Cover src={covers[1]} alt="" className="fan-left rounded-xl shadow-[var(--shadow)]" /></div>}
      {covers[2] && <div className={side}><Cover src={covers[2]} alt="" className="fan-right rounded-xl shadow-[var(--shadow)]" /></div>}
      <div className={side}><Cover src={front} alt={name} className="rounded-xl" /></div>
    </div>
  )
}

/** Alles, was man selten braucht: Suchen, Automatik, Überwachung, Lesungen und Zuordnung. */
function ManageSheet({ s, e, open, onClose, onAuto, onGuided, onVersions, onRemove, reload }: {
  s: SeriesDetail; e: Edition; open: Book[]; onClose: () => void; onAuto: () => void; onGuided: () => void; onVersions: () => void; onRemove: () => void; reload: () => void
}) {
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const run = async (key: string, call: () => Promise<unknown>) => {
    setBusy(key); setMsg(null)
    try { await call(); reload() } catch (x) { setMsg((x as Error).message) } finally { setBusy(null) }
  }
  const post = (path: string, body?: object) => api(path, { method: 'POST', body: body && JSON.stringify(body) })
  const ebooks = () => run('ebooks', async () => {
    const r = await api<{ total: number }>(`/series/${s.id}/ebooks`, { method: 'POST' })
    setMsg(r.total ? t('EPUB-Suche läuft im Hintergrund für {{v0}} {{v1}}. Sichere Treffer werden geladen, geprüft und in den Buchordner gelegt.', { v0: r.total, v1: volWord(r.total) }) : t('Alle vorhandenen Bände haben schon ein EPUB oder es lädt gerade.'))
  })
  const library = () => run('library', async () => {
    const state = async () => (await api<{ tasks: { key: string; running: boolean; queued: boolean; last: { status: string; message: string | null } | null }[] }>('/tasks')).tasks.find(x => x.key === 'abs')
    await post('/tasks/abs/run')
    for (let i = 0; i < 120; i++) {
      await new Promise(r => setTimeout(r, 1500))
      const st = await state()
      if (!st || st.running || st.queued) continue
      if (st.last?.status === 'error') throw new Error(st.last.message ?? t('Der Abgleich ist fehlgeschlagen'))
      setMsg(t('Mit Audiobookshelf abgeglichen.'))
      return
    }
    setMsg(t('Der Abgleich läuft noch im Hintergrund.'))
  })
  const unlink = async () => {
    const text = e.extra
      ? t('Die Fassung «{{v0}}» ist hier nicht richtig zugeordnet? Sie wird gelöst und nicht wieder automatisch zugeordnet. Bücher werden dabei nicht verändert.', { v0: t(e.variant ?? '') })
      : t('Die Fassung «{{v0}}» von dieser Serie trennen? Bücher werden dabei nicht verändert.', { v0: e.name })
    if (await ask(text, t('Trennen'))) { await run('unlink', () => post(`/series/${s.id}/unlink/${e.id}`)); onClose() }
  }
  const head = 'mt-6 font-[family-name:var(--font-sans)] text-sm font-semibold tracking-normal text-accent first:mt-0'
  const sub = 'block text-[0.8125rem] text-muted'
  const none = t('Kein fehlender Band in den überwachten Fassungen')
  const wait = (key: string, icon: ReactNode) => busy === key ? <Loader2 size={20} aria-hidden className="shrink-0 animate-spin" /> : icon
  return (
    <Sheet wide title={t('Serie verwalten')} onClose={onClose}>
      {msg && <p role="status" className="mb-4 rounded-xl bg-surface-2 p-3 text-sm">{msg}</p>}
      <h3 className={head}>{t('Suchen')}</h3>
      <button type="button" disabled={!open.length} onClick={() => { onClose(); onAuto() }} className={rowBtn}><WandSparkles size={20} aria-hidden className="shrink-0" /><span>{t('Automatische Suche')}<span className={sub}>{open.length ? t('Sucht alle fehlenden Bände und lädt sichere Treffer sofort') : none}</span></span></button>
      <button type="button" disabled={!open.length} onClick={() => { onClose(); onGuided() }} className={rowBtn}><ListFilter size={20} aria-hidden className="shrink-0" /><span>{t('Geführte Suche')}<span className={sub}>{t('Treffer aller Quellen ansehen und selbst auswählen')}</span></span></button>
      <button type="button" disabled={busy !== null} onClick={() => run('audible', async () => { await post(`/series/${s.id}/refresh`); setMsg(t('Bei Audible geprüft.')) })} className={rowBtn}>{wait('audible', <RefreshCw size={20} aria-hidden className="shrink-0" />)}{busy === 'audible' ? t('Prüft Audible…') : t('Bei Audible neu prüfen')}</button>
      <button type="button" disabled={busy !== null} onClick={library} className={rowBtn}>{wait('library', <Library size={20} aria-hidden className="shrink-0" />)}<span>{busy === 'library' ? t('Gleicht ab…') : t('Mit Audiobookshelf abgleichen')}<span className={sub}>{t('Übernimmt sofort, was du selbst in die Bibliothek gelegt hast')}</span></span></button>
      <button type="button" disabled={busy !== null} onClick={ebooks} className={rowBtn}>{wait('ebooks', <BookOpen size={20} aria-hidden className="shrink-0" />)}<span>{t('EPUBs suchen')}<span className={sub}>{t('Für alle vorhandenen Bände ohne E-Book')}</span></span></button>
      <h3 className={head}>{t('Verhalten')}</h3>
      <div className="mt-3 space-y-4">
        <Switch on={s.auto} label={t('Automatik für diese Serie')} hint={t('Fehlende Bände selbst suchen und laden, sobald die automatische Suche unter Verwaltung › Suchen & Laden eingeschaltet ist.')}
          onChange={v => run('auto', () => post(`/series/${s.id}/auto`, { auto: v }))} />
        <Switch on={!!s.ended} label={t('Serie ist vom Autor beendet')} hint={t('ABW prüft nur noch monatlich auf neue Bände. Kündigt Audible doch einen an, geht die Markierung von selbst weg.')}
          onChange={v => run('ended', () => post(`/series/${s.id}/ended`, { ended: v }))} />
      </div>
      <h3 className={head}>{t('Fassung: {{v0}}', { v0: [langName(e.lang), readerOf(e)].filter(Boolean).join(', ') })}</h3>
      <p className={sub}>{e.name}{e.link_source === 'auto-titel' ? ` · ${t('automatisch zugeordnet')}` : ''}</p>
      <button type="button" disabled={busy !== null} onClick={() => run('monitor', () => post(`/series/${s.id}/monitor`, { edition_id: e.id, monitored: !e.monitored }))} className={rowBtn}>
        {wait('monitor', e.monitored ? <EyeOff size={20} aria-hidden className="shrink-0" /> : <Eye size={20} aria-hidden className="shrink-0" />)}{e.monitored ? t('Überwachung beenden') : t('Überwachen')}
      </button>
      {e.audible_asin && !e.extra && !e.drama && <button type="button" onClick={() => { onClose(); onVersions() }} className={rowBtn}><Mic size={20} aria-hidden className="shrink-0" /><span>{t('Lesungen')}<span className={sub}>{t('Welche Lesung ABW je Band sucht, und welcher Sprecher bevorzugt wird')}</span></span></button>}
      {s.editions.length > 1 && (
        <button type="button" disabled={busy !== null} onClick={unlink} className={rowBtn} style={{ color: 'var(--bad)' }}><Unlink size={20} aria-hidden className="shrink-0" /><span>{t('Trennen')}
          <span className={sub}>{e.link_source === 'auto-titel' ? t('ABW hat diese Fassung trotz anderem Titel selbst zugeordnet: einzige offene Serie des Autors, erster Band ähnlich lang. Falsch? Dann «Trennen».') : e.extra ? t('Diese Fassung gehört nicht zu dieser Serie oder ist falsch aufgeteilt') : t('Diese Sprachfassung gehört nicht zu dieser Serie')}</span></span></button>
      )}
      <button type="button" onClick={() => { onClose(); onRemove() }} className={rowBtn} style={{ color: 'var(--bad)' }}><X size={20} aria-hidden className="shrink-0" />{t('Serie entfernen')}</button>
    </Sheet>
  )
}

export default function SeriesDetailPage() {
  const { id } = useParams()
  // Je Serie neu aufbauen, damit Fassung und Filter nicht von der vorigen stehen bleiben
  return <SeriesDetailView key={id} id={id!} />
}

/** Bis die Bände da sind: Kopf der Seite aus der gespeicherten Serienliste, an derselben Stelle wie später. */
function Preview({ id }: { id: number }) {
  const [s] = useState(() => cached<Series[]>('/series')?.find(x => x.id === id))
  if (!s) return <Page title={t('Serie wird geladen')}><div className="skeleton mx-auto h-56 max-w-md rounded-2xl" /></Page>
  return (
    <main aria-busy className="relative isolate mx-auto w-full max-w-[1600px] px-4 pb-16 pt-3 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-6xl">
        <Link to="/" aria-label={t('Alle Serien')} title={t('Alle Serien')} className={roundBtn}><ArrowLeft size={20} aria-hidden /></Link>
        <header className="flex flex-col items-center gap-5 pt-2 text-center lg:flex-row lg:gap-10 lg:pt-6 lg:text-left">
          <CoverFan books={[]} fallback={s.cover} name={s.name} />
          <div className="w-full min-w-0 max-w-xl">
            <h1 className="text-balance text-[2.25rem] font-bold leading-[1.08] lg:text-5xl">{s.name}</h1>
            <AuthorLink to={s.author_key} name={s.author} className="mt-1.5 inline-block underline-offset-4 hover:underline" />
            <div className="skeleton mx-auto mt-2 h-5 w-56 rounded lg:mx-0" />
            <div className="skeleton mt-4 h-13 rounded-full lg:max-w-72" />
          </div>
        </header>
        <div className="mt-8 space-y-3" aria-hidden>{[0, 1, 2, 3, 4].map(i => <div key={i} className="skeleton h-16 rounded-xl" />)}</div>
      </div>
    </main>
  )
}

function SeriesDetailView({ id }: { id: string }) {
  const { data: s, error, reload } = useData<SeriesDetail>(`/series/${id}`, 30000, true)
  const toread = useData<string[]>('/toread/keys')
  const [params, setParams] = useSearchParams()
  const [searchBook, setSearchBook] = useState<number | null>(() => Number(params.get('suche')) || null)
  const [asked] = useState(() => searchBook ?? (Number(params.get('buch')) || null))
  const [filter, setFilter] = useState<'all' | 'open'>('all')
  const [manage, setManage] = useState(false)
  const [removing, setRemoving] = useState(false)
  const navigate = useNavigate()
  const [versions, setVersions] = useState(false)
  const [autoOpen, setAutoOpen] = useState(false)
  const list = useRef<HTMLDivElement>(null)
  // Die zuerst gezeigte Fassung bleibt, auch wenn das Auffrischen etwas ändert
  const [start, setStart] = useState<number | null>(null)
  const auto = useData<AutoState>(autoOpen ? `/series/${id}/autosearch` : null, 2000)
  const admin = useAdmin()
  const listen = useFeature('listen')
  const { state: st } = usePlayer()
  const eds = s?.editions ?? []
  const picked = Number(params.get('fassung')) || null
  const first = start ?? firstEdition(eds, asked)?.id ?? null
  if (first !== start) setStart(first)
  const e = eds.find(x => x.id === picked) ?? eds.find(x => x.id === first) ?? eds[0]
  const color = useCoverColor(e?.books?.find(b => b.cover)?.cover ?? s?.cover ?? null, true)
  if (error && !s) return <Page title={t('Serie')}><ErrorBox message={error} onRetry={reload} /></Page>
  if (!s) return <Preview id={Number(id)} />

  const pick = (x: Edition) => {
    setFilter('all'); setVersions(false)
    setParams(p => { p.set('fassung', String(x.id)); return p }, { replace: true })
  }
  const books = e?.books ?? []
  const open = s.editions.filter(x => x.monitored).flatMap(x => x.books ?? []).filter(b => SEARCHABLE.includes(b.state))
  const here = e?.monitored ? books.filter(b => SEARCHABLE.includes(b.state)) : []
  const other = books.filter(b => b.state !== 'owned')
  const shown = filter === 'open' ? other : books
  const ignored = books.filter(b => b.state === 'ignored').length
  const titles = shortTitles(books, [s.name, e?.name ?? ''])
  const reader = e ? readerOf(e) : null
  // Auf die Liste für die ganze Fassung nur mit einzeln nummerierten Bänden; nur Sammelbände («1-3») bekommen je einen eigenen Knopf
  const numbered = books.some(b => b.sequence && !/[-–]/.test(b.sequence))
  const next = listen ? books.find(b => playable(b) && started(b)) ?? books.find(b => playable(b) && !b.finished) ?? books.find(playable) : undefined
  const nextRuns = !!next && st.bookId === next.id
  const nextText = !next ? '' : nextRuns ? t('Player öffnen')
    : next.sequence ? (next.finished ? t('Band {{v0}} nochmals hören', { v0: next.sequence }) : started(next) ? t('Band {{v0}} weiterhören', { v0: next.sequence }) : t('Band {{v0}} anhören', { v0: next.sequence }))
      : next.finished ? t('Nochmals hören') : started(next) ? t('Weiterhören') : t('Anhören')
  const hours = Math.round(books.reduce((n, b) => n + (b.state === 'owned' ? b.runtime_min ?? 0 : 0), 0) / 60)
  const heard = books.filter(b => b.state === 'owned' && b.finished).length
  const soon = s.editions.filter(x => x.next_release).sort((a, b) => a.next_release!.localeCompare(b.next_release!))[0]
  const flags = e ? shownFlags(e.flags).filter(f => f !== 'complete' && f !== 'upcoming') : []
  const startAuto = async () => {
    try { await api(`/series/${s.id}/autosearch`, { method: 'POST' }); setAutoOpen(true); auto.reload() } catch (x) { await tell((x as Error).message) }
  }
  const showVersions = () => { setVersions(true); setTimeout(() => list.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60) }
  const release = soon && (
    <button type="button" onClick={() => pick(soon)} className="mt-3 flex min-h-13 w-full items-center gap-3 rounded-2xl px-4 py-2.5 text-left text-sm"
      style={{ background: 'color-mix(in srgb, var(--info) 14%, transparent)', color: 'var(--info)' }}>
      <CalendarClock size={20} aria-hidden className="shrink-0" />
      <span className="flex-1">{t('Nächster Band: {{v0}}', { v0: fmtDate(soon.next_release!) })}{s.editions.length > 1 && <span className="block text-[0.8125rem]">{[langName(soon.lang), readerOf(soon)].filter(Boolean).join(', ')}</span>}</span>
      {soon.id !== e?.id && <ChevronRight size={18} aria-hidden />}
    </button>
  )
  const solo = s.editions.length < 2

  return (
    <ToReadKeys.Provider value={{ keys: new Set(toread.data ?? []), reload: toread.reload }}>
      <main className="relative isolate mx-auto w-full max-w-[1600px] px-4 pb-16 pt-3 sm:px-6 lg:px-8">
        <div aria-hidden className="series-glow absolute inset-x-0 top-0 -z-10 h-[420px]" style={{ backgroundColor: `color-mix(in oklab, ${color ? `rgb(${color})` : 'var(--surface-2)'} var(--mix), var(--bg))` }} />
        <div className="mx-auto max-w-6xl">
          <div className="flex items-center gap-2">
            <Link to="/" aria-label={t('Alle Serien')} title={t('Alle Serien')} className={roundBtn}><ArrowLeft size={20} aria-hidden /></Link>
            <span className="flex-1" />
            <FollowButton kind="series" id={s.id} look="icon" />
            {admin && e && <button type="button" onClick={() => setManage(true)} aria-label={t('Serie verwalten')} title={t('Serie verwalten')} className={roundBtn}><Settings2 size={20} aria-hidden /></button>}
          </div>

          <header className="flex flex-col items-center gap-5 pt-2 text-center lg:flex-row lg:gap-10 lg:pt-6 lg:text-left">
            <CoverFan books={books} fallback={s.cover} name={s.name} />
            <div className="w-full min-w-0 max-w-xl">
              <h1 className="text-balance text-[2.25rem] font-bold leading-[1.08] lg:text-5xl">{s.name}</h1>
              <AuthorLink to={s.author_key} name={s.author} className="mt-1.5 inline-block underline-offset-4 hover:underline" />
              {e && (
                <p className="tabular mt-2 flex flex-wrap justify-center gap-x-4 gap-y-0.5 text-[0.9375rem] text-muted lg:justify-start">
                  <span>{countOf(e)}{e.upcoming ? t(', {{v0}} angekündigt', { v0: e.upcoming }) : ''}{ignored ? t(', {{v0}} ignoriert', { v0: ignored }) : ''}</span>
                  {hours > 0 && <span>{hours} {hours === 1 ? t('Stunde') : t('Stunden')}</span>}
                  {e.owned > 0 && <span>{t('{{v0}} gehört', { v0: heard })}</span>}
                </p>
              )}
              {solo && e && <p className="mt-1 text-[0.9375rem]">{reader === t('Verschiedene Sprecher') ? reader : reader ? t('Gelesen von {{v0}}', { v0: reader }) : ''}{reader ? ' · ' : ''}{langName(e.lang)}</p>}
              {flags.length > 0 && <div className="mt-2.5 flex flex-wrap justify-center gap-1.5 lg:justify-start">{flags.map(f => <Badge key={f} status={f} />)}</div>}
              <div className="mt-4 flex items-center justify-center gap-2.5 lg:justify-start">
                {next && (
                  <button type="button" onClick={() => { if (!nextRuns) play(next.id); openPlayer() }}
                    className="flex h-13 min-w-0 flex-1 items-center justify-center gap-2.5 rounded-full bg-accent-strong px-5 font-semibold text-on-accent transition hover:brightness-110 active:scale-[.98] lg:max-w-72">
                    <Play size={18} fill="currentColor" aria-hidden className="shrink-0" /><span className="truncate">{nextText}</span>
                  </button>
                )}
                {e && numbered && <ToReadButton kind="edition" id={e.id} title={e.name} look="icon" />}
                <GoalButton kind="series" id={s.id} title={s.name} look="icon" />
              </div>
              {here.length > 0 && (
                <div className="mt-4 rounded-2xl p-4 text-left" style={{ background: 'color-mix(in srgb, var(--warn) 15%, var(--surface))' }}>
                  <p className="font-semibold">{here.length} {here.length === 1 ? t('Band fehlt') : t('Bände fehlen')}</p>
                  {open.length > here.length && <p className="text-[0.8125rem] text-muted">{t('Die automatische Suche nimmt auch die anderen Fassungen dazu.')}</p>}
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button type="button" onClick={startAuto} disabled={auto.data?.running} className="flex min-h-11 flex-1 items-center justify-center gap-2 whitespace-nowrap rounded-full bg-text px-4 text-sm font-semibold text-bg transition active:scale-[.98] disabled:opacity-50">
                      {auto.data?.running ? <Loader2 size={17} aria-hidden className="animate-spin" /> : <WandSparkles size={17} aria-hidden />}{t('Automatisch laden')}
                    </button>
                    {admin && <button type="button" onClick={() => setSearchBook(here[0].id)} className="min-h-11 flex-1 whitespace-nowrap rounded-full border border-line bg-surface px-4 text-sm font-semibold transition active:scale-[.98]">{t('Selbst wählen')}</button>}
                  </div>
                </div>
              )}
              {solo && release}
            </div>
          </header>

          {autoOpen && auto.data && <AutoPanel state={auto.data} onClose={() => setAutoOpen(false)} onPick={setSearchBook} canPick={admin} />}

          {e && (
            <div className={`mt-8 grid gap-8 ${solo ? '' : 'lg:grid-cols-[340px_minmax(0,1fr)] lg:gap-10'}`}>
              {!solo && <EditionPicker eds={s.editions} cur={e} onPick={pick}>{release}</EditionPicker>}
              <section ref={list} className="min-w-0 scroll-mt-20">
                <div className="flex min-h-11 items-center justify-between gap-3">
                  <h2 className="text-xl font-bold">{t('Bände')}</h2>
                  {other.length > 0 && other.length < books.length && (
                    <Segments label={t('Filter')}>
                      <button type="button" aria-pressed={filter === 'all'} onClick={() => setFilter('all')} className={segment(filter === 'all')}>{t('Alle')}</button>
                      <button type="button" aria-pressed={filter === 'open'} onClick={() => setFilter('open')} className={segment(filter === 'open')}>{t('Offen')}</button>
                    </Segments>
                  )}
                </div>
                {e.sync_error && (
                  <p className="mt-3 rounded-xl bg-surface p-3 text-sm text-muted">
                    {e.flags.includes('single') || e.flags.includes('absent')
                      ? <>{e.sync_error}{t('. Es gibt darum keine fehlenden oder angekündigten Bände; ABW prüft das bei jedem Serienabgleich erneut.')}</>
                      : <>{t('Für diese Fassung liegt kein Audible-Abgleich vor, fehlende und angekündigte Bände sind darum unbekannt. Grund:')}{' '}{e.sync_error}</>}
                  </p>
                )}
                {versions && (
                  <div className="mt-3">
                    <button type="button" onClick={() => setVersions(false)} className="mb-2 inline-flex min-h-10 items-center gap-1.5 text-sm font-medium text-muted hover:text-text"><X size={15} aria-hidden />{t('Lesungen schliessen')}</button>
                    <VersionPanel seriesId={s.id} editionId={e.id} onChange={reload} />
                  </div>
                )}
                {shown.length === 0
                  ? <p className="mt-3 rounded-xl border border-dashed border-line px-4 py-8 text-center text-sm text-muted">{t('Zu dieser Fassung sind noch keine Bände bekannt.')}</p>
                  : <ul key={`${e.id}-${filter}`} className="mt-1">{shown.map((b, i) => (
                    <BookRow key={b.id} b={b} index={i} title={titles.get(b.id)} absUrl={s.abs_url} lang={e.lang} canMark={s.can_mark} onSearch={setSearchBook} onChange={reload} pickReading={!!e.audible_asin && !e.extra && !e.drama} ownToRead={!numbered}
                      showNarrator={!e.variant} quickIgnore />
                  ))}</ul>}
                {admin && (
                  <button type="button" onClick={() => setManage(true)} className="mt-5 flex min-h-14 w-full items-center gap-3.5 rounded-2xl bg-surface px-4 py-3 text-left hover:bg-surface-2">
                    <Settings2 size={20} aria-hidden className="shrink-0" />
                    <span className="min-w-0 flex-1"><span className="block font-semibold">{t('Serie verwalten')}</span><span className="block text-[0.8125rem] text-muted">{s.auto ? t('Automatik an') : t('Automatik aus')}, {e.monitored ? t('wird überwacht') : t('nicht überwacht')}</span></span>
                    <ChevronRight size={18} aria-hidden className="text-faint" />
                  </button>
                )}
                <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-2 text-sm"><SeriesLibrary sid={s.id} title={s.name} /></dl>
              </section>
            </div>
          )}
          {admin && (Object.entries(s.candidates) as [Lang, Candidate[]][]).map(([lang, items]) => <Candidates key={lang} lang={lang} items={items} sid={s.id} onChange={reload} />)}
        </div>
      </main>
      {manage && e && <ManageSheet s={s} e={e} open={open} onClose={() => setManage(false)} onAuto={startAuto} onGuided={() => setSearchBook((here[0] ?? open[0]).id)} onVersions={showVersions} onRemove={() => setRemoving(true)} reload={reload} />}
      {admin && removing && <RemoveSeries sid={s.id} name={s.name} onClose={() => setRemoving(false)} onDone={gone => { setRemoving(false); if (gone) navigate('/'); else reload() }} />}
      {admin && searchBook !== null && open.length > 0 && (
        <SearchDialog books={open} initial={open.some(b => b.id === searchBook) ? searchBook : open[0].id}
          onClose={() => setSearchBook(null)} onStarted={reload} />
      )}
    </ToReadKeys.Provider>
  )
}
