/** Hörstände sichern und wiederherstellen. In der App (ab Brücke 9) sichert die App selbst und nimmt die noch nicht
 *  übertragenen, offline gehörten Stände mit; im Browser lädt die Seite die Datei vom Server. */
import { useRef, useState } from 'react'
import { Download, Upload } from 'lucide-react'
import { api, fmtDateTime } from '../api'
import { t } from '../i18n'
import { appCommand, usePlayer } from './store'
import { clock } from './ui'

interface Change {
  book_id: number; title: string; series: string | null; sequence: string | null; from_time: number; to_time: number
  from_finished: boolean; to_finished: boolean; updated: number; source: 'server' | 'device'
}
interface Preview { changes: Change[]; bookmarks: { book_id: number; title: string; time: number; label: string }[]; older: number; applied: boolean }

const stand = (sec: number, done: boolean) => done ? t('fertig') : clock(sec * 1000)

export function ProgressBackup() {
  const { state: st } = usePlayer()
  const file = useRef<HTMLInputElement>(null)
  const [data, setData] = useState<object | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [skip, setSkip] = useState<Set<number>>(new Set())
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const native = st.appBridge >= 9
  const backup = () => {
    if (native) { appCommand('progressBackup'); setMsg({ ok: true, text: t('Die App sichert in den Ordner «Downloads».') }) }
    else window.location.href = '/api/me/progress/export'
  }
  const pick = async (f: File | undefined) => {
    if (!f) return
    setMsg(null); setPreview(null); setBusy(true)
    try {
      const parsed = JSON.parse(await f.text())
      const p = await api<Preview>('/me/progress/restore', { method: 'POST', body: JSON.stringify({ data: parsed }) })
      setData(parsed); setPreview(p); setSkip(new Set())
      if (!p.changes.length && !p.bookmarks.length) setMsg({ ok: true, text: t('Nichts zu übernehmen: Audiobookshelf ist überall auf gleichem oder neuerem Stand.') })
    } catch (e) {
      setMsg({ ok: false, text: e instanceof SyntaxError ? t('Die Datei ist keine Sicherung der Hörstände.') : e instanceof Error ? e.message : String(e) })
    } finally {
      setBusy(false)
      if (file.current) file.current.value = ''
    }
  }
  const apply = async () => {
    if (!preview || !data) return
    setBusy(true)
    const ids = [...new Set([...preview.changes, ...preview.bookmarks].map(x => x.book_id))].filter(id => !skip.has(id))
    try {
      await api('/me/progress/restore', { method: 'POST', body: JSON.stringify({ data, apply: true, only: ids }) })
      setMsg({ ok: true, text: t('Übernommen: {{v0}} Bücher.', { v0: ids.length }) })
      setPreview(null); setData(null)
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) })
    } finally { setBusy(false) }
  }
  const toggle = (id: number) => setSkip(s => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  return (
    <div className="flex flex-col gap-3 text-sm">
      <p className="text-muted">{native
        ? t('Sichert Stand, «fertig» und Lesezeichen aller Bücher als Datei, dazu offline Gehörtes, das noch nicht übertragen ist.')
        : t('Sichert Stand, «fertig» und Lesezeichen aller Bücher als Datei.')}</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={backup} className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-accent px-4 font-medium text-on-accent"><Download size={15} aria-hidden />{t('Hörstände sichern')}</button>
        <button type="button" onClick={() => file.current?.click()} disabled={busy} className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-line px-4 disabled:opacity-60"><Upload size={15} aria-hidden />{t('Wiederherstellen …')}</button>
        <input ref={file} type="file" accept="application/json,.json" className="hidden" onChange={e => pick(e.target.files?.[0])} />
      </div>
      {msg && <p role="status" className={msg.ok ? 'text-good' : 'text-bad'}>{msg.text}</p>}
      {preview && (preview.changes.length > 0 || preview.bookmarks.length > 0) && (
        <div className="rounded-xl border border-line">
          <p className="border-b border-line p-3 font-medium">{t('Vorschau: nur Stände, die neuer sind als in Audiobookshelf')}</p>
          <ul className="max-h-80 divide-y divide-line overflow-y-auto">
            {preview.changes.map(c => (
              <li key={c.book_id}>
                <label className="flex min-h-11 items-center gap-3 p-3">
                  <input type="checkbox" checked={!skip.has(c.book_id)} onChange={() => toggle(c.book_id)} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{c.title}</span>
                    <span className="tabular block text-xs text-muted">
                      {stand(c.from_time, c.from_finished)} → {stand(c.to_time, c.to_finished)} · {fmtDateTime(new Date(c.updated).toISOString())}
                      {c.source === 'device' && ` · ${t('offline gehört')}`}
                    </span>
                  </span>
                </label>
              </li>
            ))}
            {preview.bookmarks.length > 0 && (
              <li className="p-3 text-xs text-muted">{t('Dazu {{v0}} fehlende Lesezeichen.', { v0: preview.bookmarks.length })}</li>
            )}
            {preview.older > 0 && <li className="p-3 text-xs text-muted">{t('{{v0}} Stände in der Datei sind älter als in Audiobookshelf und bleiben unverändert.', { v0: preview.older })}</li>}
          </ul>
          <div className="flex justify-end gap-2 border-t border-line p-3">
            <button type="button" onClick={() => setPreview(null)} className="min-h-11 rounded-lg px-4 text-muted hover:text-text">{t('Abbrechen')}</button>
            <button type="button" onClick={apply} disabled={busy} className="min-h-11 rounded-lg bg-accent px-4 font-medium text-on-accent disabled:opacity-60">{t('Übernehmen')}</button>
          </div>
        </div>
      )}
    </div>
  )
}
