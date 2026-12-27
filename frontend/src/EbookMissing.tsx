import { useState } from 'react'
import { Link } from 'react-router-dom'
import { BookX } from 'lucide-react'
import { api, langName, useData } from './api'
import { Chip, Cover, Empty, ErrorBox, LangTag, ask, tell } from './ui'
import { CopyTitle } from './CopyButton'
import { EbookControl, type EbookBook } from './EbookControl'
import { useLangs } from './session'
import { t } from './i18n'

interface Row extends EbookBook { series_id: number | null; series: string | null; link: string; lang: string; author: string; cover: string | null; original: boolean }
interface Originals { running: boolean; done: number; total: number; error: string | null; unchecked: number }
interface Data { have: number; items: Row[]; originals: Originals }
const STEP = 60
const fold = (tx: string) => tx.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')

/** Hörbücher im Bestand ohne E-Book: suchen, von Hand wählen oder als «Kein E-Book vorhanden» ausnehmen. */
export function EbookMissing() {
  const langs = useLangs()
  const [asking, setAsking] = useState(false)
  const { data, error, reload } = useData<Data>('/ebooks', asking ? 3000 : 0)
  if (asking && data && !data.originals.running) setAsking(false)
  if (!asking && data?.originals.running) setAsking(true)
  const [view, setView] = useState<'open' | 'originals' | 'none'>('open')
  const none = view === 'none'
  const [skip, setSkip] = useState<Set<number>>(new Set())  // Originale, zu denen es doch ein E-Book gibt
  const [lang, setLang] = useState('all')
  const [q, setQ] = useState('')
  const [shown, setShown] = useState(STEP)
  const [busy, setBusy] = useState(false)
  if (!data) return error ? <ErrorBox message={error} onRetry={reload} /> : <div className="skeleton h-64 rounded-2xl" />
  const needle = fold(q.trim())
  const base = data.items.filter(b => (lang === 'all' || b.lang === lang) && (!needle || fold(`${b.title} ${b.series ?? ''} ${b.author}`).includes(needle)))
  const list = base.filter(b => !!b.no_ebook === none && (view !== 'originals' || b.original))
  const chosen = view === 'originals' ? list.filter(b => !skip.has(b.id)) : list
  const count = (n: boolean) => base.filter(b => !!b.no_ebook === n).length
  const show = (v: typeof view) => { setView(v); setShown(STEP) }
  const o = data.originals
  const findOriginals = async () => {
    try { await api('/ebooks/originals', { method: 'POST' }); setAsking(true); reload() } catch (e) { await tell((e as Error).message) }
  }
  const markAll = async () => {
    const tx = none
      ? t('Bei {{n}} Hörbüchern wieder nach einem E-Book suchen?', { n: chosen.length })
      : t('{{n}} Hörbücher als «Kein E-Book vorhanden» markieren? ABW sucht dann nicht mehr danach. Du kannst es jederzeit zurücknehmen.', { n: chosen.length })
    if (!await ask(tx)) return
    setBusy(true)
    try { await api('/ebooks/none', { method: 'POST', body: JSON.stringify({ ids: chosen.map(b => b.id), none: !none }) }); reload() }
    catch (e) { await tell((e as Error).message) }
    finally { setBusy(false) }
  }
  return (
    <>
      <p className="mb-3 text-sm text-muted">{t('{{v0}} Hörbücher haben ein E-Book. Die Automatik sucht die fehlenden nach und nach, hier stösst du sie einzeln an.', { v0: data.have })}</p>
      <div className="mb-5 flex flex-wrap items-center gap-2">
        <Chip active={view === 'open'} onClick={() => show('open')} count={count(false)}>{t('E-Book fehlt')}</Chip>
        <Chip active={view === 'originals'} onClick={() => show('originals')} count={base.filter(b => b.original && !b.no_ebook).length}>{t('Audible Originals')}</Chip>
        <Chip active={none} onClick={() => show('none')} count={count(true)}>{t('Kein E-Book vorhanden')}</Chip>
        {langs.length > 1 && <>
          <span className="mx-1 h-6 w-px bg-line" aria-hidden />
          <Chip active={lang === 'all'} onClick={() => setLang('all')}>{t('Alle Sprachen')}</Chip>
          {langs.map(l => <Chip key={l} active={lang === l} onClick={() => setLang(l)}>{langName(l)}</Chip>)}
        </>}
        <input type="search" value={q} onChange={e => { setQ(e.target.value); setShown(STEP) }} placeholder={t('Titel, Serie oder Autor')} aria-label={t('Hörbücher ohne E-Book durchsuchen')}
          className="h-9 w-full rounded-lg border border-line bg-bg px-3 text-sm sm:w-auto sm:min-w-0 sm:flex-1 sm:max-w-xs" />
      </div>
      {view === 'originals' && (
        <div className="mb-4 rounded-xl border border-line bg-surface px-4 py-3 text-sm">
          <p className="text-muted">{t('Hörbücher, die Audible selbst verlegt. Zu vielen gibt es kein E-Book, zu Neuaufnahmen von Klassikern aber schon. Nimm bei diesen den Haken weg.')}</p>
          {o.running ? <p role="status" className="mt-2">{t('Fragt Audible: {{v0}} von {{v1}} Hörbüchern', { v0: o.done, v1: o.total })}</p>
            : o.unchecked > 0 && <button type="button" onClick={findOriginals} className="mt-2 min-h-10 rounded-lg border border-line px-3 font-semibold hover:border-accent hover:text-accent">{t('Bei Audible nachfragen ({{v0}} ungeprüft)', { v0: o.unchecked })}</button>}
          {o.error && <p role="alert" className="mt-2" style={{ color: 'var(--bad)' }}>{o.error}</p>}
        </div>
      )}
      {(view === 'originals' ? chosen.length > 0 : needle && list.length > 1) && (
        <button type="button" onClick={markAll} disabled={busy} className="mb-4 inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent disabled:opacity-60">
          <BookX size={13} aria-hidden />{none ? t('Alle {{n}} gefundenen doch suchen', { n: list.length }) : view === 'originals' ? t('{{n}} ausgewählte: kein E-Book vorhanden', { n: chosen.length }) : t('Alle {{n}} gefundenen: gibt es nicht', { n: list.length })}
        </button>
      )}
      {list.length === 0
        ? <Empty title={none ? t('Nichts markiert') : t('Kein E-Book fehlt')} text={needle ? t('Kein Hörbuch passt zur Suche.') : view === 'originals' ? (o.unchecked ? t('Frag zuerst bei Audible nach.') : t('Kein Hörbuch ohne E-Book ist ein Audible Original.')) : none ? t('Hier stehen Hörbücher, zu denen es kein E-Book gibt.') : t('Zu jedem Hörbuch liegt ein E-Book im Bestand oder es ist ausgenommen.')} />
        : <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
            {list.slice(0, shown).map(b => (
              <li key={b.id} className="flex flex-wrap items-center gap-3 p-3">
                {view === 'originals' && (
                  <input type="checkbox" checked={!skip.has(b.id)} aria-label={t('«{{v0}}» markieren', { v0: b.title })} className="h-5 w-5 shrink-0"
                    onChange={() => setSkip(v => { const n = new Set(v); if (!n.delete(b.id)) n.add(b.id); return n })} />
                )}
                <Link to={b.link} className={`flex min-w-0 items-center gap-3 lg:basis-0 lg:flex-1 ${view === 'originals' ? 'flex-1 basis-0' : 'basis-full'}`}>
                  <Cover src={b.cover} alt="" className="h-14 w-14 shrink-0 rounded-lg" />
                  <div className="min-w-0">
                    <p className="flex items-center gap-2 text-xs text-muted"><LangTag lang={b.lang} />{b.series && <span className="truncate">{b.series}{b.sequence ? t(', Band {{v0}}', { v0: b.sequence }) : ''}</span>}</p>
                    <p className="truncate text-[0.9375rem] font-semibold leading-snug">{b.title}</p>
                    <p className="truncate text-xs text-muted">{b.author}{!b.no_ebook && b.ebook?.message && b.ebook.state !== 'loading' ? ` · ${t('Letzte Suche: {{v0}}', { v0: b.ebook.message })}` : ''}</p>
                  </div>
                </Link>
                <div className="flex flex-wrap items-center gap-2 pl-[68px] lg:pl-0"><CopyTitle title={b.title} author={b.author} /><EbookControl b={b} onChange={reload} /></div>
              </li>
            ))}
          </ul>}
      {list.length > shown && (
        <div className="mt-4 text-center">
          <button type="button" onClick={() => setShown(n => n + STEP)} className="min-h-9 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent">{t('Weitere {{v0}} zeigen', { v0: Math.min(STEP, list.length - shown) })}</button>
        </div>
      )}
    </>
  )
}
