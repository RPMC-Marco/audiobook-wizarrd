import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, Loader2, Undo2, X } from 'lucide-react'
import { api, fmtDateTime, fmtNum, fmtRuntime, useData } from './api'
import { Button, Chip } from './ui'
import { t } from './i18n'

interface Item {
  book_id: number; title: string; author: string | null; lang: string; runtime_min: number | null; series_id: number | null
  asin: string | null; best: string | null; best_title: string | null; best_min: number | null; asin_min: number | null
  best_why: string[]; asin_why: string[]; applied_at: string | null; prev_asin: string | null
}
interface Overview { enabled: boolean; total: number; due: number; counts: Record<string, number>; report: Item[]; set: Item[] }

const VALID = /^[A-Z0-9]{10}$/

function Title({ x }: { x: Item }) {
  return x.series_id
    ? <Link to={`/serie/${x.series_id}`} className="font-medium hover:underline">{x.title}</Link>
    : <span className="font-medium">{x.title}</span>
}

/** ASIN-Abgleich: Vorschläge zum Übernehmen und die selbst gesetzten ASINs zum Zurücknehmen. */
export function AsinPanel() {
  const { data, reload } = useData<Overview>('/asin', 30000)
  const [show, setShow] = useState<'report' | 'set'>('report')
  const [busy, setBusy] = useState<number | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  if (!data) return <div className="skeleton h-32 rounded-xl" />
  const act = async (id: number, action: 'apply' | 'dismiss' | 'undo') => {
    setBusy(id); setMsg(null)
    try { const r = await api<{ text: string }>(`/asin/${id}/${action}`, { method: 'POST' }); setMsg(r.text); reload() }
    catch (e) { setMsg((e as Error).message) } finally { setBusy(null) }
  }
  const checked = Object.values(data.counts).reduce((a, b) => a + b, 0)
  const items = show === 'report' ? data.report : data.set
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <Chip active={show === 'report'} onClick={() => setShow('report')} count={data.report.length}>{t('Zu prüfen')}</Chip>
        <Chip active={show === 'set'} onClick={() => setShow('set')} count={data.counts.set ?? 0}>{t('Selbst gesetzt')}</Chip>
        <span className="ml-auto text-sm text-muted">{t('Geprüft: {{v0}} von {{v1}} Büchern', { v0: fmtNum(checked), v1: fmtNum(data.total) })}</span>
      </div>
      <p className="mt-2 text-sm text-muted">
        {show === 'report'
          ? t('Eine andere Audible-Ausgabe passt besser zu den Dateien als die eingetragene, oder für ein Buch ohne ASIN gibt es einen Vorschlag, der nicht ganz sicher ist. «Übernehmen» setzt die ASIN und holt die Angaben von Audible; die Serie bleibt, wie sie ist.')
          : t('Diese ASINs hat ABW selbst gesetzt, weil sie fehlten und der Treffer sicher war. Geändert wurde nur die ASIN.')}
        {!data.enabled && ' ' + t('Der Abgleich ist ausgeschaltet; einschalten mit dem Schalter dieser Karte.')}
      </p>
      {msg && <p role="status" className="mt-2 text-sm">{msg}</p>}
      {items.length === 0
        ? <p className="mt-3 text-sm text-muted">{t('Keine Bücher in dieser Liste.')}</p>
        : (
          <ul className="mt-3 divide-y divide-line text-sm">
            {items.map(x => (
              <li key={x.book_id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:gap-3">
                <div className="min-w-0 sm:flex-1">
                  <Title x={x} />{x.author && <span className="text-muted"> · {x.author}</span>}
                  {show === 'report' ? (
                    <>
                      <p className="text-muted">{t('Dateien: {{v0}}', { v0: fmtRuntime(x.runtime_min) })}</p>
                      {x.asin && VALID.test(x.asin) && (
                        <p className="text-muted">
                          {t('Eingetragen: {{v0}}', { v0: x.asin })}
                          {x.asin_min ? ` · ${t('Audible {{v0}}', { v0: fmtRuntime(x.asin_min) })}` : x.asin_why.length ? '' : ` · ${t('in diesem Store unbekannt')}`}
                          {x.asin_why.length > 0 && ` · ${x.asin_why.join(', ')}`}
                        </p>
                      )}
                      <p>
                        <span className="font-medium">{x.asin && VALID.test(x.asin) ? t('Passt besser: {{v0}}', { v0: x.best }) : t('Vorschlag: {{v0}}', { v0: x.best })}</span>
                        {x.best_title && x.best_title !== x.title && <span className="text-muted"> «{x.best_title}»</span>}
                        <span className="text-muted">{x.best_min ? ` · ${t('Audible {{v0}}', { v0: fmtRuntime(x.best_min) })}` : ''}{x.best_why.length > 0 && ` · ${x.best_why.join(', ')}`}</span>
                      </p>
                    </>
                  ) : (
                    <p className="text-muted">{t('{{v0}}, gesetzt {{v1}}', { v0: x.asin, v1: fmtDateTime(x.applied_at) })}{x.best_why.length > 0 && ` · ${x.best_why.join(', ')}`}</p>
                  )}
                </div>
                {show === 'report' ? (
                  <div className="flex shrink-0 gap-2">
                    <Button disabled={busy !== null} onClick={() => act(x.book_id, 'apply')}>
                      {busy === x.book_id ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Check size={14} aria-hidden />}{t('Übernehmen')}
                    </Button>
                    <Button variant="ghost" disabled={busy !== null} onClick={() => act(x.book_id, 'dismiss')}><X size={14} aria-hidden />{t('Behalten')}</Button>
                  </div>
                ) : (
                  <Button variant="ghost" disabled={busy !== null} onClick={() => act(x.book_id, 'undo')}>
                    {busy === x.book_id ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Undo2 size={14} aria-hidden />}{t('Zurücknehmen')}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
    </div>
  )
}
