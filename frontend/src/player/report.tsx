import { useState } from 'react'
import { api, useData } from '../api'
import { ErrorBox } from '../ui'
import { t } from '../i18n'
import { clock, Sheet } from './ui'

interface Mine { report: { id: number; reason: string; note: string | null; created: string } | null; reasons: { key: string; label: string }[] }

/** «Problem melden» aus dem Player: Grund, kurze Beschreibung, die Hörposition geht mit. */
export function ReportSheet({ bookId, title, positionMs, onClose }: { bookId: number; title: string; positionMs: number; onClose: () => void }) {
  const { data, error, reload } = useData<Mine>(`/books/${bookId}/report`)
  const [reason, setReason] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [sent, setSent] = useState(false)
  const send = async () => {
    setBusy(true)
    setErr('')
    try {
      await api(`/books/${bookId}/report`, { method: 'POST', body: JSON.stringify({ reason, note, position: Math.floor(positionMs / 1000) }) })
      setSent(true)
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <Sheet title={t('Problem melden')} onClose={onClose}>
      {sent ? (
        <div className="space-y-3 text-sm">
          <p>{t('Danke! Die Meldung zu «{{v0}}» ist bei den Administratoren. Du bekommst Bescheid, sobald sie erledigt ist.', { v0: title })}</p>
          <button type="button" onClick={onClose} className="inline-flex min-h-11 items-center rounded-lg border border-line px-4">{t('Schliessen')}</button>
        </div>
      ) : error && !data ? <ErrorBox message={error} onRetry={reload} /> : !data ? <div className="skeleton h-48 rounded-xl" /> : (
        <div className="space-y-3">
          <p className="text-sm text-muted">{t('Was stimmt an «{{v0}}» nicht? Die Stelle {{v1}} wird mitgeschickt.', { v0: title, v1: clock(positionMs) })}</p>
          {data.report && <p className="rounded-lg bg-surface-2 p-2 text-xs text-muted">{t('Du hast dieses Buch schon gemeldet. Eine neue Meldung ersetzt die alte.')}</p>}
          <div className="grid gap-1" role="radiogroup" aria-label={t('Grund')}>
            {data.reasons.map(r => (
              <label key={r.key} className="flex min-h-11 cursor-pointer items-center gap-3 rounded-lg px-2 text-sm hover:bg-surface-2">
                <input type="radio" name="report-reason" value={r.key} checked={reason === r.key} onChange={() => setReason(r.key)} className="accent-[var(--accent)]" />
                {r.label}
              </label>
            ))}
          </div>
          <textarea value={note} onChange={e => setNote(e.target.value)} maxLength={1000} rows={3}
            placeholder={reason === 'other' ? t('Bitte kurz beschreiben, was nicht stimmt') : t('Optional: was genau, wo im Buch')}
            className="w-full rounded-lg border border-line bg-surface p-2 text-sm" aria-label={t('Beschreibung')} />
          {err && <p className="text-sm text-bad">{err}</p>}
          <button type="button" disabled={!reason || busy || (reason === 'other' && !note.trim())} onClick={send}
            className="inline-flex min-h-11 items-center rounded-lg bg-accent-strong px-4 text-sm font-semibold text-on-accent disabled:opacity-40">{t('Melden')}</button>
        </div>
      )}
    </Sheet>
  )
}
