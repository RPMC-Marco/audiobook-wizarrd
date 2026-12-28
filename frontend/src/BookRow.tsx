import { useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useSearchParams } from 'react-router-dom'
import { BookCheck, BookX, CalendarClock, Check, ChevronDown, ChevronUp, CircleCheck, ExternalLink, Eye, EyeOff, FileAudio, Loader2, Mic, Play, Search, Star, WandSparkles, Trash2 } from 'lucide-react'
import { PinRow } from './player/offline'
import { api, fmtDate, fmtRuntime, useData, type Book, type CanMark, type Lang } from './api'
import { Badge, Cover, ask, rowBtn, tell } from './ui'
import { EbookControl } from './EbookControl'
import { VersionDialog } from './Versions'
import { audibleUrl, useAdmin, useFeature } from './session'
import { StarText, Stars } from './Stars'
import { ToReadButton } from './ToRead'
import { AudibleStars } from './SeriesCard'
import { GoalButton } from './Goals'
import { locale, t } from './i18n'
import { play, usePlayer } from './player/store'
import { openPlayer } from './player/host'
import { Sheet } from './player/ui'

export const SEARCHABLE = ['missing', 'searching', 'failed']
const IGNORABLE = [...SEARCHABLE, 'upcoming', 'ignored']
const DL_TEXT: Record<string, string> = {
  arrived: t('Heruntergeladen, die Ankunftsprüfung läuft gleich.'),
  verified: t('Prüfung bestanden, bereit für die Ablage.'),
  review: t('Prüfung mit Hinweisen, bitte ansehen.'),
  imported: t('Abgelegt, wartet auf Audiobookshelf.'),
}


const started = (b: Book) => !b.finished && (b.progress ?? 0) > 0.01
const percent = (b: Book) => Math.round((b.progress ?? 0) * 100)

async function convertBook(b: Book) {
  const p = await api<{ files: number; bytes: number; target: string; problems: string[] }>(`/books/${b.id}/convert`)
  if (p.problems.length) { await tell(t('Umwandlung nicht möglich: {{v0}}', { v0: p.problems.join('; ') })); return }
  if (!await ask(t('«{{v0}}» umwandeln?\n\n{{v1}} Dateien ({{v2}} MB) werden zu «{{v3}}» zusammengefasst. Die M4B wird gegen die Originale geprüft; erst danach gehen die Originale in den Papierkorb.', { v0: b.title, v1: p.files, v2: Math.round(p.bytes / 1e6), v3: p.target }), t('Umwandeln'))) return
  await api(`/books/${b.id}/convert`, { method: 'POST' })
  await tell(t('Die Umwandlung läuft im Hintergrund. Den Fortschritt siehst du unter Verwaltung › Bestand pflegen, «MP3 zu M4B umwandeln».'))
}

/** Sterne am Band: eigene zum Ändern, sobald gehört; die der anderen bei mehreren zusammengefasst
 * (Schnitt und Anzahl) und ausklappbar. */
function BookRating({ b, onChange }: { b: Book; onChange: () => void }) {
  const [open, setOpen] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const others = b.rating?.others ?? []
  const ratings = useFeature('ratings')
  if (!ratings || (!b.finished && !others.length)) return null
  const rate = async (stars: number) => {
    setErr(null)
    try { await api(`/ratings/book/${b.id}`, { method: 'POST', body: JSON.stringify({ stars }) }); onChange() } catch (e) { setErr((e as Error).message) }
  }
  const avg = others.length ? others.reduce((a, o) => a + o.stars, 0) / others.length : 0
  return (
    <div className="flex flex-col gap-0.5 text-xs text-muted">
      {b.finished && (
        <div className="flex flex-wrap items-center gap-x-2">
          <span>{t('Deine Bewertung')}</span>
          <Stars small value={b.rating?.mine} onPick={rate} label={t('{{v0}} bewerten', { v0: b.title })} />
          {b.rating?.skipped && <span className="text-faint">{t('(nicht bewertet)')}</span>}
        </div>
      )}
      {others.length === 1 && <p>{others[0].name}: <StarText n={others[0].stars} /></p>}
      {others.length > 1 && (
        <>
          <button type="button" onClick={() => setOpen(o => !o)} aria-expanded={open}
            className="inline-flex min-h-8 items-center gap-1 self-start hover:text-text">
            {open ? <ChevronUp size={13} aria-hidden /> : <ChevronDown size={13} aria-hidden />}
            {t('Andere:')}{' '}<StarText n={avg} /> <span className="tabular">{avg.toLocaleString(locale(), { maximumFractionDigits: 1 })}</span> {t('aus')}{' '}{others.length}
          </button>
          {open && (
            <ul className="ml-4 flex flex-col gap-0.5">
              {others.map(o => <li key={o.name}>{o.name}: <StarText n={o.stars} /></li>)}
            </ul>
          )}
        </>
      )}
      {err && <p style={{ color: 'var(--bad)' }}>{err}</p>}
    </div>
  )
}

interface Props {
  b: Book; absUrl: string; lang: Lang; canMark?: CanMark; onSearch: (id: number) => void; onChange: () => void
  /** Kurzer Titel ohne das, was sich in jeder Zeile wiederholt */
  title?: string
  /** Zeile wie «Hinzugefügt von …», nur bei Einzelbüchern */
  note?: string
  /** «Auf die Liste» am Band, wenn die Fassung keine einzeln nummerierten Bände hat */
  ownToRead?: boolean
  /** Sprecher in der Zeile zeigen */
  showNarrator?: boolean
  /** Knopf «Ignorieren» in der Zeile (Verwaltung); auf schmalen Bildschirmen fehlt der Platz, dort steht er nur im Blatt */
  quickIgnore?: boolean
  /** Lesung eines fehlenden Bandes am Band wählbar (nicht bei Hörspielen und fest gebundenen Fassungen) */
  pickReading?: boolean
  index?: number
}

const setIgnored = (b: Book) => api(`/books/${b.id}/ignore`, { method: 'POST', body: JSON.stringify({ ignored: b.state !== 'ignored' }) })

/** Suche für Benutzer ohne Verwaltung: startet die automatische Suche und verfolgt sie. */
function useAutoSearch(id: number) {
  const [on, setOn] = useState(false)
  const st = useData<{ running: boolean; result: string | null; text: string }>(on ? `/books/${id}/autosearch` : null, 2000).data
  const start = async () => {
    try { await api(`/books/${id}/autosearch`, { method: 'POST' }); setOn(true) } catch (e) { await tell((e as Error).message) }
  }
  return { start, busy: on && (!st || st.running), text: on && st && !st.running ? st.text : null }
}

/** Kleines Buchsymbol: grün mit Häkchen = EPUB da, rot mit Kreuz = es fehlt. Nur bei Bänden im Bestand; «Gibt es nicht» zeigt nichts. */
function EbookMark({ b }: { b: Book }) {
  if (b.state !== 'owned' || (!b.epub && b.no_ebook)) return null
  if (!b.epub && b.ebook?.state === 'loading') return <Loader2 size={14} role="img" aria-label={t('EPUB lädt')} className="shrink-0 animate-spin" />
  const text = b.epub ? t('EPUB vorhanden') : t('EPUB fehlt')
  const Icon = b.epub ? BookCheck : BookX
  return <span title={text} className="shrink-0"><Icon size={15} role="img" aria-label={text} style={{ color: b.epub ? 'var(--ok)' : 'var(--bad)' }} /></span>
}

/** Ein Band als schlanke Zeile; auch auf der Seite «Autor – Einzelbücher». Ein Tipp öffnet das Blatt mit allem Übrigen. */
export function BookRow(p: Props) {
  const { b, onSearch } = p
  const title = p.title ?? b.title
  // ?buch=… (etwa aus «Metadaten-Lücken»): das Blatt dieses Buchs ist gleich offen
  const [params, setParams] = useSearchParams()
  const asked = params.get('buch') === String(b.id)
  const [open, setOpen] = useState(asked)
  const close = () => {
    setOpen(false)
    if (asked) setParams(v => { v.delete('buch'); return v }, { replace: true })
  }
  const listen = useFeature('listen')
  const admin = useAdmin()
  const auto = useAutoSearch(b.id)
  const [ignoring, setIgnoring] = useState(false)
  const ignore = async () => {
    setIgnoring(true)
    try { await setIgnored(b); p.onChange() } catch (e) { await tell((e as Error).message) } finally { setIgnoring(false) }
  }
  const { state: st } = usePlayer()
  const mine = st.bookId === b.id
  const owned = b.state === 'owned'
  const playable = owned && !!b.abs_item_id && listen
  const loads = b.download && ['queued', 'downloading'].includes(b.download.state)
  const round = 'grid h-11 w-11 shrink-0 place-items-center rounded-full transition active:scale-95'
  return (
    <li className="row-in border-b border-line last:border-b-0 [contain-intrinsic-size:88px] [content-visibility:auto]" style={{ animationDelay: `${Math.min(p.index ?? 0, 10) * 35}ms` }}>
      <div className="flex items-center gap-2">
        <button type="button" onClick={() => setOpen(true)} aria-label={b.sequence ? t('Band {{v0}}: {{v1}}, Details', { v0: b.sequence, v1: title }) : t('{{v0}}, Details', { v0: title })}
          className="flex min-w-0 flex-1 items-center gap-3 py-2.5 text-left">
          {b.sequence && <span className="tabular w-7 shrink-0 text-center font-[family-name:var(--font-display)] text-lg font-bold text-faint" style={b.sequence.length > 3 ? { fontSize: '.8125rem' } : undefined}>{b.sequence}</span>}
          <Cover src={b.cover} alt="" className={`h-16 w-16 shrink-0 rounded-[10px] ${owned ? '' : b.state === 'ignored' ? 'opacity-40 saturate-0' : 'opacity-65 saturate-50'}`} />
          <span className="min-w-0 flex-1">
            <span className="line-clamp-2 font-semibold leading-snug">{title}</span>
            <span className="tabular mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[0.8125rem] text-muted">
              {!owned && b.state !== 'upcoming' && <Badge status={b.state} />}
              {b.state === 'upcoming'
                ? <span style={{ color: 'var(--info)' }}>{b.release_date ? t('Erscheint {{v0}}', { v0: fmtDate(b.release_date) }) : t('Angekündigt, Termin offen')}</span>
                : b.runtime_min ? <span>{fmtRuntime(b.runtime_min)}</span> : null}
              {b.audible && <span className="inline-flex items-center gap-1"><Star size={12} aria-hidden fill="var(--warn)" style={{ color: 'var(--warn)' }} /><span aria-label={t('{{v0}} von 5 Sternen', { v0: b.audible.avg.toLocaleString(locale()) })}>{b.audible.avg.toLocaleString(locale(), { minimumFractionDigits: 1, maximumFractionDigits: 1 })}</span></span>}
              <EbookMark b={b} />
              {b.finished && <span className="inline-flex items-center gap-1" style={{ color: 'var(--ok)' }}><Check size={13} aria-hidden />{t('Gehört')}</span>}
              {started(b) && <span className="text-accent">{percent(b)} {t('% gehört')}</span>}
            </span>
            {p.showNarrator && b.narrator && <span className="block truncate text-[0.8125rem] text-muted">{t('gelesen von {{v0}}', { v0: b.narrator })}</span>}
            {p.note && <span className="block truncate text-xs text-faint">{p.note}</span>}
            {started(b) && <span className="mt-1.5 block h-1 overflow-hidden rounded-full bg-surface-2"><span className="block h-full rounded-full bg-accent" style={{ width: `${percent(b)}%` }} /></span>}
            {loads && <span className="mt-1.5 block h-1 overflow-hidden rounded-full bg-surface-2"><span className="block h-full rounded-full transition-[width] duration-500" style={{ width: `${Math.round((b.download!.progress ?? 0) * 100)}%`, background: 'var(--load)' }} /></span>}
          </span>
        </button>
        {p.quickIgnore && admin && IGNORABLE.includes(b.state) && !b.download && (
          <button type="button" onClick={ignore} disabled={ignoring} title={b.state === 'ignored' ? t('Nicht mehr ignorieren') : t('Ignorieren')}
            aria-label={b.state === 'ignored' ? t('{{v0}} nicht mehr ignorieren', { v0: title }) : t('{{v0}} ignorieren', { v0: title })} className={`${round} hidden! text-muted hover:bg-surface-2 hover:text-text sm:grid!`}>
            {b.state === 'ignored' ? <Eye size={18} aria-hidden /> : <EyeOff size={18} aria-hidden />}
          </button>
        )}
        {playable ? (
          <button type="button" onClick={() => { if (!mine) play(b.id); openPlayer() }} className={`${round} ${mine ? 'bg-text text-bg' : 'bg-surface-2 hover:text-accent'}`}
            aria-label={mine ? t('Player öffnen') : b.finished ? t('{{v0}} nochmals hören', { v0: title }) : started(b) ? t('{{v0}} weiterhören', { v0: title }) : t('{{v0}} abspielen', { v0: title })}>
            {mine && st.playing ? <span className="eq flex h-4 items-end gap-0.5" aria-hidden>{[0, .2, .4].map(d => <i key={d} className="h-full w-1 rounded-sm bg-current" style={{ animationDelay: `${d}s` }} />)}</span>
              : <Play size={17} fill="currentColor" aria-hidden className="translate-x-px" />}
          </button>
        ) : SEARCHABLE.includes(b.state) ? (
          <button type="button" onClick={() => admin ? onSearch(b.id) : auto.start()} disabled={auto.busy} aria-label={t('{{v0}} suchen', { v0: title })}
            title={admin ? t('Suchen') : t('Sucht in allen Quellen und lädt einen sicheren Treffer sofort')} className={`${round} bg-surface-2 hover:text-accent`} style={{ color: 'var(--warn)' }}>
            {auto.busy ? <Loader2 size={18} aria-hidden className="animate-spin" /> : <Search size={18} aria-hidden />}
          </button>
        ) : b.state === 'upcoming' ? <span className={round} style={{ color: 'var(--info)' }}><CalendarClock size={19} aria-hidden /></span> : null}
      </div>
      {auto.text && !b.download && <p role="status" className="pb-2.5 text-xs text-muted">{auto.text}</p>}
      {/* Ausserhalb der Zeile: content-visibility und Einblendung würden das Blatt sonst in ihr festhalten */}
      {open && createPortal(<BookSheet {...p} title={title} auto={auto} onClose={close} />, document.body)}
    </li>
  )
}

/** Alles zu einem Band: hören, markieren, bewerten, E-Book, Sprecher, umwandeln, ignorieren. */
function BookSheet({ b, absUrl, lang, canMark, onSearch, onChange, title, note, ownToRead, pickReading, auto, onClose }: Props & { title: string; auto: ReturnType<typeof useAutoSearch>; onClose: () => void }) {
  const admin = useAdmin()
  const listen = useFeature('listen')
  const [busy, setBusy] = useState(false)
  const [fix, setFix] = useState(false)
  const owned = b.state === 'owned'
  const choose = !!pickReading && admin && !!b.asin && !b.download && ['missing', 'upcoming', 'failed', 'searching'].includes(b.state)
  const link = b.abs_item_id && absUrl ? `${absUrl}/item/${b.abs_item_id}` : b.asin ? audibleUrl(lang, b.asin) : b.source?.url ?? null
  const where = b.abs_item_id ? t('In Audiobookshelf öffnen') : b.asin || !b.source ? t('Bei Audible ansehen') : t('Bei {{v0}} ansehen', { v0: b.source.name })
  const run = async (call: () => Promise<unknown>) => {
    setBusy(true)
    try { await call(); onChange() } catch (e) { await tell((e as Error).message) } finally { setBusy(false) }
  }
  // Wird nach Audiobookshelf übertragen; wer dort keine Sitzung hat, bekommt den Hinweis, sich neu anzumelden
  const mark = async () => {
    if (!canMark?.can) { await tell(canMark?.why ?? t('Markieren geht für dein Konto nicht.')); return }
    if (b.finished && !await ask(t('«{{v0}}» wieder als nicht gehört markieren? In Audiobookshelf steht das Buch dann wieder an der Stelle, an der du vor dem Markieren warst, sonst am Anfang.', { v0: b.title }), t('Nicht gehört'))) return
    await run(() => api(`/books/${b.id}/listened`, { method: 'POST', body: JSON.stringify({ finished: !b.finished }) }))
  }
  const remove = async () => {
    if (!await ask(t('«{{v0}}» aus ABW entfernen? Es wird nicht mehr gesucht. Du kannst es jederzeit wieder hinzufügen.', { v0: b.title }), t('Entfernen'))) return
    await run(async () => { await api(`/books/${b.id}`, { method: 'DELETE' }); onClose() })
  }
  const sub = 'block text-[0.8125rem] text-muted'
  return (
    <Sheet wide title={b.sequence ? t('Band {{v0}}', { v0: b.sequence }) : note !== undefined ? t('Einzelbuch') : t('Ohne Bandnummer')} onClose={onClose}>
      <div className="flex items-center gap-4">
        <Cover src={b.cover} alt={b.title} className={`w-28 shrink-0 rounded-xl ${owned ? '' : 'opacity-75 saturate-50'}`} />
        <div className="min-w-0 flex-1">
          <h3 className="text-xl font-bold leading-tight">{title}</h3>
          <p className="tabular mt-1.5 text-sm text-muted">{b.state === 'upcoming' ? (b.release_date ? t('Erscheint {{v0}}', { v0: fmtDate(b.release_date) }) : t('Angekündigt, Termin offen')) : fmtRuntime(b.runtime_min)}</p>
          {b.audible && <p className="text-sm text-muted"><AudibleStars a={b.audible} /></p>}
          {(!owned || b.finished) && <div className="mt-2 flex flex-wrap gap-1.5">{!owned && <Badge status={b.state} />}{b.finished && <span className="inline-flex items-center gap-1 text-sm" style={{ color: 'var(--ok)' }}><Check size={14} aria-hidden />{t('Gehört')}</span>}</div>}
        </div>
      </div>
      {b.full_title !== title && <p className="mt-3 text-[0.8125rem] text-muted">{b.full_title}</p>}
      {b.also?.length > 0 && (
        <p className="mt-1 text-xs text-faint" title={b.also.map(o => o.title).join('\n')}>
          {b.also.some(o => o.owned) && owned
            ? t('{{v0}} Ausgaben im Bestand', { v0: b.also.filter(o => o.owned).length + 1 })
            : b.also.length === 1 ? t('Weitere Ausgabe: {{v0}}', { v0: b.also[0].title }) : t('{{v0}} weitere Ausgaben', { v0: b.also.length })}
        </p>
      )}
      {b.source && !owned && (
        <p className="mt-1 text-xs text-faint">
          {t('Nicht bei Audible, gefunden bei {{v0}}', { v0: b.source.name })}
          {b.source.date ? (b.source.out ? t(' · Buch erschienen {{v0}}', { v0: fmtDate(b.source.date) }) : t(' · Buch erscheint {{v0}}', { v0: fmtDate(b.source.date) })) : ''}
        </p>
      )}
      {note && <p className="mt-1 text-xs text-faint">{note}</p>}
      {b.download && (
        <div className="mt-3 text-sm text-muted" title={b.download.release_title}>
          {!['queued', 'downloading'].includes(b.download.state)
            ? <p>{DL_TEXT[b.download.state] ?? t('In Arbeit.')} {admin && <Link to="/pruefen" className="text-accent underline-offset-4 hover:underline">{t('Zum Tab «Prüfen»')}</Link>}</p>
            : <p className="tabular">{t('Lädt herunter')}: {Math.round((b.download.progress ?? 0) * 100)} %</p>}
        </div>
      )}
      {owned && b.abs_item_id && listen && (
        <button type="button" onClick={() => { play(b.id); onClose(); openPlayer() }} className="mt-4 flex h-13 w-full items-center justify-center gap-2.5 rounded-full bg-accent-strong font-semibold text-on-accent transition active:scale-[.98]">
          <Play size={18} fill="currentColor" aria-hidden />{b.finished ? t('Nochmals hören') : started(b) ? t('Weiterhören') : t('Anhören')}
        </button>
      )}
      {SEARCHABLE.includes(b.state) && (
        <button type="button" disabled={auto.busy} onClick={() => { if (admin) { onClose(); onSearch(b.id) } else auto.start() }}
          className="mt-4 flex h-13 w-full items-center justify-center gap-2.5 rounded-full bg-accent-strong font-semibold text-on-accent transition active:scale-[.98] disabled:opacity-60">
          {auto.busy ? <Loader2 size={18} aria-hidden className="animate-spin" /> : admin ? <Search size={18} aria-hidden /> : <WandSparkles size={18} aria-hidden />}
          {auto.busy ? t('Sucht…') : admin ? t('Suchen') : t('Automatisch suchen')}
        </button>
      )}
      <div className="mt-3"><BookRating b={b} onChange={onChange} /></div>
      <div className="mt-1">
        {owned && b.abs_item_id && canMark && (
          <button type="button" onClick={mark} disabled={busy} className={rowBtn} title={b.finished ? t('Markierung zurücknehmen, auch in Audiobookshelf') : t('Als gehört markieren, auch in Audiobookshelf')}>
            <CircleCheck size={20} aria-hidden style={b.finished ? { color: 'var(--ok)' } : undefined} />{b.finished ? t('Gehört, zurücknehmen') : t('Als gehört markieren')}
          </button>
        )}
        {(!b.sequence || ownToRead) && !b.finished && <ToReadButton kind="book" id={b.id} title={b.title} look="row" />}
        {owned && !b.finished && <GoalButton kind="book" id={b.id} title={b.title} look="row" />}
        {(b.epub || owned && (admin || b.no_ebook)) && (
          <div className="flex min-h-13 items-center gap-3.5 border-b border-line py-2.5 last:border-b-0">
            {b.epub ? <BookCheck size={20} aria-hidden className="shrink-0" style={{ color: 'var(--ok)' }} /> : <BookX size={20} aria-hidden className="shrink-0" style={{ color: b.no_ebook ? 'var(--faint)' : 'var(--bad)' }} />}
            <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5"><span className="mr-1 text-[0.9375rem]">{t('E-Book')}</span><EbookControl b={b} onChange={onChange} /></div>
          </div>
        )}
        {b.narrator && (admin && owned && b.abs_item_id || choose ? (
          <button type="button" onClick={() => setFix(true)} className={rowBtn}>
            <Mic size={20} aria-hidden className="shrink-0" /><span className="min-w-0"><span className="line-clamp-2">{b.narrator}</span><span className={sub}>{choose ? t('Andere Lesung wählen') : t('Sprecher korrigieren')}</span></span>
          </button>
        ) : <p className={`${rowBtn} hover:text-text!`}><Mic size={20} aria-hidden className="shrink-0" /><span className="line-clamp-2 min-w-0">{b.narrator}</span></p>)}
        {!b.narrator && admin && owned && b.abs_item_id && (
          <button type="button" onClick={() => setFix(true)} className={rowBtn}><Mic size={20} aria-hidden />{t('Sprecher korrigieren')}</button>
        )}
        {admin && owned && (b.num_files ?? 0) > 1 && (
          <button type="button" onClick={() => convertBook(b).catch(e => tell((e as Error).message))} className={rowBtn}>
            <FileAudio size={20} aria-hidden /><span>{t('In M4B umwandeln')}<span className={sub}>{t('Jetzt {{v0}} einzelne Dateien', { v0: b.num_files })}</span></span>
          </button>
        )}
        {admin && IGNORABLE.includes(b.state) && !b.download && (
          <button type="button" disabled={busy} className={rowBtn} onClick={() => run(() => setIgnored(b))}>
            {b.state === 'ignored' ? <Eye size={20} aria-hidden className="shrink-0" /> : <EyeOff size={20} aria-hidden className="shrink-0" />}
            <span>{b.state === 'ignored' ? t('Nicht mehr ignorieren') : t('Ignorieren')}<span className={sub}>{b.state === 'ignored' ? t('Zählt wieder als fehlend und wird gesucht') : t('Zählt nicht mehr als fehlend und wird nicht gesucht, z. B. für Zwischenbände oder Ableger')}</span></span>
          </button>
        )}
        {owned && b.abs_item_id && listen && <PinRow bookId={b.id} className={rowBtn} />}
        {admin && note !== undefined && !owned && !b.download && (
          <button type="button" disabled={busy} className={rowBtn} style={{ color: 'var(--bad)' }} onClick={remove}>
            <Trash2 size={20} aria-hidden className="shrink-0" /><span>{t('Aus ABW entfernen')}<span className={sub}>{t('Wird nicht mehr gesucht und verschwindet aus der Bibliothek')}</span></span>
          </button>
        )}
        {link && <a href={link} target="_blank" rel="noreferrer" className={rowBtn}><ExternalLink size={20} aria-hidden />{where}</a>}
      </div>
      {fix && <VersionDialog bookId={b.id} onClose={() => setFix(false)} onDone={async m => { onChange(); await tell(m) }} />}
    </Sheet>
  )
}
