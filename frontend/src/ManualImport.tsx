import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ChevronDown, EyeOff, FolderInput, Loader2, Plus, RefreshCw, Search } from 'lucide-react'
import { api, fmtDateTime, useData } from './api'
import { Button, Empty, LangTag } from './ui'
import { locale, t } from './i18n'

interface Sug {
  book_id: number; title: string; series: string | null; series_id: number | null; sequence: string | null; lang: string; owned: boolean; points: number
  narrator?: string | null; files?: number | null; bytes?: number | null; runtime_min?: number | null
}
interface Job { running: boolean; text: string; error?: boolean; download_id: number | null }
interface Item {
  path: string; root: string; name: string; rel: string; bytes: number; files: number; modified: string | null; suggestions: Sug[]; job: Job | null
  twin?: Sug | null; kind?: 'audio' | 'ebook'
}
interface Overview { roots: { name: string; path: string }[]; items: Item[] }
interface Hit { asin: string; lang: string; title: string; author: string; narrator: string; series: string | null; sequence: string | null; runtime_min: number | null; cover_url: string | null; in_library: boolean }

const size = (b: number) => b > 1e9 ? t('{{v0}} GB', { v0: (b / 1e9).toLocaleString(locale(), { maximumFractionDigits: 1 }) }) : t('{{v0}} MB', { v0: Math.round(b / 1e6).toLocaleString(locale()) })
const hours = (min: number) => t('{{v0}} h {{v1}} min', { v0: Math.floor(min / 60), v1: min % 60 })

/** Ordnername ohne Kennungen und Zusätze als Suchtext für Audible. */
const searchText = (name: string) => name.replace(/\[[^\]]*\]|\((?:audiobook|ungekürzt|unabridged)\)/gi, ' ').replace(/[_.]+/g, ' ')
  .replace(/\b(?:cd|disc|teil)\s*\d+\b/gi, ' ').replace(/\s+-\s+/g, ' ').replace(/\s+/g, ' ').trim()

/** Fassung erkennbar machen: Sprecher und beim Bestand Dateien, Grösse und Laufzeit, dazu ob der Ordner genau so aussieht. */
function SugLabel({ s, it }: { s: Sug; it: Item }) {
  const same = s.owned && s.files === it.files && !!s.bytes && Math.abs(s.bytes - it.bytes) <= 0.01 * s.bytes
  return (
    <span className="min-w-0">
      <LangTag lang={s.lang} />{' '}
      <span className="font-medium">{s.title}</span>
      {s.series && <span className="text-muted">{' · '}{s.series}{s.sequence ? t(', Band {{v0}}', { v0: s.sequence }) : ''}</span>}
      {s.narrator && <span className="text-muted">{' · '}{t('gelesen von {{v0}}', { v0: s.narrator })}</span>}
      {s.owned
        ? <span className={same ? 'text-warn' : 'text-muted'}>{' · '}{t('im Bestand')}
            {s.files ? `: ${t('{{n}} Dateien', { n: s.files })}${s.bytes ? `, ${size(s.bytes)}` : ''}${s.runtime_min ? `, ${hours(s.runtime_min)}` : ''}` : ''}
            {same ? ` · ${t('gleich wie dieser Ordner')}` : ` · ${t('wird verglichen')}`}</span>
        : <span className="text-muted">{' · '}{t('fehlt')}</span>}
    </span>
  )
}

/** Buch bei Audible suchen, anlegen und den Ordner gleich dafür übernehmen (statt Umweg über Entdecken). */
function CreateFromAudible({ it, onDone }: { it: Item; onDone: (msg: string) => void }) {
  const [q, setQ] = useState(() => searchText(it.name))
  const [hits, setHits] = useState<Hit[] | null>(null)
  const [pick, setPick] = useState<Hit | null>(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const search = async (e?: FormEvent) => {
    e?.preventDefault()
    if (q.trim().length < 2) return
    setBusy(true); setMsg(null); setPick(null)
    try { const r = await api<Hit[]>(`/discover/search?q=${encodeURIComponent(q.trim())}&lang=all`); setHits(r); setPick(r[0] ?? null) }
    catch (err) { setMsg((err as Error).message); setHits([]) } finally { setBusy(false) }
  }
  const create = async () => {
    if (!pick) return
    setBusy(true); setMsg(null)
    try {
      const j = await api<Job>('/manual/create', { method: 'POST', body: JSON.stringify({ path: it.path, asin: pick.asin, lang: pick.lang, title: pick.title, author: pick.author, series: pick.series, cover_url: pick.cover_url }) })
      onDone(j.text)
    } catch (err) { setMsg((err as Error).message) } finally { setBusy(false) }
  }
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-line bg-surface-2 p-3">
      <form onSubmit={search} className="flex gap-2">
        <input type="search" value={q} onChange={e => setQ(e.target.value)} aria-label={t('Bei Audible suchen')}
          className="min-h-10 min-w-0 flex-1 rounded-lg border border-line bg-surface px-3 text-sm" />
        <Button type="submit" disabled={busy || q.trim().length < 2}><Search size={14} aria-hidden />{t('Bei Audible suchen')}</Button>
      </form>
      {hits && (hits.length === 0
        ? <p className="text-sm text-muted">{t('Keine Treffer bei Audible. Versuche es mit weniger Wörtern, nur dem Titel oder nur dem Autor.')}</p>
        : (
          <ul className="flex flex-col gap-1 text-sm">
            {hits.slice(0, 8).map(h => (
              <li key={h.asin + h.lang}>
                <label className="flex min-h-9 cursor-pointer items-center gap-2">
                  <input type="radio" name={`a-${it.path}`} checked={pick?.asin === h.asin && pick.lang === h.lang} onChange={() => setPick(h)} />
                  <span className="min-w-0">
                    <LangTag lang={h.lang} />{' '}<span className="font-medium">{h.title}</span>
                    <span className="text-muted">{' · '}{h.author}{h.series ? ` · ${h.series}${h.sequence ? t(', Band {{v0}}', { v0: h.sequence }) : ''}` : ''}
                      {h.narrator ? ` · ${t('gelesen von {{v0}}', { v0: h.narrator })}` : ''}{h.runtime_min ? ` · ${hours(h.runtime_min)}` : ''}
                      {h.in_library ? ` · ${t('schon in ABW')}` : ''}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        ))}
      {hits && hits.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" disabled={!pick || busy} onClick={create}>
            {busy ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Plus size={14} aria-hidden />}{t('Anlegen und übernehmen')}
          </Button>
          <span className="text-xs text-muted">{t('Legt das Buch an wie «Hinzufügen» unter Entdecken, sucht es aber nicht, sondern übernimmt diesen Ordner.')}</span>
        </div>
      )}
      {msg && <p role="status" className="text-sm">{msg}</p>}
    </div>
  )
}

function FolderRow({ it, onChange }: { it: Item; onChange: () => void }) {
  const [q, setQ] = useState('')
  const [found, setFound] = useState<Sug[] | null>(null)
  const [choice, setChoice] = useState<Sug | null>(it.suggestions[0] ?? null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [audible, setAudible] = useState(it.suggestions.length === 0)
  useEffect(() => {
    if (q.trim().length < 2) return
    const h = setTimeout(() => { api<Sug[]>(`/manual/books?q=${encodeURIComponent(q)}`).then(setFound).catch(() => setFound([])) }, 300)
    return () => clearTimeout(h)
  }, [q])
  const start = async () => {
    if (!choice) return
    setBusy(true); setMsg(null)
    try { const j = await api<Job>('/manual', { method: 'POST', body: JSON.stringify({ path: it.path, book_id: choice.book_id }) }); setMsg(j.text); onChange() }
    catch (e) { setMsg((e as Error).message) } finally { setBusy(false) }
  }
  const hide = async () => { await api('/manual/hide', { method: 'POST', body: JSON.stringify({ path: it.path }) }); onChange() }
  const options = q.trim().length >= 2 ? found ?? [] : it.suggestions
  return (
    <li className="rounded-xl border border-line bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="break-words font-semibold">{it.name}</p>
          <p className="break-words text-sm text-muted">{t(it.root)} · {it.rel} · {it.kind === 'ebook' ? t('E-Book, {{n}} EPUB', { n: it.files }) : t('{{n}} Audiodateien', { n: it.files })} · {size(it.bytes)}{it.modified ? ` · ${fmtDateTime(it.modified)}` : ''}</p>
        </div>
        <Button onClick={hide} title={t('Diesen Ordner nicht mehr anzeigen')}><EyeOff size={14} aria-hidden />{t('Ausblenden')}</Button>
      </div>
      {it.job
        ? <p role="status" className="mt-3 text-sm">{it.job.running && <Loader2 size={14} className="mr-1 inline animate-spin" aria-hidden />}{it.job.text}
            {it.job.download_id && <> {' '}<Link to="/pruefen?tab=active" className="font-medium text-accent hover:underline">{t('Zum Download')}</Link></>}</p>
        : (
          <div className="mt-3 flex flex-col gap-2">
            {it.suggestions.length > 0 && <>
              <input type="search" value={q} onChange={e => setQ(e.target.value)} placeholder={t('Anderes Buch suchen (Titel, Serie, Autor)')}
                className="min-h-10 w-full rounded-lg border border-line bg-surface-2 px-3 text-sm" aria-label={t('Buch suchen')} />
              {options.length > 0 && (
                <ul className="flex flex-col gap-1 text-sm">
                  {options.map(s => (
                    <li key={s.book_id}>
                      <label className="flex min-h-9 cursor-pointer items-center gap-2">
                        <input type="radio" name={`m-${it.path}`} checked={choice?.book_id === s.book_id} onChange={() => setChoice(s)} />
                        <SugLabel s={s} it={it} />
                      </label>
                    </li>
                  ))}
                </ul>
              )}
              <div className="flex flex-wrap items-center gap-3">
                <Button variant="primary" disabled={!choice || busy} onClick={start}>
                  {busy ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <FolderInput size={14} aria-hidden />}{t('Übernehmen und prüfen')}
                </Button>
                {!audible && <button type="button" onClick={() => setAudible(true)} className="min-h-9 text-sm font-medium text-accent hover:underline">{t('Nicht dabei? Bei Audible suchen und anlegen')}</button>}
                {msg && <span role="status" className="text-sm">{msg}</span>}
              </div>
            </>}
            {it.suggestions.length === 0 && <p className="text-sm text-muted">{t('Dieses Buch gibt es in ABW noch nicht. Suche es bei Audible und lege es an, ABW übernimmt den Ordner dann gleich dafür.')}</p>}
            {audible && <CreateFromAudible it={it} onDone={m => { setMsg(m); onChange() }} />}
          </div>
        )}
    </li>
  )
}

/** Ordner, die Datei für Datei schon im Bestand liegen: meist Reste früherer Übernahmen. */
function Twins({ items, onChange }: { items: Item[]; onChange: () => void }) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const hideAll = async () => {
    setBusy(true)
    try { for (const it of items) await api('/manual/hide', { method: 'POST', body: JSON.stringify({ path: it.path }) }) } finally { setBusy(false); onChange() }
  }
  return (
    <section className="rounded-xl border border-line bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button type="button" onClick={() => setOpen(o => !o)} aria-expanded={open} className="flex min-h-9 items-center gap-2 text-left font-semibold">
          <ChevronDown size={16} className={`transition-transform ${open ? '' : '-rotate-90'}`} aria-hidden />
          {t('Schon im Bestand ({{n}})', { n: items.length })}
        </button>
        <Button onClick={hideAll} disabled={busy}>{busy ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <EyeOff size={14} aria-hidden />}{t('Alle ausblenden')}</Button>
      </div>
      <p className="mt-1 text-sm text-muted">{t('Gleich viele Audiodateien und fast gleich gross wie ein Buch im Bestand: eine Kopie, meist der Rest einer früheren Übernahme. Übernehmen bringt nichts.')}</p>
      {open && (
        <ul className="mt-3 flex flex-col gap-2 text-sm">
          {items.map(it => (
            <li key={it.path} className="flex flex-wrap items-start justify-between gap-2 border-t border-line pt-2">
              <span className="min-w-0 break-words">
                <span className="font-medium">{it.name}</span>
                <span className="text-muted">{' · '}{t(it.root)} · {it.kind === 'ebook' ? t('E-Book, {{n}} EPUB', { n: it.files }) : t('{{n}} Audiodateien', { n: it.files })} · {size(it.bytes)}</span><br />
                {it.twin && <span className="text-muted">{t('Kopie von')}{' '}<LangTag lang={it.twin.lang} />{' '}{it.twin.title}
                  {it.twin.series ? ` · ${it.twin.series}${it.twin.sequence ? t(', Band {{v0}}', { v0: it.twin.sequence }) : ''}` : ''}
                  {it.twin.narrator ? ` · ${t('gelesen von {{v0}}', { v0: it.twin.narrator })}` : ''}</span>}
              </span>
              <Button onClick={async () => { await api('/manual/hide', { method: 'POST', body: JSON.stringify({ path: it.path }) }); onChange() }}>
                <EyeOff size={14} aria-hidden />{t('Ausblenden')}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

/** Hörbuch-Ordner von Hand einem Buch zuordnen: Kopie, dann normale Ankunftsprüfung und Ablage. */
export function ManualImport() {
  const [refresh, setRefresh] = useState(0)
  const { data, error, reload } = useData<Overview>(`/manual${refresh ? '?refresh=true' : ''}`, 10000)
  if (error && !data) return <p className="text-sm">{error}</p>
  if (!data) return <div className="skeleton h-64 rounded-2xl" />
  const twins = data.items.filter(it => it.twin && !it.job)
  const known = data.items.filter(it => !twins.includes(it) && (it.suggestions.length > 0 || it.job))
  const unknown = data.items.filter(it => !twins.includes(it) && !known.includes(it))
  const group = (title: string, text: string, items: Item[]) => items.length > 0 && (
    <section className="flex flex-col gap-3">
      <div>
        <h3 className="font-semibold">{title}</h3>
        <p className="text-sm text-muted">{text}</p>
      </div>
      <ul className="grid grid-cols-1 gap-3 xl:grid-cols-2">{items.map(it => <FolderRow key={it.path} it={it} onChange={reload} />)}</ul>
    </section>
  )
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted">
          {t('Ordner aus {{v0}}, die zu keinem ABW-Download gehören. «Übernehmen» kopiert den Ordner, danach prüft und legt ABW ihn ab wie jeden Download. Der Ordner selbst bleibt unverändert.', { v0: data.roots.map(r => t(r.name)).join(', ') })}
        </p>
        <Button onClick={() => { setRefresh(n => n + 1); reload() }}><RefreshCw size={14} aria-hidden />{t('Neu einlesen')}</Button>
      </div>
      {data.items.length === 0
        ? <Empty title={t('Keine Ordner gefunden')} text={t('Lege Hörbuch-Ordner in den Eingangsordner (ABW_IMPORT_ROOT, in Docker IMPORT_HOST) oder in ein Download-Ziel.')} />
        : <>
            {group(t('Zuordnen ({{n}})', { n: known.length }), t('ABW kennt passende Bücher. Sprecher und Bestand zeigen, welche Fassung gemeint ist.'), known)}
            {group(t('Nicht in ABW ({{n}})', { n: unknown.length }), t('Kein passendes Buch in ABW. Bei Audible suchen, anlegen und übernehmen geht direkt hier.'), unknown)}
            {twins.length > 0 && <Twins items={twins} onChange={reload} />}
          </>}
    </div>
  )
}
