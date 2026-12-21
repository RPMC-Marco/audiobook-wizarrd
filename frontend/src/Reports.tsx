import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, Play, Search, X } from 'lucide-react'
import { api, fmtDate, useData, type Book } from './api'
import { Cover, ErrorBox, prompt } from './ui'
import { t } from './i18n'
import { Card } from './settings/blocks'
import { SearchDialog } from './SearchDialog'
import { play, playAt } from './player/store'
import { clock } from './player/ui'

interface Report {
  id: number; book_id: number; user_name: string | null; reason: string; reason_text: string; note: string | null; position: number | null
  created: string; title: string; sequence: string | null; series: string | null; series_id: number | null; cover: string | null
}

/** Verwaltung › Bestand pflegen: Probleme, die Mitglieder an Büchern gemeldet haben. */
export function ReportsCard() {
  const { data, error, reload } = useData<{ count: number; items: Report[] }>('/reports', 60000)
  const [pick, setPick] = useState<Report | null>(null)
  const [err, setErr] = useState('')
  const close = async (r: Report, state: 'done' | 'rejected') => {
    const answer = await prompt(state === 'done' ? t('Was wurde gemacht? (optional, geht an {{v0}})', { v0: r.user_name ?? '?' }) : t('Warum verworfen? (optional, geht an {{v0}})', { v0: r.user_name ?? '?' }), t('Abschliessen'))
    if (answer === null) return
    setErr('')
    try { await api(`/reports/${r.id}`, { method: 'POST', body: JSON.stringify({ state, answer }) }); reload() } catch (e) { setErr((e as Error).message) }
  }
  const listen = (r: Report) => (r.position ? playAt(r.book_id, Math.max(0, r.position - 10) * 1000) : play(r.book_id))
  const items = data?.items ?? []
  return (
    <Card id="meldungen" title={t('Gemeldete Probleme')}
      hint={<span>{data ? (data.count ? t('{{v0}} offen', { v0: data.count }) : t('Keine offenen Meldungen')) : ''}</span>}>
      <p className="px-4 pb-3 text-sm text-muted">{t('Mitglieder melden im Player unter «Mehr», was an einem Buch nicht stimmt. Hier suchst du Ersatz oder schliesst die Meldung ab; wer gemeldet hat, bekommt Bescheid. Wird ein Buch durch eine neue Fassung ersetzt, gelten seine Meldungen als erledigt.')}</p>
      {error && !data && <div className="px-4 pb-3"><ErrorBox message={error} onRetry={reload} plain /></div>}
      {err && <p className="px-4 pb-3 text-sm text-bad">{err}</p>}
      {items.length > 0 && (
        <ul className="divide-y divide-line border-t border-line text-sm">
          {items.map(r => (
            <li key={r.id} className="flex flex-wrap items-start gap-3 px-4 py-3">
              <Cover src={r.cover} alt={r.title} className="w-11 shrink-0 rounded-md" />
              <div className="min-w-0 flex-1 basis-48">
                {r.series_id ? <Link to={`/serie/${r.series_id}`} className="font-medium hover:underline">{r.series && r.sequence ? `${r.series} ${r.sequence}: ` : ''}{r.title}</Link> : <span className="font-medium">{r.title}</span>}
                <p className="text-xs"><span className="font-semibold text-warn">{r.reason_text}</span>{r.position != null && ` · ${t('bei {{v0}}', { v0: clock(r.position * 1000) })}`}</p>
                {r.note && <p className="mt-0.5 text-xs">«{r.note}»</p>}
                <p className="text-xs text-faint">{r.user_name ?? '?'} · {fmtDate(r.created.slice(0, 10))}</p>
              </div>
              <div className="flex flex-wrap gap-1.5">
                <button type="button" onClick={() => listen(r)} title={t('Ab der gemeldeten Stelle anhören')} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent"><Play size={13} aria-hidden />{t('Anhören')}</button>
                <button type="button" onClick={() => setPick(r)} title={t('Ersatz von Hand suchen und Treffer selbst wählen')} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent"><Search size={13} aria-hidden />{t('Suchen')}</button>
                <button type="button" onClick={() => close(r, 'done')} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent"><Check size={13} aria-hidden />{t('Erledigt')}</button>
                <button type="button" onClick={() => close(r, 'rejected')} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs text-muted hover:text-text"><X size={13} aria-hidden />{t('Verwerfen')}</button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {pick && <SearchDialog books={[{ id: pick.book_id, title: pick.title, sequence: pick.sequence } as Book]} initial={pick.book_id} onClose={() => setPick(null)} onStarted={reload} />}
    </Card>
  )
}
