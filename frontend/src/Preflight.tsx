import { useState } from 'react'
import { api, fmtDateTime, useData } from './api'
import { ErrorBox } from './ui'
import { t } from './i18n'
import { Card, FieldRow, More, selectClass } from './settings/blocks'

interface Item {
  id: number; at: string; stage: 'start' | 'arrival'; release_title: string; book_title: string | null; verdict: 'warn' | 'block'
  findings: { level: string; text: string }[]; mode: string; download_state: string | null; download_error: string | null
}
interface Overview { mode: 'log' | 'enforce'; counts: Record<string, number>; items: Item[] }

const STATE: Record<string, string> = { queued: t('lädt'), downloading: t('lädt'), arrived: t('angekommen'), verified: t('geprüft'), review: t('unter «Prüfen»'),
  imported: t('abgelegt'), done: t('abgelegt'), rejected: t('verworfen'), failed: t('gescheitert') }

/** Verwaltung › Suchen & Laden: Sicherheitsprüfung der Downloads, zuerst nur protokollierend. */
export function PreflightCard() {
  const { data, error, reload } = useData<Overview>('/preflight', 60000)
  const [err, setErr] = useState('')
  const set = async (mode: string) => {
    setErr('')
    try { await api('/preflight', { method: 'POST', body: JSON.stringify({ mode }) }); reload() } catch (e) { setErr((e as Error).message) }
  }
  const c = data?.counts ?? {}
  return (
    <Card id="sicherheit" title={t('Sicherheitsprüfung')}
      hint={data ? t('Letzte 30 Tage: {{v0}} geprüft, {{v1}} gemeldet, {{v2}} gesperrt', { v0: (c.ok ?? 0) + (c.warn ?? 0) + (c.block ?? 0), v1: c.warn ?? 0, v2: c.block ?? 0 }) : ''}>
      <p className="px-4 pb-3 text-sm text-muted">{t('Prüft die Dateiliste vor dem Start (Torrent-Datei, NZB) und nach der Ankunft: ausführbare Dateien wie «Buch.mp3.exe», Archive in Torrents, wenig Audio im Download und eine Grösse, die nicht zur Laufzeit passt. Ein Virenscan ist das nicht.')}</p>
      {error && !data && <div className="px-4 pb-3"><ErrorBox message={error} onRetry={reload} plain /></div>}
      {data && (
        <FieldRow label={t('Betriebsart')} htmlFor="preflight-mode"
          hint={data.mode === 'log' ? t('Nur melden: Funde stehen unten, Downloads laufen wie bisher. So zeigt sich, ob gute Releases hängen blieben.')
            : t('Sperren: Treffer mit ausführbaren Dateien werden nicht geladen und gelten als tot. Andere Funde gehen nach der Ankunft unter «Prüfen».')}>
          <select id="preflight-mode" className={selectClass} value={data.mode} onChange={e => set(e.target.value)}>
            <option value="log">{t('Nur melden')}</option>
            <option value="enforce">{t('Sperren')}</option>
          </select>
        </FieldRow>
      )}
      {err && <p className="px-4 pb-3 text-sm text-bad">{err}</p>}
      {data && data.items.length > 0 && (
        <More label={t('Funde ({{v0}})', { v0: data.items.length })}>
          <ul className="divide-y divide-line text-sm">
            {data.items.map(x => (
              <li key={x.id} className="py-2">
                <p className="font-medium">{x.release_title}</p>
                <p className="text-xs text-muted">{[x.book_title, x.stage === 'start' ? t('vor dem Start') : t('nach der Ankunft'), fmtDateTime(x.at),
                  x.download_state ? t('Download: {{v0}}', { v0: STATE[x.download_state] ?? x.download_state }) : null].filter(Boolean).join(' · ')}</p>
                {x.findings.map((f, i) => <p key={i} className={`text-xs ${f.level === 'block' ? 'text-bad' : 'text-warn'}`}>{f.text}</p>)}
              </li>
            ))}
          </ul>
        </More>
      )}
    </Card>
  )
}
