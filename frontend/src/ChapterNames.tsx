import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, X } from 'lucide-react'
import { api, useData } from './api'
import { ErrorBox, ask } from './ui'
import { t } from './i18n'
import { More, Toggle } from './settings/blocks'
import { TaskCard, type Automation } from './settings/automation'

interface Item { book_id: number; message: string; title: string; sequence: string | null; series: string | null; series_id: number | null; pairs: [string, string][] }
interface Overview { pending: number; counts: Record<string, number>; auto: boolean; items: Item[] }

/** Verwaltung › Bestand pflegen: Kapitel, die nur Nummern tragen, bekommen die Namen von Audible (nach Freigabe). */
export function ChapterNamesCard({ a }: { a: Automation }) {
  const { data, error, reload } = useData<Overview>('/chapters/names', 60000)
  const [busy, setBusy] = useState<number | 'all' | null>(null)
  const [err, setErr] = useState('')
  const one = async (id: number, apply: boolean) => {
    setBusy(id)
    setErr('')
    try { await api(`/chapters/names/${id}`, { method: apply ? 'POST' : 'DELETE' }) } catch (e) { setErr((e as Error).message) }
    setBusy(null)
    reload()
  }
  const all = async () => {
    if (!data || !(await ask(t('Die vorgeschlagenen Kapitelnamen für {{v0}} Bücher in Audiobookshelf übernehmen? Die Grenzen bleiben, nur die Namen ändern sich.', { v0: data.items.length }), t('Alle übernehmen')))) return
    setBusy('all')
    setErr('')
    for (const x of data.items) {
      try { await api(`/chapters/names/${x.book_id}`, { method: 'POST' }) } catch (e) { setErr((e as Error).message) }
    }
    setBusy(null)
    reload()
  }
  const setAuto = async (on: boolean) => { await api('/chapters/names', { method: 'POST', body: JSON.stringify({ auto: on }) }); reload() }
  const c = data?.counts ?? {}
  return (
    <TaskCard id="kapitelnamen" a={a} task="chapter_names" title={t('Kapitelnamen von Audible')}
      info={data ? t('{{v0}} Vorschläge · {{v1}} übernommen · {{v2}} passen nicht · {{v3}} noch nicht geprüft', { v0: c.proposed ?? 0, v1: c.applied ?? 0, v2: c.skipped ?? 0, v3: data.pending }) : undefined}
      hint={t('Viele Bücher tragen nur «Chapter 1, 2, 3». Führt Audible für dieselbe Ausgabe echte Namen und passen Anzahl und Anfänge der Kapitel, schlägt ABW die Namen vor. Die Grenzen bleiben, die Datei bleibt unverändert.')}>
      {error && !data && <div className="px-4 pb-3"><ErrorBox message={error} onRetry={reload} plain /></div>}
      {data && (
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 pb-3 text-sm">
          <span className="flex items-center gap-2">
            <Toggle on={data.auto} label={t('Vorschläge automatisch übernehmen')} onChange={setAuto} />
            {t('Vorschläge automatisch übernehmen')}
          </span>
          {data.items.length > 1 && <button type="button" disabled={busy !== null} onClick={all}
            className="inline-flex min-h-9 items-center rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent disabled:opacity-40">{t('Alle übernehmen ({{v0}})', { v0: data.items.length })}</button>}
        </div>
      )}
      {err && <p className="px-4 pb-3 text-sm text-bad">{err}</p>}
      {data && data.items.length > 0 && (
        <More label={t('Vorschläge ansehen ({{v0}})', { v0: data.items.length })} startOpen>
          <ul className="divide-y divide-line text-sm">
            {data.items.map(x => (
              <li key={x.book_id} className="py-2">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="min-w-0 flex-1 basis-48">
                    {x.series_id ? <Link to={`/serie/${x.series_id}`} className="font-medium hover:underline">{x.series && x.sequence ? `${x.series} ${x.sequence}: ` : ''}{x.title}</Link> : <span className="font-medium">{x.title}</span>}
                    <span className="block text-xs text-muted">{x.message}</span>
                  </div>
                  <button type="button" disabled={busy !== null} onClick={() => one(x.book_id, true)} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent disabled:opacity-40"><Check size={13} aria-hidden />{t('Übernehmen')}</button>
                  <button type="button" disabled={busy !== null} onClick={() => one(x.book_id, false)} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs text-muted hover:text-text disabled:opacity-40"><X size={13} aria-hidden />{t('Verwerfen')}</button>
                </div>
                <ol className="mt-1 grid gap-0.5 text-xs text-muted">
                  {x.pairs.slice(0, 4).map(([o, n], i) => <li key={i} className="truncate"><span className="text-faint">{o}</span> → {n}</li>)}
                  {x.pairs.length > 4 && <li className="text-faint">{t('… und {{v0}} weitere', { v0: x.pairs.length - 4 })}</li>}
                </ol>
              </li>
            ))}
          </ul>
        </More>
      )}
    </TaskCard>
  )
}
