import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { fmtDateTime, useData } from './api'
import { t } from './i18n'

type Outcome = 'added' | 'skipped' | 'unclear' | 'failed'
interface Run { id: number; started: string; finished: string | null; summary: string; counts: Record<Outcome, number> }
interface Item { outcome: Outcome; title: string; author: string | null; reason: string | null; asin?: string; found?: string; query?: string }

const LABEL: Record<Outcome, string> = { added: t('übernommen'), skipped: t('übersprungen'), unclear: t('unklar'), failed: t('fehlgeschlagen') }
const COLOR: Record<Outcome, string> = { added: 'var(--ok)', skipped: 'var(--faint)', unclear: 'var(--warn)', failed: 'var(--bad)' }
const ORDER: Outcome[] = ['unclear', 'failed', 'added', 'skipped']

/** Letzte Abgleiche je Titel: übernommen, übersprungen (mit Grund), unklar (zum Zuordnen in Entdecken), fehlgeschlagen. */
export function ImportRuns({ path }: { path: string }) {
  const { data } = useData<Run[]>(path, 0)
  const [open, setOpen] = useState<number | null>(null)
  if (!data?.length) return null
  return (
    <div className="mt-4 border-t border-line pt-4">
      <h3 className="mb-2 text-sm font-semibold">{t('Letzte Abgleiche')}</h3>
      <ul className="divide-y divide-line rounded-xl border border-line text-sm">
        {data.map(r => (
          <li key={r.id}>
            <button type="button" onClick={() => setOpen(open === r.id ? null : r.id)} aria-expanded={open === r.id}
              className="flex min-h-11 w-full flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-left hover:bg-surface-2">
              {open === r.id ? <ChevronDown size={15} aria-hidden /> : <ChevronRight size={15} aria-hidden />}
              <span className="tabular text-muted">{fmtDateTime(r.started)}</span>
              {ORDER.filter(o => r.counts[o]).map(o => (
                <span key={o} className="tabular" style={{ color: COLOR[o] }}>{r.counts[o]} {LABEL[o]}</span>
              ))}
            </button>
            {open === r.id && <RunItems path={`${path}/${r.id}`} />}
          </li>
        ))}
      </ul>
    </div>
  )
}

function RunItems({ path }: { path: string }) {
  const { data, error } = useData<Item[]>(path)
  if (error) return <p className="px-3 pb-3 text-sm" style={{ color: 'var(--bad)' }}>{error}</p>
  if (!data) return <div className="skeleton mx-3 mb-3 h-10 rounded-lg" />
  return (
    <ul className="max-h-96 overflow-y-auto border-t border-line">
      {data.map((x, i) => (
        <li key={i} className="flex items-start gap-3 px-3 py-2">
          <span className="mt-0.5 shrink-0 rounded-full px-2 py-0.5 text-[0.6875rem] font-semibold" style={{ color: COLOR[x.outcome], border: `1px solid ${COLOR[x.outcome]}` }}>{LABEL[x.outcome]}</span>
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium">{x.title}{x.author ? <span className="font-normal text-muted"> · {x.author}</span> : null}</p>
            {(x.reason || (x.found && x.found !== x.title)) && (
              <p className="text-xs text-muted">{[x.found && x.found !== x.title && t('bei Audible: {{v0}}', { v0: x.found }), x.reason].filter(Boolean).join(' · ')}</p>
            )}
          </div>
          {x.outcome === 'unclear' && x.query && (
            <Link to={`/entdecken?q=${encodeURIComponent(x.query)}`} className="shrink-0 rounded-lg border border-line px-3 py-1.5 text-xs font-semibold hover:border-accent hover:text-accent">{t('Zuordnen')}</Link>
          )}
        </li>
      ))}
    </ul>
  )
}
