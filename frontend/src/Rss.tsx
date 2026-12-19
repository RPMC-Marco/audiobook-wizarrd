import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtDateTime, useData } from './api'
import { t } from './i18n'
import { FieldRow, More, selectClass } from './settings/blocks'
import { TaskCard, type Automation } from './settings/automation'

interface Hit {
  id: number; at: string; release_title: string; indexer: string | null; book_id: number; book_title: string | null; series: string | null
  sequence: string | null; series_id: number | null; score: number; verdict: 'sicher' | 'unsicher'; blocked: number; action: string; download_state: string | null; same_release: number | null
}
interface Overview { mode: 'off' | 'log' | 'on'; counts: Record<string, number>; seen: number; items: Hit[] }

/** Verwaltung › Suchen & Laden: neue Releases der Indexer gegen fehlende Bände, zuerst nur protokolliert. */
export function RssCard({ a }: { a: Automation }) {
  const { data, reload } = useData<Overview>('/rss', 60000)
  const [err, setErr] = useState('')
  const set = async (mode: string) => {
    setErr('')
    try { await api('/rss', { method: 'POST', body: JSON.stringify({ mode }) }); reload() } catch (e) { setErr((e as Error).message) }
  }
  const c = data?.counts ?? {}
  return (
    <TaskCard id="rss" a={a} task="rss" on={data ? data.mode !== 'off' : true} pausable={false} title={t('Neue Releases abgleichen')}
      info={data ? t('7 Tage: {{v0}} Einträge gelesen, {{v1}} sichere und {{v2}} unsichere Treffer', { v0: data.seen, v1: c.sicher ?? 0, v2: c.unsicher ?? 0 }) : undefined}
      hint={t('Liest alle 30 Minuten die neuesten Einträge der Indexer, eine Abfrage je Indexer, und bewertet neue gegen die fehlenden Bände. Schont das Kontingent: Neue Releases fallen auf, ohne jeden Band oft zu suchen.')}>
      {data && (
        <FieldRow label={t('Betriebsart')} htmlFor="rss-mode"
          hint={data.mode === 'on' ? t('Ein Band mit sicherem Treffer kommt in der automatischen Suche nach vorn und wird dort mit allen Prüfungen geladen.')
            : data.mode === 'log' ? t('Nur protokollieren: Treffer stehen unten, es wird nichts geladen.') : t('Aus: liest nichts.')}>
          <select id="rss-mode" className={selectClass} value={data.mode} onChange={e => set(e.target.value)}>
            <option value="off">{t('Aus')}</option>
            <option value="log">{t('Nur protokollieren')}</option>
            <option value="on">{t('Eingeschaltet')}</option>
          </select>
        </FieldRow>
      )}
      {err && <p className="px-4 pb-3 text-sm text-bad">{err}</p>}
      {data && data.items.length > 0 && (
        <More label={t('Treffer ({{v0}})', { v0: data.items.length })}>
          <ul className="divide-y divide-line text-sm">
            {data.items.map(h => (
              <li key={h.id} className="py-2">
                {h.series_id ? <Link to={`/serie/${h.series_id}`} className="font-medium hover:underline">{h.series && h.sequence ? `${h.series} ${h.sequence}: ` : ''}{h.book_title}</Link>
                  : <span className="font-medium">{h.book_title}</span>}
                <p className="text-xs text-muted">{h.release_title}</p>
                <p className="text-xs text-faint">{[`${h.score} ${t('Punkte')}`, h.verdict === 'sicher' ? t('sicher') : t('unsicher'), h.blocked ? t('gesperrt oder ausgeblendet') : null,
                  h.action === 'queued' ? t('Suche vorgezogen') : null, h.indexer, fmtDateTime(h.at),
                  h.download_state ? (h.same_release ? t('später mit diesem Release geladen') : t('später anders geladen')) : null].filter(Boolean).join(' · ')}</p>
              </li>
            ))}
          </ul>
        </More>
      )}
    </TaskCard>
  )
}
