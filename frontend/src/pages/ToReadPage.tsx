import { useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowDownToLine, ArrowLeft, ArrowUpToLine, Check, Play, Send, Sparkles, ThumbsUp, X } from 'lucide-react'
import { api, fmtDate, fmtDateTime, fmtSeriesSize, useData, type BookState } from '../api'
import { Badge, Cover, Empty, ErrorBox, LangTag, Page, roundBtn, SkeletonGrid } from '../ui'
import { listName, useLists, type PlayList } from '../Lists'
import { ShelvesSection } from '../Shelves'
import { locale, t, volWord } from '../i18n'
import { play as startPlayer } from '../player/store'
import { openPlayer } from '../player/host'
import { audibleUrl } from '../session'

interface TBook {
  id: number; title: string; sequence: string | null; author: string | null; narrator: string | null; runtime_min: number | null
  cover: string | null; abs_item_id: string | null; state: BookState; release_date: string | null; progress: number | null; finished: boolean
}
interface Stats { done: number; total: number; pct: number | null; hours_done: number; hours_total: number; min_left: number }
export interface Entry {
  key: string; kind: 'edition' | 'book'; source: 'manual' | 'auto' | 'rec' | 'suggest'; series_id: number | null; series: string | null; author: string | null
  cover: string | null; lang: string; variant: string | null; left: number; stats: Stats; last: string; pinned?: boolean; eta?: string | null; book: TBook
  vols?: { id: number; title: string; sequence: string | null; runtime_min: number | null }[]; vols_n?: number
  from?: string[]; why?: string[]
}
export interface Overview { list_id: number; next: Entry[]; waiting: Entry[]; hours: number; pace_h: number | null; abs_url: string; recommended: Entry[]; suggested: Entry[]; resume?: Entry | null }
export interface Heard {
  id: number; title: string; sequence: string | null; author: string | null; lang: string; series: string | null; series_id: number | null
  finished_at: string; key: string; cover: string | null; sent_to: string[]; count: number
  series_books: number | null; series_hours: number | null
  blocked: { id: number; name: string; why: 'heard' | 'listed' }[]
}
const WHY = { heard: t('hat sie schon gehört'), listed: t('hat sie auf einer Liste') } as const
interface Pick {
  asin: string; lang: string; title: string; author: string; series: string | null; series_asin: string | null; series_id: number | null
  series_books: number | null; series_min: number | null; cover_url: string | null; genre: string | null; explore: boolean; because: string[]; voices?: string[]; rating: number | null; in_library: boolean
}

const parse = (key: string) => ({ kind: key[0] === 'e' ? 'edition' : 'book', id: Number(key.slice(1)) })

/** Eine Zeile je Serie: Serienname, nächster Band, Fortschritt über die ganze Serie. */
function Row({ x, absUrl, onRemove, actions }: { x: Entry; absUrl: string; onRemove?: () => void; actions?: React.ReactNode }) {
  const b = x.book
  const st = x.stats
  const play = b.abs_item_id && absUrl ? `${absUrl}/item/${b.abs_item_id}` : null
  const canPlay = b.state === 'owned' && !!b.abs_item_id
  const name = x.series ?? b.title
  const bookPct = Math.round((b.progress ?? 0) * 100)
  return (
    <li className="flex items-center gap-3 border-t border-line px-3 py-3 first:border-t-0 sm:px-4">
      <Cover src={x.cover ?? b.cover} alt={name} className={`w-14 shrink-0 rounded-md ${b.state === 'owned' ? '' : 'opacity-70 saturate-50'}`} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold">
          {x.series_id ? <Link to={`/serie/${x.series_id}`} className="hover:text-accent">{name}</Link> : name}
        </p>
        <p className="truncate text-xs text-muted">
          {[x.author, x.series && (b.sequence ? t('weiter mit Band {{v0}}: {{v1}}', { v0: b.sequence, v1: b.title }) : b.title), bookPct > 0 && !b.finished && t('{{v0}} % gehört', { v0: bookPct })].filter(Boolean).join(' · ')}
        </p>
        {x.series && st.total > 0 && (
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
            <div className="h-1.5 w-full max-w-56 overflow-hidden rounded-full bg-surface-2" role="progressbar" aria-label={t('Fortschritt in {{v0}}', { v0: name })}
              aria-valuemin={0} aria-valuemax={100} aria-valuenow={st.pct ?? 0}>
              <div className="h-full rounded-full" style={{ width: `${st.pct ?? 0}%`, background: 'var(--accent)' }} />
            </div>
            <span className="tabular font-semibold text-text">{st.pct ?? 0} %</span>
            <span className="tabular">{st.done} {t('von')}{' '}{st.total} {t('Bänden gehört')}</span>
            {st.hours_total > 0 && <span className="tabular text-faint">{st.hours_done} {t('von')}{' '}{st.hours_total} h</span>}
          </div>
        )}
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <LangTag lang={x.lang} />
          {x.variant && <span className="rounded-full bg-surface-2 px-2 py-0.5 text-xs text-muted">{t(x.variant)}</span>}
          {b.state !== 'owned' && <Badge status={b.state} label={b.state === 'upcoming' ? (b.release_date ? t('Erscheint {{v0}}', { v0: fmtDate(b.release_date) }) : t('Termin offen')) : undefined} />}
        </div>
        {x.from && x.from.length > 0 && (
          <p className="mt-1.5 inline-flex items-center gap-1 text-xs font-medium" style={{ color: 'var(--accent)' }}>
            <ThumbsUp size={12} aria-hidden />{x.series ? t('Serie') : t('Buch')} {t('empfohlen von')}{' '}{x.from.join(', ')}
          </p>
        )}
        {x.why && x.why.length > 0 && <p className="mt-1.5 text-xs text-muted">{x.why.join(' · ')}{b.release_date ? t(' · Band erschienen {{v0}}', { v0: fmtDate(b.release_date) }) : ''}</p>}
        {actions && <div className="mt-2 flex flex-wrap gap-1.5">{actions}</div>}
      </div>
      <div className="flex shrink-0 flex-col items-center">
        {canPlay ? (
          <button type="button" onClick={() => { startPlayer(b.id); openPlayer() }} aria-label={t('{{v0}} abspielen', { v0: b.title })} title={t('Abspielen')}
            className="flex h-8 w-9 items-center justify-center rounded-lg text-accent hover:bg-surface-2"><Play size={16} aria-hidden /></button>
        ) : play && (
          <a href={play} target="_blank" rel="noreferrer" aria-label={t('{{v0}} in Audiobookshelf abspielen', { v0: b.title })} title={t('Nächsten Band in Audiobookshelf öffnen')}
            className="flex h-8 w-9 items-center justify-center rounded-lg text-accent hover:bg-surface-2"><Play size={16} aria-hidden /></a>
        )}
        {onRemove && (
          <button type="button" onClick={onRemove} aria-label={t('{{v0}} von der Liste nehmen', { v0: name })} title={t('Von der Liste nehmen')}
            className="flex h-8 w-9 items-center justify-center rounded-lg text-faint hover:bg-surface-2 hover:text-text"><X size={16} aria-hidden /></button>
        )}
      </div>
    </li>
  )
}

function Block({ title, hint, children }: { title?: string; hint?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="mb-8">
      {title && <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">{title}</h2>
        {hint && <span className="text-sm text-muted">{hint}</span>}
      </div>}
      <ul className="overflow-hidden rounded-xl border border-line bg-surface">{children}</ul>
    </section>
  )
}

/** Ein Vorschlag mit Cover, Angaben und den drei Knöpfen. */
function PickRow({ p, onPick }: { p: Pick; onPick: (a: Action) => Promise<void> }) {
  return (
    <li className="flex items-center gap-3 border-t border-line px-3 py-3 first:border-t-0 sm:px-4">
    <Cover src={p.cover_url} alt={p.series ?? p.title} className="w-14 shrink-0 rounded-md" />
    <div className="min-w-0 flex-1">
      <p className="truncate text-sm font-semibold">
        {p.series_id ? <Link to={`/serie/${p.series_id}`} className="hover:text-accent">{p.series ?? p.title}</Link>
          : <a href={audibleUrl(p.lang, p.asin)} target="_blank" rel="noreferrer" className="hover:text-accent">{p.series ?? p.title}</a>}
      </p>
      <p className="truncate text-xs text-muted">{[p.author, p.series && fmtSeriesSize(p.series_books, p.series_min), p.rating && t('★ {{v0}}', { v0: p.rating.toLocaleString(locale()) })].filter(Boolean).join(' · ')}</p>
      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
        <LangTag lang={p.lang} />
        {p.genre && <span className="rounded-full border border-line px-2 py-0.5 text-[0.6875rem] text-muted">{p.genre}</span>}
        {p.explore && <span className="inline-flex items-center gap-1 rounded-full bg-surface-2 px-2 py-0.5 text-xs" style={{ color: 'var(--info)' }}><Sparkles size={11} aria-hidden />{t('Mal was anderes')}</span>}
      </div>
      {p.because.length > 0 && <p className="mt-1 line-clamp-1 text-xs text-faint">{t('Ähnlich wie')}{' '}{p.because.join(', ')}</p>}
      {!!p.voices?.length && <p className="mt-1 line-clamp-1 text-xs text-faint">{t('Bekannte Stimme')}{': '}{p.voices.join(', ')}</p>}
      {!p.in_library && <p className="mt-1 text-xs text-faint">{t('Noch nicht in ABW: kommt beim Übernehmen in die Bibliothek und wird gesucht.')}</p>}
      <div className="mt-2 flex flex-wrap gap-1.5"><Decide name={p.series ?? p.title} onPick={onPick} /></div>
    </div>
  </li>
  )
}

/** Vorschläge, die zu einer eigenen Liste passen: aus dem, was darauf steht oder von ihr gehört wurde. */
function ListPicks({ list, onChange }: { list: PlayList; onChange: () => void }) {
  const path = `/lists/${list.id}/suggest`
  const { data, error, loading, reload } = useData<{ based_on: string[]; own: Pick[]; new: Pick[] }>(path, 0, true)
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [done, setDone] = useState<string[]>([])  // schon entschieden, bis die neuen Vorschläge da sind
  const decide = async (p: Pick, action: Action) => {
    setErr(null); setNote(null)
    try {
      const r = await api<{ pending?: boolean; message?: string; library?: boolean }>(path, { method: 'POST', body: JSON.stringify({ ...p, action }) })
      const name = p.series ?? p.title
      setDone(d => [...d, p.asin])
      if (r.pending) setNote(r.message ?? t('Vorgemerkt.'))
      else if (action !== 'no') setNote(r.library ? t('«{{v0}}» in die Bibliothek aufgenommen und auf die Liste gesetzt.', { v0: name }) : t('«{{v0}}» steht jetzt auf «{{v1}}».', { v0: name, v1: listName(list) }))
      reload(); if (action !== 'no') onChange()
    } catch (e) { setErr((e as Error).message) }
  }
  const own = data?.own.filter(p => !done.includes(p.asin)) ?? [], fresh = data?.new.filter(p => !done.includes(p.asin)) ?? []
  const part = (items: Pick[], title: string, hint: string) => !!items.length && <Block title={title} hint={hint}>{items.map(p => <PickRow key={p.asin} p={p} onPick={a => decide(p, a)} />)}</Block>
  return (
    <>
      {err && <ErrorBox message={err} plain />}
      {note && <p role="status" className="mb-3 text-sm text-muted">{note}</p>}
      {error && !data ? <ErrorBox message={error} onRetry={reload} />
        : loading && !data ? <p className="mb-8 rounded-xl border border-line bg-surface px-4 py-6 text-sm text-muted">{t('Sucht, was zu dieser Liste passt. Das dauert beim ersten Mal einen Moment…')}</p>
        : !own.length && !fresh.length ? <div className="mb-8"><Empty title={t('Noch keine Vorschläge für diese Liste')} text={data?.based_on.length ? t('Gerade passt nichts Weiteres. Mit jeder Serie auf der Liste werden die Vorschläge besser.') : t('Sobald etwas auf der Liste steht oder von ihr gehört wurde, findet ABW Ähnliches.')} /></div>
        : <>{part(own, t('Schon in deiner Bibliothek'), t('noch nicht gehört'))}{part(fresh, t('Neu entdecken'), t('noch nicht in der Bibliothek'))}</>}
    </>
  )
}

/** Drei Serien aus «Für dich»: drei Genres, eine davon «Mal was anderes». Lädt separat nach,
 *  weil «Für dich» beim ersten Aufruf länger braucht. */
function Picks({ onChange }: { onChange: () => void }) {
  const { data, error, loading, reload } = useData<Pick[]>('/toread/picks')
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const { choose } = useLists()
  const decide = async (p: Pick, action: Action) => {
    const to = action === 'no' ? {} : await choose(p.series ?? p.title)
    if (!to) return
    setErr(null); setNote(null)
    try {
      const r = await api<{ pending?: boolean; message?: string; library?: boolean }>('/toread/picks/decide', { method: 'POST', body: JSON.stringify({ ...p, action, list: to.list }) })
      if (r.pending) setNote(r.message ?? t('Vorgemerkt.'))
      else if (r.library) setNote(t('«{{v0}}» in die Bibliothek aufgenommen und auf die Liste gesetzt.', { v0: p.series ?? p.title }))
      reload(); onChange()
    } catch (e) { setErr((e as Error).message) }
  }
  return (
    <section className="mb-8">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">{t('Aus Entdecken')}</h2>
        <span className="text-sm text-muted">{t('drei Genres, eines davon mal was anderes')}</span>
      </div>
      {err && <ErrorBox message={err} plain />}
      {note && <p role="status" className="mb-2 text-sm text-muted">{note}</p>}
      {error && !data ? <ErrorBox message={error} onRetry={reload} />
        : loading && !data ? <p className="rounded-xl border border-line bg-surface px-4 py-6 text-sm text-muted">{t('Fragt Audible nach passenden Serien…')}</p>
        : !data?.length ? <p className="rounded-xl border border-dashed border-line px-4 py-6 text-center text-sm text-muted">{t('Gerade keine neuen Vorschläge.')}</p>
        : (
          <ul className="overflow-hidden rounded-xl border border-line bg-surface">
            {data.map(p => <PickRow key={p.asin} p={p} onPick={a => decide(p, a)} />)}
          </ul>
        )}
    </section>
  )
}

/** Rahmen der Unterseiten von «Hören» mit Weg zurück. */
function SubPage({ title, subtitle, children }: { title: string; subtitle: string; children: React.ReactNode }) {
  return (
    <main className="anim-page mx-auto w-full max-w-3xl px-4 pb-16 pt-3 sm:px-6">
      <Link to="/hoeren" aria-label={t('Zurück zu Hören')} title={t('Zurück zu Hören')} className={roundBtn}><ArrowLeft size={20} aria-hidden /></Link>
      <h1 className="mt-3 text-2xl font-bold sm:text-3xl">{title}</h1>
      <p className="mb-5 mt-1 text-sm text-muted">{subtitle}</p>
      {children}
    </main>
  )
}

const useOverview = () => {
  const id = Number(useSearchParams()[0].get('liste')) || null
  return useData<Overview>(id ? `/toread?list=${id}` : '/toread', 60000, true)
}

/** Einträge einer Liste, deren nächster Band noch fehlt. */
export function WaitingPage() {
  const { data, error, loading, reload } = useOverview()
  const { reload: reloadLists } = useLists()
  const [err, setErr] = useState<string | null>(null)
  const remove = async (key: string) => {
    const { kind, id } = parse(key)
    setErr(null)
    try { await api(`/toread/${kind}/${id}?list=${data!.list_id}`, { method: 'DELETE' }); reload(); reloadLists() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <SubPage title={t('Wartet auf den nächsten Band')} subtitle={t('Sobald der Band da ist, rückt die Serie von selbst auf die Liste.')}>
      {err && <ErrorBox message={err} plain />}
      {error && !data ? <ErrorBox message={error} onRetry={reload} /> : loading && !data ? <SkeletonGrid n={4} />
        : !data?.waiting.length ? <Empty title={t('Nichts wartet')} text={t('Von allen Serien auf dieser Liste liegt der nächste Band bereit.')} />
        : <Block>{data.waiting.map(x => <Row key={x.key} x={x} absUrl={data.abs_url} onRemove={() => remove(x.key)} />)}</Block>}
    </SubPage>
  )
}

/** Empfehlungen anderer Benutzer, Vorschläge aus dem Gehörten und drei Serien aus Entdecken. */
export function SuggestionsPage() {
  const { data: d, error, loading, reload } = useOverview()
  const { choose, lists, reload: reloadLists } = useLists()
  const [err, setErr] = useState<string | null>(null)
  // Eigene Liste (nicht die Standardliste): Vorschläge nur aus ihr, und sie landen ohne Rückfrage auf ihr
  const id = Number(useSearchParams()[0].get('liste'))
  const list = lists.find(x => x.id === id && !x.std) ?? null
  const decide = async (path: string, action: Action, name: string) => {
    const to = action === 'no' ? {} : list ? { list: list.id } : await choose(name)
    if (!to) return
    setErr(null)
    try { await api(path, { method: 'POST', body: JSON.stringify({ action, list: to.list }) }); reload(); reloadLists() } catch (e) { setErr((e as Error).message) }
  }
  const nameOf = (x: Entry) => x.series ?? x.book.title
  return (
    <SubPage title={t('Empfohlen und Vorschläge')} subtitle={list ? t('Passend zu «{{v0}}»: aus dem, was auf der Liste steht oder von ihr gehört wurde.', { v0: listName(list) }) : t('Von anderen Benutzern, aus deinen Serien und aus Entdecken.')}>
      {err && <ErrorBox message={err} plain />}
      {list && <ListPicks key={list.id} list={list} onChange={() => { reload(); reloadLists() }} />}
      {error && !d ? <ErrorBox message={error} onRetry={reload} /> : loading && !d ? <SkeletonGrid n={4} /> : null}
      {!!d?.recommended.length && (
        <Block title={t('Empfohlen')} hint={t('von anderen Benutzern')}>
          {d.recommended.map(x => <Row key={x.key} x={x} absUrl={d.abs_url} actions={<Decide name={nameOf(x)} onPick={a => decide(`/toread/rec/${x.key}`, a, nameOf(x))} />} />)}
        </Block>
      )}
      {!!d?.suggested.length && (
        <Block title={t('Vorschläge')} hint={list ? t('von dieser Liste gehört, mit weiterem Band') : t('hoch bewertet oder fast fertig gehört, mit neuem Band')}>
          {d.suggested.map(x => <Row key={x.key} x={x} absUrl={d.abs_url} actions={<Decide name={nameOf(x)} onPick={a => decide(`/toread/suggest/${x.key.slice(1)}`, a, nameOf(x))} />} />)}
        </Block>
      )}
      {!list && <Picks onChange={() => { reload(); reloadLists() }} />}
    </SubPage>
  )
}

/** Eigene Regale (Filter über die Bibliothek). */
export function ShelvesPage() {
  return <SubPage title={t('Regale')} subtitle={t('Eigene Reihen nach deinen Regeln.')}><ShelvesSection /></SubPage>
}

type Action = 'top' | 'bottom' | 'no'

/** Drei Knöpfe für Empfehlungen und Vorschläge: zuoberst, zuunterst oder nicht auf die Liste. */
function Decide({ name, onPick }: { name: string; onPick: (a: Action) => Promise<void> }) {
  const [busy, setBusy] = useState<Action | null>(null)
  const btn = 'inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold transition-colors hover:border-accent hover:text-accent disabled:opacity-50'
  const pick = async (a: Action) => { setBusy(a); try { await onPick(a) } finally { setBusy(null) } }
  return (
    <>
      <button type="button" className={btn} disabled={!!busy} onClick={() => pick('top')} aria-label={t('{{v0}} zuoberst auf die Liste', { v0: name })}><ArrowUpToLine size={14} aria-hidden />{t('Zuoberst')}</button>
      <button type="button" className={btn} disabled={!!busy} onClick={() => pick('bottom')} aria-label={t('{{v0}} zuunterst auf die Liste', { v0: name })}><ArrowDownToLine size={14} aria-hidden />{t('Zuunterst')}</button>
      <button type="button" className={btn} disabled={!!busy} onClick={() => pick('no')} aria-label={t('{{v0}} nicht auf die Liste', { v0: name })}><X size={14} aria-hidden />{t('Nicht auf die Liste')}</button>
    </>
  )
}

/** Auswahl der Benutzer, denen eine Serie empfohlen wird. */
export function RecommendDialog({ book, onClose, onSent }: { book: Heard; onClose: () => void; onSent: () => void }) {
  const users = useData<{ id: number; name: string }[]>('/toread/users')
  const [pick, setPick] = useState<Set<number>>(new Set())
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const what = book.series ?? book.title
  const send = async () => {
    setBusy(true); setErr(null)
    try {
      await api('/toread/recommend', { method: 'POST', body: JSON.stringify({ book_id: book.id, to: [...pick] }) })
      onSent(); onClose()
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return createPortal(
    <div className="anim-fade fixed inset-0 z-[60] flex items-end justify-center bg-black/50 p-3 sm:items-center" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-labelledby="rec-title" onClick={e => e.stopPropagation()}
        className="anim-rise w-full max-w-sm rounded-2xl border border-line bg-surface p-4 shadow-2xl">
        <h2 id="rec-title" className="text-base font-semibold">{t('«{{v0}}» weiterempfehlen', { v0: what })}</h2>
        <p className="mt-1 text-sm text-muted">{book.series ? t('Die Serie erscheint') : t('Das Buch erscheint')} {t('bei den gewählten Benutzern unter «Hören».')}</p>
        {users.error && <ErrorBox message={users.error} plain />}
        {users.data && users.data.length === 0 && <p className="mt-3 text-sm text-muted">{t('Es gibt keine anderen Benutzer in ABW.')}</p>}
        <ul className="mt-3 flex max-h-72 flex-col gap-1 overflow-y-auto">
          {(users.data ?? []).map(u => {
            const on = pick.has(u.id)
            const already = book.sent_to.includes(u.name)
            const block = book.blocked.find(b => b.id === u.id)
            return (
              <li key={u.id}>
                <label className={`flex min-h-11 items-center gap-3 rounded-lg px-2 ${block ? 'opacity-60' : 'cursor-pointer hover:bg-surface-2'}`}>
                  <input type="checkbox" checked={on} disabled={!!block} className="h-4 w-4 accent-[var(--accent)]"
                    onChange={() => setPick(p => { const n = new Set(p); if (on) n.delete(u.id); else n.add(u.id); return n })} />
                  <span className="text-sm">{u.name}</span>
                  {(block || already) && <span className="ml-auto text-xs text-faint">{block ? WHY[block.why] : t('schon empfohlen')}</span>}
                </label>
              </li>
            )
          })}
        </ul>
        {err && <ErrorBox message={err} plain />}
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="min-h-11 rounded-lg px-4 text-sm text-muted hover:text-text">{t('Abbrechen')}</button>
          <button type="button" onClick={send} disabled={busy || pick.size === 0}
            className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-accent-strong px-4 text-sm font-semibold text-on-accent disabled:opacity-50">
            <Send size={15} aria-hidden />{busy ? t('Sendet…') : t('Empfehlen')}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}

/** Gehörte Bücher, zuletzt gehörtes zuerst, mit Knopf «Weiterempfehlen». */
function RecommendTab() {
  const { data, error, loading, reload } = useData<Heard[]>('/toread/heard')
  // Wem man empfehlen darf, legt der Administrator fest. Bei genau einem Empfänger gibt es keine Auswahl.
  const fixed = useData<{ id: number; name: string }[]>('/toread/users').data
  const [busy, setBusy] = useState<number | null>(null)
  const [open, setOpen] = useState<Heard | null>(null)
  const [shown, setShown] = useState(50)
  const [sent, setSent] = useState<string | null>(null)
  if (error && !data) return <ErrorBox message={error} onRetry={reload} />
  if (loading && !data) return <SkeletonGrid n={6} />
  const list = data ?? []
  const to = fixed ?? []
  const choose = to.length > 1
  const direct = async (b: Heard) => {
    setBusy(b.id); setSent(null)
    try {
      await api('/toread/recommend', { method: 'POST', body: JSON.stringify({ book_id: b.id, to: to.filter(u => !b.blocked.some(x => x.id === u.id)).map(u => u.id) }) })
      setSent(t('«{{v0}}» {{v1}} empfohlen.', { v0: b.series ?? b.title, v1: to.map(u => u.name).join(', ') })); reload()
    } catch (e) { setSent((e as Error).message) } finally { setBusy(null) }
  }
  if (fixed && !fixed.length) return <Empty title={t('Weiterempfehlen ist nicht freigegeben')} text={t('Der Administrator hat für dich keine Empfänger freigegeben.')} />
  if (!list.length) return <Empty title={t('Noch nichts gehört')} text={t('Sobald du ein Buch fertig gehört hast, kannst du seine Serie hier weiterempfehlen.')} />
  return (
    <>
      <p className="mb-3 text-sm text-muted">{t('Serien, aus denen du Bände fertig gehört hast, zuletzt gehörte zuerst. Empfohlen wird die ganze Serie')}{choose ? '' : t(', an {{v0}}', { v0: to.map(u => u.name).join(', ') })}.</p>
      {sent && <p role="status" className="mb-3 inline-flex items-center gap-1.5 text-sm" style={{ color: 'var(--ok)' }}><Check size={15} aria-hidden />{sent}</p>}
      <ul className="overflow-hidden rounded-xl border border-line bg-surface">
        {list.slice(0, shown).map(b => (
          <li key={b.id} className="flex items-center gap-3 border-t border-line px-3 py-2.5 first:border-t-0 sm:px-4">
            <Cover src={b.cover} alt={b.title} className="w-12 shrink-0 rounded-md" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold">
                {b.series_id ? <Link to={`/serie/${b.series_id}`} className="hover:text-accent">{b.series ?? b.title}</Link> : b.series ?? b.title}
              </p>
              <p className="truncate text-xs text-muted">{[b.author, b.series && t('{{v0}} {{v1}} gehört', { v0: b.count, v1: volWord(b.count) }), b.series && b.series_books && t('Serie: {{v0}}', { v0: fmtSeriesSize(b.series_books, b.series_hours ? b.series_hours * 60 : null) })].filter(Boolean).join(' · ')}</p>
              <p className="truncate text-xs text-faint">
                {t('Zuletzt')}{' '}{b.series && b.sequence ? t('Band {{v0}} ', { v0: b.sequence }) : ''}{t('gehört')}{' '}{fmtDateTime(b.finished_at)}{b.sent_to.length > 0 ? t(' · empfohlen an {{v0}}', { v0: b.sent_to.join(', ') }) : ''}
                {choose && b.blocked.length > 0 && t(' · nicht möglich bei {{v0}}', { v0: b.blocked.map(x => x.name).join(', ') })}
              </p>
            </div>
            {choose ? (
              <button type="button" onClick={() => setOpen(b)}
                className="inline-flex min-h-10 shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent">
                <ThumbsUp size={14} aria-hidden /><span className="hidden sm:inline">{t('Weiterempfehlen')}</span><span className="sm:hidden">{t('Empfehlen')}</span>
              </button>
            ) : to.length > 0 && to.every(u => b.blocked.some(x => x.id === u.id)) ? (
              <span className="max-w-32 shrink-0 text-right text-xs text-faint">
                {to.map(u => `${u.name} ${WHY[b.blocked.find(x => x.id === u.id)!.why]}`).join(', ')}
              </span>
            ) : (
              <button type="button" onClick={() => direct(b)} disabled={busy === b.id || !to.length || to.every(u => b.sent_to.includes(u.name))}
                className="inline-flex min-h-10 shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent disabled:opacity-50">
                {to.length && to.every(u => b.sent_to.includes(u.name)) ? <Check size={14} aria-hidden /> : <ThumbsUp size={14} aria-hidden />}
                {to.length && to.every(u => b.sent_to.includes(u.name)) ? t('Empfohlen') : busy === b.id ? t('Sendet…') : t('{{v0}} empfehlen', { v0: to.map(u => u.name).join(', ') || '…' })}
              </button>
            )}
          </li>
        ))}
      </ul>
      {shown < list.length && (
        <button type="button" onClick={() => setShown(shown + 50)} className="mt-3 min-h-11 w-full rounded-lg border border-line text-sm text-muted hover:text-text">
          {t('Weitere')}{' '}{Math.min(50, list.length - shown)} {t('von')}{' '}{list.length - shown} {t('anzeigen')}
        </button>
      )}
      {open && <RecommendDialog book={open} onClose={() => setOpen(null)} onSent={() => { setSent(t('«{{v0}}» empfohlen.', { v0: open.series ?? open.title })); reload() }} />}
    </>
  )
}

/** Seite «Weiterempfehlen» (/to-read/empfehlen), erreichbar über den Knopf in der Übersicht «Hören». */
export default function ToReadPage() {
  return <Page title={t('Weiterempfehlen')} subtitle={t('Empfiehl Serien, die du gehört hast, anderen Benutzern.')}><RecommendTab /></Page>
}
