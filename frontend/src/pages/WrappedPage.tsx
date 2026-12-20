import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ChevronLeft, ChevronRight, ImageDown, X } from 'lucide-react'
import { ALL_LANGS, langWord, useData } from '../api'
import { ErrorBox, Page } from '../ui'
import { Sheet } from '../player/ui'
import { drawCollage, shareOrSave } from '../collage'
import { useAdmin } from '../session'
import { locale, t } from '../i18n'
import { fmtHour, textDate } from '../dates'

interface Named { name: string; hours: number }
interface W {
  year: number; years: number[]; month: number; label: string; months_avail: string[]; complete: boolean; user: string | null; users: { abs_user_id: string; name: string }[]
  hours: number; prev_hours: number; days: number; sessions: number; books: number; finished: number; streak: number
  top_books: { item_id: string; title: string; author: string; hours: number }[]
  top_series: { name: string; author: string; hours: number; books: number; series: boolean; item_id: string }[]; top_authors: Named[]; top_narrators: Named[]
  best_month: Named | null; months: { key: string; label: string; hours: number }[]; weekday: string | null; hour: number | null
  longest: { title: string; hours: number; day: string } | null; best_day: { day: string; hours: number } | null
  fastest: { item_id: string; title: string; days: number; hours: number | null } | null; avg_days: number | null
  series_done: { series_id: number; name: string; books: number; item_id: string }[]; langs: Record<string, number>; authors_total: number
  covers: { item_id: string; finished: boolean; stars: number | null }[]
}

const n = (v: number) => v.toLocaleString(locale(), { maximumFractionDigits: 1 })
const day = (iso: string) => textDate(iso, { day: 'numeric', month: 'long' })
const HUES = ['#7c3aed', '#db2777', '#ea580c', '#0d9488', '#2563eb', '#65a30d', '#9333ea', '#0891b2', '#c2410c']

function Card({ i, kicker, children }: { i: number; kicker: string; children: React.ReactNode }) {
  const hue = HUES[i % HUES.length]
  return (
    <section className="relative flex h-full w-full shrink-0 snap-center flex-col justify-center overflow-hidden rounded-3xl p-7 text-white sm:p-10"
      style={{ background: `radial-gradient(120% 90% at 10% 0%, ${hue} 0%, #111827 75%)` }}>
      <p className="mb-4 text-sm font-semibold uppercase tracking-widest text-white/70">{kicker}</p>
      {children}
    </section>
  )
}

const Big = ({ children }: { children: React.ReactNode }) => <p className="font-[family-name:var(--font-display)] text-5xl font-extrabold leading-none sm:text-7xl">{children}</p>
const Line = ({ children }: { children: React.ReactNode }) => <p className="mt-4 text-lg text-white/85 sm:text-xl">{children}</p>

function Ranking({ items, cover }: { items: { title: string; sub?: string; hours: number; item_id?: string }[]; cover?: boolean }) {
  return (
    <ol className="mt-2 space-y-3">
      {items.map((x, k) => (
        <li key={k} className="flex items-center gap-3">
          <span className="w-6 text-right text-2xl font-extrabold text-white/60">{k + 1}</span>
          {cover && x.item_id && <img src={`/api/cover/${x.item_id}`} alt="" className="h-12 w-12 rounded-md object-cover" loading="lazy" />}
          <span className="min-w-0 flex-1"><span className="block truncate text-lg font-semibold">{x.title}</span>{x.sub && <span className="block truncate text-sm text-white/70">{x.sub}</span>}</span>
          <span className="tabular text-white/80">{t('{{v0}} h', { v0: n(x.hours) })}</span>
        </li>
      ))}
    </ol>
  )
}

/** Monatsname in der Sprache der Oberfläche («November 2026»). */
const monthLabel = (y: number, m: number) => textDate(`${y}-${String(m).padStart(2, '0')}-15`, { month: 'long', year: 'numeric' })

function cards(w: W): { kicker: string; body: React.ReactNode }[] {
  const out: { kicker: string; body: React.ReactNode }[] = []
  const monthly = w.month > 0
  const name = monthly ? monthLabel(w.year, w.month) : String(w.year)
  const max = Math.max(...w.months.map(m => m.hours), 1)
  const prevName = monthly ? t('im Vormonat') : String(w.year - 1)
  out.push({ kicker: monthly ? t('Dein Hörmonat {{v0}}', { v0: name }) : t('Dein Hörjahr {{v0}}', { v0: w.year }), body: <>
    <Big>{t('{{v0}} Stunden', { v0: n(w.hours) })}</Big>
    <Line>{t('an {{v0}} Tagen, in {{v1}} Sitzungen.', { v0: w.days, v1: n(w.sessions) })}{!w.complete && ` ${monthly ? t('Der Monat läuft noch.') : t('Das Jahr läuft noch.')}`}</Line>
    {w.prev_hours > 0 && <Line>{monthly
      ? (w.hours >= w.prev_hours ? t('Das sind {{v0}} Stunden mehr als im Vormonat.', { v0: n(w.hours - w.prev_hours) }) : t('Im Vormonat waren es {{v0}} Stunden.', { v0: n(w.prev_hours) }))
      : (w.hours >= w.prev_hours ? t('Das sind {{v0}} Stunden mehr als {{v1}}.', { v0: n(w.hours - w.prev_hours), v1: prevName }) : t('{{v0}} waren es {{v1}} Stunden.', { v0: prevName, v1: n(w.prev_hours) }))}</Line>}
  </> })
  if (w.top_books.length) out.push({ kicker: monthly ? t('Dein Buch des Monats') : t('Dein Buch des Jahres'), body: <>
    <div className="flex flex-col items-start gap-5 sm:flex-row sm:items-center">
      <img src={`/api/cover/${w.top_books[0].item_id}`} alt="" className="h-40 w-40 rounded-xl object-cover shadow-2xl sm:h-52 sm:w-52" />
      <div><p className="font-[family-name:var(--font-display)] text-3xl font-extrabold sm:text-4xl">{w.top_books[0].title}</p>
        <Line>{w.top_books[0].author} · {t('{{v0}} Stunden', { v0: n(w.top_books[0].hours) })}</Line></div>
    </div>
  </> })
  if ((w.top_series ?? []).length > 1) out.push({ kicker: t('Am meisten gehört'), body: <Ranking cover items={w.top_series.map(x => ({
    title: x.name, sub: x.series ? (x.books > 1 ? `${x.author} · ${t('{{n}} Bände', { n: x.books })}` : x.author) : `${x.author} · ${t('Einzelbuch')}`, hours: x.hours, item_id: x.item_id }))} /> })
  if (w.top_authors.length) out.push({ kicker: t('Deine Autoren'), body: <>
    <Big>{w.top_authors[0].name}</Big>
    <Line>{t('{{v0}} Stunden. Insgesamt hast du {{v1}} Autoren gehört.', { v0: n(w.top_authors[0].hours), v1: w.authors_total })}</Line>
    <Ranking items={w.top_authors.slice(1).map(a => ({ title: a.name, hours: a.hours }))} />
  </> })
  if (w.top_narrators.length) out.push({ kicker: monthly ? t('Die Stimme deines Monats') : t('Die Stimme deines Jahres'), body: <>
    <Big>{w.top_narrators[0].name}</Big>
    <Line>{t('hat dir {{v0}} Stunden vorgelesen.', { v0: n(w.top_narrators[0].hours) })}</Line>
    <Ranking items={w.top_narrators.slice(1).map(a => ({ title: a.name, hours: a.hours }))} />
  </> })
  out.push({ kicker: t('Fertig gehört'), body: <>
    <Big>{t('{{v0}} Bücher', { v0: w.finished })}</Big>
    {w.avg_days != null && <Line>{t('Im Schnitt {{v0}} Tage vom ersten Hören bis zum Ende.', { v0: w.avg_days })}</Line>}
    {w.fastest && <Line>{t('Am schnellsten: «{{v0}}» in {{v1}}.', { v0: w.fastest.title, v1: w.fastest.days === 1 ? t('einem Tag') : t('{{n}} Tagen', { n: w.fastest.days }) })}</Line>}
  </> })
  if (w.series_done.length) out.push({ kicker: t('Serien abgeschlossen'), body: <>
    <Big>{w.series_done.length === 1 ? w.series_done[0].name : t('{{v0}} Serien', { v0: w.series_done.length })}</Big>
    <ul className="mt-4 space-y-2 text-lg">{w.series_done.map(s => <li key={s.series_id}>{t('{{v0}}: alle {{v1}} Bände', { v0: s.name, v1: s.books })}</li>)}</ul>
  </> })
  if (w.best_month) out.push({ kicker: t('Dein Jahr in Monaten'), body: <>
    <p className="text-2xl font-bold">{t('Stärkster Monat: {{v0}} mit {{v1}} Stunden', { v0: w.best_month.name, v1: n(w.best_month.hours) })}</p>
    <div className="mt-6 flex h-44 items-end gap-1.5" aria-hidden>
      {w.months.map(m => <div key={m.key} className="flex flex-1 flex-col items-center gap-1">
        <div className="w-full rounded-t bg-white/85" style={{ height: `${Math.max(2, (m.hours / max) * 150)}px` }} />
        <span className="text-[0.625rem] text-white/70">{textDate(m.key + '-15', { month: 'short' }).replace('.', '')}</span></div>)}
    </div>
  </> })
  if (monthly && w.best_day) out.push({ kicker: t('Dein Monat in Tagen'), body: <>
    <p className="text-2xl font-bold">{t('Stärkster Tag: {{v0}} mit {{v1}} Stunden', { v0: day(w.best_day.day), v1: n(w.best_day.hours) })}</p>
    <div className="mt-6 flex h-44 items-end gap-[3px]" aria-hidden>
      {w.months.map(m => <div key={m.key} className="flex flex-1 flex-col items-center gap-1">
        <div className="w-full rounded-t bg-white/85" style={{ height: `${Math.max(2, (m.hours / max) * 150)}px` }} />
        {(Number(m.label) === 1 || Number(m.label) % 5 === 0) && <span className="text-[0.625rem] text-white/70">{m.label}</span>}</div>)}
    </div>
  </> })
  if (w.weekday) out.push({ kicker: t('Deine Hörgewohnheiten'), body: <>
    <Big>{w.weekday}</Big>
    <Line>{w.hour != null ? t('ist dein Hörtag, am liebsten um {{v0}}.', { v0: fmtHour(w.hour) }) : t('ist dein Hörtag.')}</Line>
    {w.streak > 1 && <Line>{t('Längste Serie: {{v0}} Tage am Stück.', { v0: w.streak })}</Line>}
    {w.best_day && <Line>{t('Rekordtag: {{v0}} mit {{v1}} Stunden.', { v0: day(w.best_day.day), v1: n(w.best_day.hours) })}</Line>}
  </> })
  // Stunden je Sprache, meistgehörte zuerst
  const byLang = ALL_LANGS.map(l => [l, w.langs[l] ?? 0] as const).filter(([, h]) => h > 0).sort((a, b) => b[1] - a[1])
  const langHours = byLang.reduce((a, [, h]) => a + h, 0)
  if (langHours > 0) out.push({ kicker: t('Sprachen'), body: <>
    <Big>{t('{{v0}} % {{v1}}', { v0: Math.round((byLang[0][1] / langHours) * 100), v1: langWord(byLang[0][0]) })}</Big>
    <Line>{byLang.map(([l, h]) => t('{{v0}} Stunden {{v1}}', { v0: n(h), v1: langWord(l) })).join(', ')}.</Line>
  </> })
  out.push({ kicker: t('Das war {{v0}}', { v0: name }), body: <>
    <Big>{t('Danke fürs Zuhören!')}</Big>
    <Line>{monthly ? t('{{v0}} Bücher, {{v1}} Stunden. Auf einen neuen Hörmonat.', { v0: w.books, v1: n(w.hours) }) : t('{{v0}} Bücher, {{v1}} Stunden. Auf ein neues Hörjahr.', { v0: w.books, v1: n(w.hours) })}</Line>
    <p className="mt-8"><Link to="/hoerverlauf" className="rounded-lg bg-white px-4 py-2.5 font-semibold text-gray-900">{t('Zum Hörverlauf')}</Link></p>
  </> })
  return out
}

/** Bild zum Teilen: Auswahl der Cover, Format, Vorschau, dann teilen oder speichern. */
function CollageSheet({ w, onClose }: { w: W; onClose: () => void }) {
  const [which, setWhich] = useState<'all' | 'finished' | 'stars'>('all')
  const [format, setFormat] = useState<'square' | 'story'>('square')
  const [drawn, setDrawn] = useState<{ key: string; blob: Blob; url: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const rated = w.covers.some(c => c.stars != null)
  const items = w.covers.filter(c => which === 'all' || (which === 'finished' ? c.finished : (c.stars ?? 0) >= 4))
  const name = w.month ? monthLabel(w.year, w.month) : String(w.year)
  const key = `${which}-${format}`
  const img = drawn?.key === key ? drawn : null
  useEffect(() => {
    let live = true
    if (!items.length) return
    const parts = [t('{{v0}} Stunden', { v0: n(w.hours) }), t('{{n}} Bücher', { n: items.length })]
    if (w.top_narrators[0]) parts.push(w.top_narrators[0].name)
    drawCollage({ title: w.month ? t('Mein Hörmonat {{v0}}', { v0: name }) : t('Mein Hörjahr {{v0}}', { v0: w.year }), stats: parts.join(' · '),
      items: items.map(c => `/api/cover/${c.item_id}`), format })
      .then(blob => { if (live) setDrawn({ key, blob, url: URL.createObjectURL(blob) }) })
      .catch(() => { if (live) setErr(t('Das Bild liess sich nicht erzeugen.')) })
    return () => { live = false }
  }, [which, format]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { if (drawn) URL.revokeObjectURL(drawn.url) }, [drawn])
  const out = async (share: boolean) => {
    if (!img) return
    setBusy(true)
    setErr('')
    try { await shareOrSave(img.blob, `abw-${w.year}${w.month ? '-' + String(w.month).padStart(2, '0') : ''}.png`, share) }
    catch (e) { setErr((e as Error).message) }
    finally { setBusy(false) }
  }
  const pick = 'min-h-9 rounded-lg border border-line bg-surface px-2 text-sm'
  return (
    <Sheet title={t('Als Bild teilen')} onClose={onClose}>
      <div className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <select className={pick} value={which} onChange={e => setWhich(e.target.value as typeof which)} aria-label={t('Welche Bücher')}>
            <option value="all">{t('Alle gehörten Bücher')}</option>
            <option value="finished">{t('Nur fertig gehörte')}</option>
            {rated && <option value="stars">{t('Nur mit 4 oder 5 Sternen')}</option>}
          </select>
          <select className={pick} value={format} onChange={e => setFormat(e.target.value as typeof format)} aria-label={t('Format')}>
            <option value="square">{t('Quadratisch')}</option>
            <option value="story">{t('Hochformat (Story)')}</option>
          </select>
        </div>
        {!items.length
          ? <p className="text-sm text-muted">{t('Für diese Auswahl gibt es keine Bücher.')}</p>
          : img ? <img src={img.url} alt={t('Vorschau der Collage')} className={`mx-auto rounded-xl border border-line ${format === 'story' ? 'max-h-[55vh]' : 'max-h-[45vh]'}`} />
            : <div className={`skeleton mx-auto rounded-xl ${format === 'story' ? 'aspect-[9/16] h-[55vh]' : 'aspect-square h-[45vh]'}`} />}
        {err && <p className="text-sm text-bad">{err}</p>}
        <div className="flex flex-wrap gap-2">
          {typeof navigator.canShare === 'function' && <button type="button" disabled={!img || busy} onClick={() => out(true)}
            className="inline-flex min-h-11 items-center rounded-lg bg-accent-strong px-4 text-sm font-semibold text-on-accent disabled:opacity-40">{t('Teilen')}</button>}
          <button type="button" disabled={!img || busy} onClick={() => out(false)}
            className="inline-flex min-h-11 items-center rounded-lg border border-line px-4 text-sm disabled:opacity-40">{t('Speichern')}</button>
        </div>
      </div>
    </Sheet>
  )
}

/** Jahres- oder Monatsrückblick als Kartenfolge: wischen, Pfeiltasten oder Knöpfe. */
export default function WrappedPage() {
  const admin = useAdmin()
  const [params, setParams] = useSearchParams()
  const year = Number(params.get('jahr')) || 0
  const month = Number(params.get('monat')) || 0
  const user = params.get('konto') ?? ''
  const { data, error, reload } = useData<W>(`/wrapped?year=${year}&month=${month}&user=${encodeURIComponent(user)}`)
  const strip = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState(0)
  const [collage, setCollage] = useState(false)
  const list = data ? cards(data) : []
  const go = (k: number) => { const el = strip.current; if (el) el.scrollTo({ left: Math.max(0, Math.min(list.length - 1, k)) * el.clientWidth, behavior: 'smooth' }) }
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === 'ArrowRight') go(pos + 1); if (e.key === 'ArrowLeft') go(pos - 1) }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })
  if (error && !data) return <Page title={t('Jahresrückblick')}><ErrorBox message={error} onRetry={reload} /></Page>
  if (!data) return <Page title={t('Jahresrückblick')}><div className="skeleton h-[70vh] rounded-3xl" /></Page>
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params)
    if (v) p.set(k, v); else p.delete(k)
    if (k === 'jahr') p.delete('monat')
    setParams(p); setPos(0); strip.current?.scrollTo({ left: 0 })
  }
  const monthsOfYear = (data.months_avail ?? []).filter(m => m.startsWith(`${data.year}-`)).map(m => Number(m.slice(5)))
  return (
    <div className="mx-auto flex h-full max-w-xl flex-col gap-3 px-4 py-4">
      <div className="flex flex-wrap items-center gap-2">
        <select className="min-h-9 rounded-lg border border-line bg-surface px-2 text-sm" value={data.year} onChange={e => set('jahr', e.target.value)} aria-label={t('Jahr')}>
          {(data.years.length ? data.years : [data.year]).map(y => <option key={y} value={y}>{y}</option>)}
        </select>
        <select className="min-h-9 rounded-lg border border-line bg-surface px-2 text-sm" value={data.month} onChange={e => set('monat', e.target.value === '0' ? '' : e.target.value)} aria-label={t('Monat')}>
          <option value={0}>{t('Ganzes Jahr')}</option>
          {monthsOfYear.map(m => <option key={m} value={m}>{textDate(`${data.year}-${String(m).padStart(2, '0')}-15`, { month: 'long' })}</option>)}
        </select>
        {admin && (
          <select className="min-h-9 rounded-lg border border-line bg-surface px-2 text-sm" value={user} onChange={e => set('konto', e.target.value)} aria-label={t('Konto')}>
            <option value="">{t('Alle zusammen')}</option>
            {data.users.map(u => <option key={u.abs_user_id} value={u.abs_user_id}>{u.name}</option>)}
          </select>
        )}
        <Link to="/hoerverlauf" className="ml-auto inline-flex min-h-9 items-center gap-1 text-sm text-muted hover:text-text"><X size={16} aria-hidden />{t('Schliessen')}</Link>
      </div>
      {data.hours === 0
        ? <p className="rounded-2xl border border-line bg-surface p-6 text-sm text-muted">{data.month ? t('In diesem Monat gibt es noch keinen Hörverlauf.') : t('In diesem Jahr gibt es noch keinen Hörverlauf.')}</p>
        : (
          <>
            <div ref={strip} className="flex h-[72vh] min-h-[440px] snap-x snap-mandatory gap-0 scroll-x no-bar overscroll-x-contain"
              onScroll={e => { const el = e.currentTarget; setPos(Math.round(el.scrollLeft / el.clientWidth)) }}>
              {list.map((c, i) => <Card key={i} i={i} kicker={c.kicker}>{c.body}</Card>)}
            </div>
            <div className="flex items-center justify-between gap-3">
              <button type="button" onClick={() => go(pos - 1)} disabled={pos === 0} className="flex h-11 w-11 items-center justify-center rounded-full border border-line disabled:opacity-30" aria-label={t('Zurück')}><ChevronLeft size={20} aria-hidden /></button>
              <div className="flex flex-wrap justify-center gap-1.5" aria-hidden>{list.map((_, i) => <span key={i} className={`h-1.5 rounded-full transition-all ${i === pos ? 'w-6 bg-accent' : 'w-1.5 bg-line'}`} />)}</div>
              <button type="button" onClick={() => go(pos + 1)} disabled={pos >= list.length - 1} className="flex h-11 w-11 items-center justify-center rounded-full border border-line disabled:opacity-30" aria-label={t('Weiter')}><ChevronRight size={20} aria-hidden /></button>
            </div>
            {data.covers?.length > 0 && <button type="button" onClick={() => setCollage(true)}
              className="mx-auto inline-flex min-h-11 items-center gap-2 rounded-lg border border-line px-4 text-sm"><ImageDown size={16} aria-hidden />{t('Als Bild teilen')}</button>}
            {collage && <CollageSheet w={data} onClose={() => setCollage(false)} />}
          </>
        )}
    </div>
  )
}
