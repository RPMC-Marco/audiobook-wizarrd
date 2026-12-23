import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AlertTriangle, Check, Loader2, Pin, X } from 'lucide-react'
import { api, fmtRuntime, useData } from './api'
import { Button, ErrorBox } from './ui'
import { t } from './i18n'

interface Version { asin: string; title: string; narrator: string; runtime_min: number | null; abridged: boolean; diff_min?: number; fits?: boolean }
interface BookVersions { book_id: number; title: string; narrator: string | null; owned: boolean; runtime_min: number | null; current: string | null; versions: Version[] }
interface Volume { book_id: number; sequence: string | null; title: string; owned: boolean; narrator: string | null; current: string | null; picked: boolean; odd: boolean; versions: Version[] }
interface Overview {
  rule: { narrator: string | null; locked: string | null; options: string[]; majority: { name: string; count: number; total: number } | null }
  volumes: Volume[]
}

const post = (path: string, body: object) => api<{ text: string }>(path, { method: 'POST', body: JSON.stringify(body) })
const chip = (on: boolean) => `inline-flex min-h-11 items-center gap-1.5 rounded-lg border px-3 text-left text-sm disabled:opacity-60 ${on ? 'border-accent bg-surface-2 font-semibold' : 'border-line hover:border-accent'}`
const span = (min: number) => min < 60 ? t('{{v0}} min', { v0: min }) : fmtRuntime(min)
/** Hörbücher mit vielen Sprechern kurz halten */
const who = (n: string) => { const l = n.split(', '); return l.length > 2 ? t('{{v0}} und {{v1}} weitere', { v0: l[0], v1: l.length - 1 }) : l.join(', ') }

/** «Sprecher korrigieren»: Ausgabe wählen, die wirklich im Ordner liegt. Beim fehlenden Band: Lesung, die ABW suchen soll. */
export function VersionDialog({ bookId, initial, onClose, onDone }: { bookId: number; initial?: string; onClose: () => void; onDone: (msg: string) => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const { data, error, reload } = useData<BookVersions>(`/books/${bookId}/versions`)
  const [picked, setPick] = useState<string | null>(initial ?? null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  // Vorauswahl: was von aussen angetippt wurde, sonst die einzige zur Spielzeit passende Ausgabe, sonst die geführte
  const fit = data?.versions.filter(v => v.fits) ?? []
  const pick = picked ?? (fit.length === 1 ? fit[0].asin : data?.current) ?? null
  const save = async () => {
    if (!pick) return
    setBusy(true); setErr(null)
    try { onDone((await post(`/books/${bookId}/versions`, { asin: pick })).text); onClose() }
    catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return createPortal(
    <dialog ref={ref} onClose={onClose} onClick={e => e.target === ref.current && !busy && onClose()} aria-labelledby="versions-title"
      className="anim-sheet mx-0 mb-0 mt-auto max-h-[92dvh] w-full max-w-none overflow-y-auto rounded-t-2xl border border-line bg-bg p-0 text-text shadow-2xl backdrop:bg-black/70 sm:m-auto sm:w-[min(640px,calc(100vw-24px))] sm:rounded-2xl">
      <div className="flex flex-col gap-4 p-4 sm:p-5">
        <header className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <h2 id="versions-title" className="text-lg font-semibold">{data && !data.owned ? t('Lesung wählen') : t('Sprecher korrigieren')}</h2>
            {data && <p className="text-sm text-muted">{data.title}{data.owned && data.runtime_min ? ` · ${t('Dateien: {{v0}}', { v0: fmtRuntime(data.runtime_min) })}` : ''}</p>}
          </div>
          <button type="button" onClick={onClose} aria-label={t('Schliessen')} className="grid h-11 w-11 shrink-0 place-items-center rounded-lg text-muted hover:bg-surface-2 hover:text-text"><X size={18} aria-hidden /></button>
        </header>
        {data && <p className="text-sm text-muted">{data.owned ? t('Wähle die Ausgabe, die wirklich im Ordner liegt. Die Länge hilft dabei: ABW vergleicht sie mit der Spielzeit der Dateien.')
          : t('Diese Lesung sucht ABW für den fehlenden Band.')}</p>}
        {error && !data && <ErrorBox message={error} onRetry={reload} />}
        {!data && !error && <div className="skeleton h-32 rounded-xl" />}
        {data?.versions.length === 0 && <p className="text-sm">{t('Audible führt zu diesem Buch keine Ausgabe mit bekanntem Sprecher.')}</p>}
        {data && data.versions.length > 0 && (
          <div role="radiogroup" aria-label={t('Ausgabe')} className="flex flex-col gap-2">
            {data.versions.map(v => (
              <button key={v.asin} type="button" role="radio" aria-checked={pick === v.asin} onClick={() => setPick(v.asin)}
                className={`flex min-h-11 flex-col gap-0.5 rounded-xl border px-4 py-3 text-left ${pick === v.asin ? 'border-accent bg-surface-2' : 'border-line bg-surface hover:border-accent'}`}>
                <span className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="font-semibold">{who(v.narrator)}</span>
                  {v.fits !== undefined && <span className="text-xs font-medium" style={{ color: v.fits ? 'var(--ok)' : 'var(--warn)' }}>
                    {v.fits ? t('passt zu den Dateien') : t('Länge weicht {{v0}} ab', { v0: span(Math.abs(v.diff_min ?? 0)) })}</span>}
                </span>
                <span className="text-xs text-muted">{[v.title, v.runtime_min && fmtRuntime(v.runtime_min), v.abridged && t('gekürzt'), v.asin === data.current && t('heute geführt')].filter(Boolean).join(' · ')}</span>
              </button>
            ))}
          </div>
        )}
        {data?.owned && <ul className="list-disc space-y-1 pl-5 text-sm text-muted">
          <li>{t('Titel, Sprecher, Audible-Nummer und Cover kommen von der gewählten Ausgabe.')}</li>
          <li>{t('Der Ordner bekommt den neuen Namen nach deinen Ablage-Regeln, wenn er bisher danach benannt war.')}</li>
          <li>{t('Die Tondateien und dein Hörstand bleiben, wie sie sind.')}</li>
        </ul>}
        {err && <ErrorBox message={err} plain />}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose} disabled={busy}>{t('Abbrechen')}</Button>
          <Button variant="primary" onClick={save} disabled={busy || !pick || pick === data?.current && data.versions.find(v => v.asin === pick)?.narrator === data.narrator}>
            {busy && <Loader2 size={15} className="animate-spin" aria-hidden />}{data && !data.owned ? t('Diese Lesung suchen') : t('Ausgabe übernehmen')}
          </Button>
        </div>
      </div>
    </dialog>, document.body)
}

/** Lesung je Band und der bevorzugte Sprecher für fehlende Bände. */
export function VersionPanel({ seriesId, editionId, onChange }: { seriesId: number; editionId: number; onChange: () => void }) {
  const path = `/series/${seriesId}/versions/${editionId}`
  const { data, error, reload } = useData<Overview>(path)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [fix, setFix] = useState<{ book: number; asin: string } | null>(null)
  if (error && !data) return <ErrorBox message={error} onRetry={reload} />
  if (!data) return <div className="skeleton mb-4 h-48 rounded-xl" aria-label={t('Fragt Audible nach den Lesungen')} />
  const run = async (call: () => Promise<{ text: string }>) => {
    setBusy(true); setMsg(null)
    try { setMsg((await call()).text); reload(); onChange() } catch (e) { setMsg((e as Error).message) } finally { setBusy(false) }
  }
  const { rule } = data
  const several = data.volumes.filter(v => v.versions.length > 1 || v.odd)
  return (
    <div className="mb-4 rounded-xl border border-line bg-surface p-4">
      <h3 className="font-semibold">{t('Bevorzugter Sprecher')}</h3>
      <p className="mt-1 text-sm text-muted">
        {rule.locked ? t('Diese Fassung ist an {{v0}} gebunden.', { v0: rule.locked })
          : rule.narrator ? t('Fest gewählt: {{v0}}', { v0: rule.narrator })
          : rule.majority ? t('Mehrheit im Bestand: {{v0}} ({{v1}} von {{v2}} Bänden)', { v0: rule.majority.name, v1: rule.majority.count, v2: rule.majority.total })
          : t('Kein Sprecher liest die Mehrheit der vorhandenen Bände.')}
      </p>
      <p className="text-sm text-muted">
        {t('Fehlende Bände sucht ABW in dieser Lesung, wenn Audible sie führt.')}
      </p>
      {!rule.locked && (
        <div role="group" aria-label={t('Bevorzugter Sprecher')} className="mt-3 flex flex-wrap gap-2">
          <button type="button" aria-pressed={!rule.narrator} disabled={busy} onClick={() => run(() => post(path, { narrator: null }))} className={chip(!rule.narrator)}>{t('Mehrheit')}</button>
          {rule.options.map(n => <button key={n} type="button" aria-pressed={rule.narrator === n} disabled={busy} onClick={() => run(() => post(path, { narrator: n }))} className={chip(rule.narrator === n)}>{n}</button>)}
        </div>
      )}
      <p role="status" className="mt-2 min-h-5 text-sm">{busy ? <><Loader2 size={14} className="mr-1 inline animate-spin" aria-hidden />{t('Fragt Audible…')}</> : msg}</p>
      {several.length === 0
        ? <p className="mt-2 text-sm text-muted">{t('Audible führt jeden Band dieser Serie nur in einer Lesung.')}</p>
        : (
          <ul className="mt-2 divide-y divide-line border-t border-line">
            {several.map(v => (
              <li key={v.book_id} className="flex flex-col gap-2 py-3">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <p className="min-w-0 text-sm font-medium">{v.sequence ? t('Band {{v0}}', { v0: v.sequence }) : ''} · {v.title}</p>
                  <span className="text-xs" style={{ color: v.owned ? 'var(--ok)' : 'var(--warn)' }}>{v.owned ? t('Im Bestand') : t('Fehlt')}</span>
                </div>
                <div role="radiogroup" aria-label={t('Lesung von Band {{v0}}', { v0: v.sequence ?? '' })} className="flex flex-wrap gap-2">
                  {v.versions.map(x => (
                    <button key={x.asin} type="button" role="radio" aria-checked={v.current === x.asin} disabled={busy} title={x.narrator}
                      onClick={() => v.owned ? setFix({ book: v.book_id, asin: x.asin }) : v.current !== x.asin && run(() => post(`/books/${v.book_id}/versions`, { asin: x.asin }))}
                      className={chip(v.current === x.asin)}>
                      {v.current === x.asin && <Check size={14} aria-hidden />}{who(x.narrator)}
                      <span className="font-normal text-muted">{x.runtime_min ? fmtRuntime(x.runtime_min) : ''}</span>
                    </button>
                  ))}
                </div>
                {v.odd && <p className="flex items-center gap-1.5 text-xs text-muted"><AlertTriangle size={13} aria-hidden style={{ color: 'var(--warn)' }} />{t('Anderer Sprecher als der Rest der Serie.')}</p>}
                {v.picked && <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted"><Pin size={13} aria-hidden />{t('Für diesen Band gewählt. Treffer ohne Angabe des Sprechers lädt ABW dann nicht von selbst.')}
                  <button type="button" disabled={busy} onClick={() => run(() => api(`/books/${v.book_id}/versions`, { method: 'DELETE' }))} className="min-h-8 font-medium text-accent hover:underline">{t('Aufheben')}</button></p>}
              </li>
            ))}
          </ul>
        )}
      {fix && <VersionDialog bookId={fix.book} initial={fix.asin} onClose={() => setFix(null)} onDone={m => { setMsg(m); reload(); onChange() }} />}
    </div>
  )
}
