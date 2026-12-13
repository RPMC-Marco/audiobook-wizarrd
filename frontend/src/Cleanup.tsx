import { useState } from 'react'
import { Archive, Loader2, Trash2 } from 'lucide-react'
import { api, fmtDateTime, useData } from './api'
import { ask, Button } from './ui'
import { locale, t } from './i18n'

interface Cand { source: string; marker: string; bytes: number; files: number; title: string; reason: string; finished: string | null }
interface Trashed { day: string; marker: string; bytes: number; files: number }
interface Overview { candidates: Cand[]; trash: Trashed[]; keep_days: number; max_keep_days: number; auto_purge: boolean }

const mb = (b: number) => b > 1e9 ? t('{{v0}} GB', { v0: (b / 1e9).toLocaleString(locale(), { maximumFractionDigits: 1 }) }) : t('{{v0}} MB', { v0: Math.round(b / 1e6).toLocaleString(locale()) })

/** Download-Reste: erst ansehen, dann in den Papierkorb verschieben. Endgültig gelöscht wird getrennt. */
export function CleanupPanel() {
  const { data, reload } = useData<Overview>('/cleanup', 30000)
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  if (!data) return <div className="skeleton h-32 rounded-xl" />
  const total = data.candidates.reduce((n, c) => n + c.bytes, 0)
  const trashTotal = data.trash.reduce((n, c) => n + c.bytes, 0)
  const limit = new Date(Date.now() - data.keep_days * 86400000).toISOString().slice(0, 10)
  const old = data.trash.filter(tx => tx.day <= limit)
  const act = async (path: string, key: string, done: (r: { moved?: number; removed?: number; bytes: number }) => string, body = {}) => {
    setBusy(key); setMsg(null)
    try { setMsg(done(await api(path, { method: 'POST', body: JSON.stringify(body) }))); reload() }
    catch (e) { setMsg(t('Das hat nicht geklappt. {{v0}}', { v0: (e as Error).message })) } finally { setBusy(null) }
  }
  const save = async (body: { keep_days?: number; auto_purge?: boolean }) => {
    setMsg(null)
    try { await api('/cleanup/settings', { method: 'POST', body: JSON.stringify(body) }); reload() }
    catch (e) { setMsg(t('Das hat nicht geklappt. {{v0}}', { v0: (e as Error).message })) }
  }
  const purged = (r: { removed?: number; bytes: number }) => t('{{n}} Ordner endgültig gelöscht ({{size}}).', { n: r.removed, size: mb(r.bytes) })
  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      {data.candidates.length === 0
        ? <p className="text-sm text-muted">{t('Keine Download-Reste vorhanden.')}</p>
        : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm"><span className="font-semibold">{data.candidates.length} {t('Ordner,')}{' '}{mb(total)}</span> <span className="text-muted">{t('werden nicht mehr gebraucht.')}</span></p>
              <Button disabled={busy !== null} onClick={() => act('/cleanup/run', 'run', r => t('{{n}} Ordner in den Papierkorb verschoben ({{size}}).', { n: r.moved, size: mb(r.bytes) }))}>
                {busy === 'run' ? <Loader2 size={15} className="animate-spin" aria-hidden /> : <Archive size={15} aria-hidden />}{t('In den Papierkorb verschieben')}
              </Button>
            </div>
            <ul className="mt-3 divide-y divide-line text-sm">
              {data.candidates.map(c => (
                <li key={c.marker} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 py-2">
                  <span className="min-w-0 flex-1 truncate font-medium">{c.title}</span>
                  <span className="text-muted">{c.source} · {c.reason}{c.finished ? t(', {{v0}}', { v0: fmtDateTime(c.finished) }) : ''}</span>
                  <span className="tabular w-20 text-right text-muted">{mb(c.bytes)}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
        <p className="text-sm text-muted">
          {t('Papierkorb: {{n}} Ordner, {{size}}. Davon {{old}} älter als {{days}} Tage.', { n: data.trash.length, size: mb(trashTotal), old: old.length, days: data.keep_days })}
        </p>
        <div className="flex flex-wrap gap-2">
          <Button disabled={busy !== null || old.length === 0}
            onClick={async () => (await ask(t('{{n}} Ordner endgültig löschen? Das lässt sich nicht rückgängig machen.', { n: old.length }), t('Endgültig löschen'))) && act('/cleanup/purge', 'purge', purged)}
            title={old.length ? undefined : t('Erst nach {{v0}} Tagen im Papierkorb möglich', { v0: data.keep_days })}>
            {busy === 'purge' ? <Loader2 size={15} className="animate-spin" aria-hidden /> : <Trash2 size={15} aria-hidden />}{t('Ältere endgültig löschen')}
          </Button>
          <Button disabled={busy !== null || data.trash.length === 0}
            onClick={async () => (await ask(t('Den ganzen Papierkorb leeren ({{n}} Ordner, {{size}})? Das lässt sich nicht rückgängig machen.', { n: data.trash.length, size: mb(trashTotal) }), t('Endgültig löschen'))) && act('/cleanup/purge', 'purge-all', purged, { all: true })}>
            {busy === 'purge-all' ? <Loader2 size={15} className="animate-spin" aria-hidden /> : <Trash2 size={15} aria-hidden />}{t('Alles endgültig löschen')}
          </Button>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <label className="flex items-center gap-2">
          <span>{t('Aufbewahren')}</span>
          <select className="min-h-9 rounded-lg border border-line bg-surface-2 px-2" value={data.keep_days} onChange={e => save({ keep_days: Number(e.target.value) })}>
            {Array.from({ length: data.max_keep_days + 1 }, (_, i) => i).map(v => <option key={v} value={v}>{v === 1 ? t('1 Tag') : t('{{v0}} Tage', { v0: v })}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={data.auto_purge} onChange={e => save({ auto_purge: e.target.checked })} />
          <span>{t('Danach automatisch endgültig löschen')}</span>
        </label>
      </div>
      {msg && <p className="mt-3 text-sm" aria-live="polite">{msg}</p>}
    </div>
  )
}
