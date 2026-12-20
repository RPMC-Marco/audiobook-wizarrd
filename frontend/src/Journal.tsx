import { useState } from 'react'
import { ChevronDown, ChevronRight, Undo2 } from 'lucide-react'
import { api, fmtDateTime, useData } from './api'
import { ErrorBox, ask } from './ui'
import { t } from './i18n'
import { Card } from './settings/blocks'

interface Batch { id: number; kind: string; label: string; created: string; undone: string | null; undo_note: string | null; items: number }
interface Item { book_id: number; title: string | null; series: string | null; sequence: string | null; cover: number }

/** Bestand pflegen › Änderungen rückgängig: Stapel, in denen ABW Angaben in Audiobookshelf geändert hat. */
export function JournalCard() {
  const { data, error, reload } = useData<Batch[]>('/journal', 30000)
  const [open, setOpen] = useState<number | null>(null)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const undo = async (b: Batch) => {
    if (!await ask(t('{{v0}} Bücher auf den Stand vor «{{v1}}» zurücksetzen? Angaben, Tags und Cover in Audiobookshelf kommen zurück.', { v0: b.items, v1: b.label }), t('Zurücksetzen'))) return
    setMsg(null)
    try {
      const r = await api<{ done: number; failed: number }>(`/journal/${b.id}/undo`, { method: 'POST' })
      setMsg({ ok: !r.failed, text: r.failed ? t('{{v0}} zurückgesetzt, {{v1}} fehlgeschlagen', { v0: r.done, v1: r.failed }) : t('{{v0}} Bücher zurückgesetzt', { v0: r.done }) })
      reload()
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }) }
  }
  return (
    <Card id="rueckgaengig" title={t('Änderungen rückgängig')}
      hint={t('Bevor ABW Angaben mehrerer Bücher in Audiobookshelf ändert (Matchen nach der Ablage, von Audible ergänzen, ASIN abgleichen), sichert es den bisherigen Stand. Je Stapel lässt er sich zurücksetzen. In Dateien eingebettete Tags sind nicht gesichert.')}>
      {error && !data && <div className="px-4 pb-3"><ErrorBox message={error} onRetry={reload} plain /></div>}
      {msg && <p role={msg.ok ? 'status' : 'alert'} className="px-4 pb-3 text-sm" style={{ color: msg.ok ? 'var(--ok)' : 'var(--bad)' }}>{msg.text}</p>}
      {data && data.length === 0 && <p className="px-4 pb-4 text-sm text-muted">{t('Noch keine Stapeländerungen aufgezeichnet.')}</p>}
      {data && data.length > 0 && (
        <ul className="divide-y divide-line border-t border-line text-sm">
          {data.map(b => (
            <li key={b.id}>
              <div className="flex flex-wrap items-center gap-3 px-4 py-2">
                <button type="button" onClick={() => setOpen(open === b.id ? null : b.id)} aria-expanded={open === b.id}
                  className="flex min-h-10 min-w-0 flex-1 items-center gap-2 text-left">
                  {open === b.id ? <ChevronDown size={15} aria-hidden className="shrink-0" /> : <ChevronRight size={15} aria-hidden className="shrink-0" />}
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{b.label}</span>
                    <span className="block text-xs text-muted">{fmtDateTime(b.created)} · {t('{{v0}} Bücher', { v0: b.items })}
                      {b.undone ? ' · ' + t('zurückgesetzt {{v0}}', { v0: fmtDateTime(b.undone) }) : ''}</span>
                  </span>
                </button>
                {!b.undone && (
                  <button type="button" onClick={() => undo(b)}
                    className="inline-flex min-h-9 shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent">
                    <Undo2 size={13} aria-hidden />{t('Rückgängig')}
                  </button>
                )}
              </div>
              {open === b.id && <BatchItems id={b.id} />}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function BatchItems({ id }: { id: number }) {
  const { data } = useData<Item[]>(`/journal/${id}`)
  if (!data) return <div className="skeleton mx-4 mb-3 h-8 rounded" />
  return (
    <ul className="max-h-72 overflow-y-auto px-10 pb-3 text-xs text-muted">
      {data.map(x => <li key={x.book_id} className="py-0.5">{x.series && x.sequence ? `${x.series} ${x.sequence}: ` : ''}{x.title ?? t('(entfernt)')}{x.cover ? ` · ${t('mit Cover')}` : ''}</li>)}
    </ul>
  )
}
