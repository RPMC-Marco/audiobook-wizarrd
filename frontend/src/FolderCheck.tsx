import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, Eye, EyeOff, FileText, FolderInput, Loader2, PauseCircle, Undo2 } from 'lucide-react'
import { api, fmtDateTime, fmtNum, useData } from './api'
import { Button, Chip } from './ui'
import { t } from './i18n'

interface Proposal {
  book_id: number; title: string; author: string | null; lang: string; series: string | null; series_id: number | null
  from: string; to: string; problems: string[]; kind: 'name' | 'group'
}
interface MarkerFiles {
  book_id: number; title: string; author: string | null; lang: string; folder: string
  files: { from: string; to: string }[]; problems: string[]
}
interface Moved { id: number; book_id: number; title: string | null; lang: string | null; old_rel: string; new_rel: string; moved_at: string; abs_ok: number }
interface Job {
  running: boolean; done: number; total: number; current: string | null; failed: { book_id: number; title: string | null; error: string }[]; text: string | null
  waiting: string | null; paused: boolean
}
interface Overview {
  scheme_series: string; scheme_single: string; total: number; fits: number; ready_count: number; blocked_count: number
  kinds: { name: number; group: number }; ready: Proposal[]; blocked: Proposal[]; ignored: Proposal[]; ignored_count: number
  moved: Moved[]; job: Job; writable: boolean; files: MarkerFiles[]
}

type Show = 'name' | 'group' | 'blocked' | 'ignored' | 'moved' | 'files'
const BATCH = 25

function Path({ from, to }: { from: string; to: string }) {
  return (
    <p className="break-words text-muted">
      <span>{from}</span>
      <ArrowRight size={13} className="mx-1 inline align-[-2px]" aria-label={t('wird zu')} />
      <span className="text-text">{to || '–'}</span>
    </p>
  )
}

/** Ordnerstruktur prüfen: Bücher, die nicht nach dem eingestellten Schema liegen, mit Vorschlag alt → neu. */
export function FolderCheckPanel() {
  const { data, reload } = useData<Overview>('/folders/check')
  const [show, setShow] = useState<Show>('name')
  const [busy, setBusy] = useState<number | 'all' | 'every' | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const following = useRef(false)
  /** Der Sammelumzug läuft im Hintergrund: Stand alle zwei Sekunden abfragen, am Ende die Liste neu laden. */
  const follow = useCallback(async () => {
    if (following.current) return
    following.current = true
    try {
      for (;;) {
        await new Promise(r => setTimeout(r, 2000))
        const j = await api<Job>('/folders/check/job')
        setJob(j)
        if (!j.running) { setMsg(j.text); break }
      }
    } catch (e) { setMsg((e as Error).message) } finally {
      following.current = false; setJob(null); reload()
    }
  }, [reload])
  useEffect(() => {  // Seite während eines Laufs geöffnet
    if (!data?.job.running) return
    const tx = setTimeout(follow, 0)
    return () => clearTimeout(tx)
  }, [data, follow])
  if (!data) return <div className="skeleton h-32 rounded-xl" />
  const now = job ?? data.job
  const running = now.running
  const run = async (key: number | 'all' | 'every', path: string, body?: object, method = 'POST') => {
    setBusy(key); setMsg(null)
    try {
      const r = await api<{ text: string }>(path, { method, body: body ? JSON.stringify(body) : undefined })
      setMsg(r.text)
      if (key === 'all' || key === 'every') follow()
      else reload()
    } catch (e) { setMsg((e as Error).message) } finally { setBusy(null) }
  }
  const items = show === 'blocked' ? data.blocked : show === 'ignored' ? data.ignored : data.ready.filter(p => p.kind === show)
  const moveAll = () => {
    const ids = items.slice(0, BATCH).map(p => p.book_id)
    if (ids.length && confirm(t('{{v0}} Buchordner jetzt verschieben?', { v0: ids.length }))) run('all', '/folders/check/move', { book_ids: ids })
  }
  /** Alle Vorschläge dieser Art: die Automatik pausiert, bis der letzte Ordner liegt; Downloads, Ablage und Umwandlung kommen sich so nicht in die Quere. */
  const moveEvery = () => {
    const n = show === 'name' || show === 'group' ? data.kinds[show] : 0
    if (n && confirm(t('Die Automatik pausieren, laufende Aufgaben abwarten und dann alle {{v0}} Buchordner verschieben? Danach läuft die Automatik wieder wie vorher.', { v0: n })))
      run('every', '/folders/check/move-all', { kind: show })
  }
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <Chip active={show === 'name'} onClick={() => setShow('name')} count={data.kinds.name}>{t('Buchordner')}</Chip>
        <Chip active={show === 'group'} onClick={() => setShow('group')} count={data.kinds.group}>{t('Serie oder Autor')}</Chip>
        <Chip active={show === 'blocked'} onClick={() => setShow('blocked')} count={data.blocked_count}>{t('Mit Hindernis')}</Chip>
        <Chip active={show === 'ignored'} onClick={() => setShow('ignored')} count={data.ignored_count}>{t('Ignoriert')}</Chip>
        <Chip active={show === 'moved'} onClick={() => setShow('moved')} count={data.moved.length}>{t('Verschoben')}</Chip>
        {data.files.length > 0 && <Chip active={show === 'files'} onClick={() => setShow('files')} count={data.files.length}>{t('Dateinamen')}</Chip>}
        <span className="ml-auto text-sm text-muted">{t('Nach Schema: {{v0}} von {{v1}} Büchern', { v0: fmtNum(data.fits), v1: fmtNum(data.total) })}</span>
      </div>
      <p className="mt-2 text-sm text-muted">
        {show === 'name' && t('Nur der Ordner des Buchs heisst anders als nach dem Schema.')}
        {show === 'group' && t('Das Buch käme in einen anderen Ordner für Serie oder Autor. Das folgt den Angaben in ABW; bitte zuerst prüfen, ob die Serie stimmt.')}
        {show === 'blocked' && t('Diese Bücher lassen sich nicht mit einem Klick verschieben.')}
        {show === 'ignored' && t('Diese Vorschläge hast du ausgeblendet. Ändert sich das Ziel, etwa durch ein anderes Schema, erscheinen sie wieder.')}
        {show === 'moved' && t('Von ABW verschobene Buchordner. «Zurück» stellt den alten Ort wieder her.')}
        {show === 'files' && t('Dateien, die noch den Namen des Downloads tragen («abw-…»). Das Usenet-Programm benennt verschleierte Einzeldateien nach dem Auftrag. Umbenennen gibt ihnen den Buchtitel; Audiobookshelf behält das Buch mit Hörfortschritt und Kapiteln.')}
        {show !== 'moved' && show !== 'ignored' && show !== 'files' && ' ' + t('Verschieben benennt den Ordner im selben Laufwerk um: Audiobookshelf behält das Buch mit Hörfortschritt, Lesezeichen und Sammlungen, Hardlinks bleiben bestehen. Das Schema steht oben in dieser Karte.')}
      </p>
      {running
        ? (
          <p role="status" className="mt-2 flex items-center gap-2 text-sm">
            <Loader2 size={14} className="animate-spin" aria-hidden />
            {now.waiting
              ? t('Automatik pausiert, wartet auf: {{v0}}', { v0: now.waiting })
              : now.total === 0 && now.paused ? t('Automatik pausiert, plant den Umzug')
              : t('{{v0}} von {{v1}} verschoben', { v0: now.done + now.failed.length, v1: now.total })}
            {!now.waiting && now.current && <span className="truncate text-muted">· {now.current}</span>}
          </p>
        )
        : msg && <p role="status" className="mt-2 text-sm">{msg}</p>}
      {!data.writable && <p className="mt-2 text-sm text-muted">{t('Verschieben braucht den Schalter «ABW darf Bücher in die Bibliothek legen» unter Ankunftsprüfung und Ablage.')}</p>}
      {data.writable && show !== 'moved' && show !== 'blocked' && show !== 'ignored' && show !== 'files' && items.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button disabled={busy !== null || running} onClick={moveAll}>
            {busy === 'all' || running ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <FolderInput size={14} aria-hidden />}
            {t('Die ersten {{v0}} verschieben', { v0: Math.min(BATCH, items.length) })}
          </Button>
          {(show === 'name' || show === 'group') && data.kinds[show] > 0 && (
            <Button disabled={busy !== null || running} onClick={moveEvery}
              title={t('Pausiert Suche, Ablage, Umwandlung und die übrigen Schalter der Automatik, bis alle Ordner verschoben sind')}>
              {busy === 'every' ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <PauseCircle size={14} aria-hidden />}
              {t('Automatik pausieren und alle {{v0}} verschieben', { v0: data.kinds[show] })}
            </Button>
          )}
        </div>
      )}
      {show === 'files' ? (
        data.files.length === 0
          ? <p className="mt-3 text-sm text-muted">{t('Keine Bücher in dieser Liste.')}</p>
          : (
            <ul className="mt-3 divide-y divide-line text-sm">
              {data.files.map(f => (
                <li key={f.book_id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:gap-3">
                  <div className="min-w-0 sm:flex-1">
                    <span className="font-medium">{f.title}</span>
                    {f.author && <span className="text-muted"> · {f.author}</span>}
                    <span className="text-muted"> · {f.lang.toUpperCase()}</span>
                    <p className="break-words text-muted">{f.folder}</p>
                    {f.files.map(x => <Path key={x.from} from={x.from} to={x.to} />)}
                    {f.problems.length > 0 && <p className="text-bad">{f.problems.join(' · ')}</p>}
                  </div>
                  {data.writable && f.problems.length === 0 && (
                    <Button variant="ghost" disabled={busy !== null || running} onClick={() => run(f.book_id, `/folders/check/rename/${f.book_id}`)}>
                      {busy === f.book_id ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <FileText size={14} aria-hidden />}{t('Umbenennen')}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )
      ) : show === 'moved' ? (
        data.moved.length === 0
          ? <p className="mt-3 text-sm text-muted">{t('Keine Bücher in dieser Liste.')}</p>
          : (
            <ul className="mt-3 divide-y divide-line text-sm">
              {data.moved.map(m => (
                <li key={m.id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:gap-3">
                  <div className="min-w-0 sm:flex-1">
                    <span className="font-medium">{m.title ?? m.new_rel}</span>
                    <span className="text-muted"> · {fmtDateTime(m.moved_at)}{!m.abs_ok && ' · ' + t('Audiobookshelf hatte den Ort noch nicht gemeldet')}</span>
                    <Path from={m.old_rel} to={m.new_rel} />
                  </div>
                  <Button variant="ghost" disabled={busy !== null || running} onClick={() => run(m.id, `/folders/check/undo/${m.id}`)}>
                    {busy === m.id ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Undo2 size={14} aria-hidden />}{t('Zurück')}
                  </Button>
                </li>
              ))}
            </ul>
          )
      ) : items.length === 0
        ? <p className="mt-3 text-sm text-muted">{t('Keine Bücher in dieser Liste.')}</p>
        : (
          <ul className="mt-3 divide-y divide-line text-sm">
            {items.map(p => (
              <li key={p.book_id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:gap-3">
                <div className="min-w-0 sm:flex-1">
                  {p.series_id ? <Link to={`/serie/${p.series_id}`} className="font-medium hover:underline">{p.title}</Link> : <span className="font-medium">{p.title}</span>}
                  {p.author && <span className="text-muted"> · {p.author}</span>}
                  <span className="text-muted"> · {p.lang.toUpperCase()}</span>
                  <Path from={p.from} to={p.to} />
                  {p.problems.length > 0 && <p className="text-bad">{p.problems.join(' · ')}</p>}
                </div>
                <div className="flex flex-wrap gap-2">
                  {show === 'ignored'
                    ? (
                      <Button variant="ghost" disabled={busy !== null || running} onClick={() => run(p.book_id, `/folders/check/ignore/${p.book_id}`, undefined, 'DELETE')}>
                        {busy === p.book_id ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Eye size={14} aria-hidden />}{t('Wieder anzeigen')}
                      </Button>
                    )
                    : (
                      <>
                        {p.problems.length === 0 && (
                          <Button variant="ghost" disabled={busy !== null || running} onClick={() => run(p.book_id, '/folders/check/move', { book_ids: [p.book_id] })}>
                            {busy === p.book_id ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <FolderInput size={14} aria-hidden />}{t('Verschieben')}
                          </Button>
                        )}
                        {p.to && (
                          <Button variant="ghost" disabled={busy !== null || running} onClick={() => run(p.book_id, `/folders/check/ignore/${p.book_id}`)} title={t('Diesen Vorschlag nicht mehr anzeigen')}>
                            <EyeOff size={14} aria-hidden />{t('Ignorieren')}
                          </Button>
                        )}
                      </>
                    )}
                </div>
              </li>
            ))}
          </ul>
        )}
    </div>
  )
}
