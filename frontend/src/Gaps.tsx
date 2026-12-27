import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ExternalLink, Loader2, WandSparkles } from 'lucide-react'
import { api, fmtDateTime, useData } from './api'
import { Cover, ErrorBox, ask } from './ui'
import { locale, t } from './i18n'
import { Card } from './settings/blocks'

type Kind = 'asin' | 'narrator' | 'cover' | 'year' | 'desc' | 'chapters'
interface Overview {
  counts: Record<Kind, number>; labels: Record<Kind, string>; fillable: Kind[]; max: number
  state: { running: boolean; done: number; total: number; failed: number; finished: string | null }
}
interface Gap {
  id: number; title: string; author: string | null; series: string | null; series_id: number | null; sequence: string | null
  asin: string | null; cover: string; source: 'audible' | 'files'; matched: string | null; fill: string | null; fillable: boolean
  link: string; abs_url: string | null
}

const ORDER: Kind[] = ['asin', 'narrator', 'cover', 'year', 'desc', 'chapters']
const LABEL: Record<Kind, string> = {
  asin: t('ohne ASIN'), narrator: t('ohne Sprecher'), cover: t('ohne Cover'), year: t('ohne Erscheinungsjahr'),
  desc: t('ohne Beschreibung'), chapters: t('ohne Kapitel'),
}
const HINT: Partial<Record<Kind, string>> = {
  asin: t('Ohne ASIN kann ABW nichts von Audible holen. Die Aufgabe «ASIN abgleichen» weiter unten setzt sie bei sicherem Treffer.'),
  chapters: t('Bücher aus einer Datei ab einer Stunde ohne Kapitelmarken. Die Aufgabe «Kapitel ergänzen» holt sie von Audible, wenn die Laufzeit passt.'),
}

/** Bestand pflegen › Metadaten-Lücken: Zähler je Lücke, Liste der Bücher, «von Audible ergänzen» für leere Felder. */
export function GapsCard() {
  const { data, error, reload } = useData<Overview>('/gaps', 5000)
  const [kind, setKind] = useState<Kind | null>(null)
  const n = (v: number) => v.toLocaleString(locale())
  const total = data ? ORDER.reduce((a, k) => a + data.counts[k], 0) : 0
  return (
    <Card id="luecken" title={t('Metadaten-Lücken')}
      hint={data ? (total ? t('{{v0}} Lücken in den Angaben aus Audiobookshelf', { v0: n(total) }) : t('Keine Lücken')) : ''}>
      {error && !data && <div className="px-4 pb-3"><ErrorBox message={error} onRetry={reload} plain /></div>}
      {data && (
        <>
          <div className="flex flex-wrap gap-1.5 px-4 pb-3" role="group" aria-label={t('Lücke wählen')}>
            {ORDER.map(k => (
              <button key={k} type="button" onClick={() => setKind(kind === k ? null : k)} aria-pressed={kind === k} disabled={!data.counts[k]}
                className={`inline-flex min-h-9 items-center gap-1.5 rounded-full border px-3 text-sm disabled:opacity-50 ${kind === k ? 'border-accent bg-surface-2 text-text' : 'border-line text-muted hover:text-text'}`}>
                <span className="tabular font-semibold">{n(data.counts[k])}</span>{LABEL[k]}
              </button>
            ))}
          </div>
          {data.state.running && (
            <p className="flex items-center gap-2 border-t border-line px-4 py-2 text-sm text-muted" role="status">
              <Loader2 size={14} aria-hidden className="animate-spin" />{t('Ergänzt von Audible: {{v0}} von {{v1}}', { v0: data.state.done, v1: data.state.total })}
            </p>
          )}
          {!data.state.running && data.state.finished && data.state.total > 0 && (
            <p className="border-t border-line px-4 py-2 text-sm text-muted" role="status">
              {t('Zuletzt ergänzt: {{v0}} Bücher, {{v1}} ohne Erfolg ({{v2}})', { v0: data.state.total - data.state.failed, v1: data.state.failed, v2: fmtDateTime(data.state.finished) })}
            </p>
          )}
          {kind && <GapList key={kind} kind={kind} fillable={data.fillable.includes(kind)} max={data.max} busy={data.state.running} onStarted={reload} />}
        </>
      )}
    </Card>
  )
}

function GapList({ kind, fillable, max, busy, onStarted }: { kind: Kind; fillable: boolean; max: number; busy: boolean; onStarted: () => void }) {
  const { data, error, reload } = useData<Gap[]>(`/gaps/${kind}`, busy ? 5000 : 0)
  const [err, setErr] = useState<string | null>(null)
  const can = (data ?? []).filter(g => g.fillable)
  const fill = async () => {
    const ids = can.slice(0, max).map(g => g.id)
    if (!await ask(t('{{v0}} Bücher in Audiobookshelf mit Audible abgleichen? Es werden nur leere Felder gefüllt; Serie und ASIN bleiben, wie sie sind.', { v0: ids.length }), t('Ergänzen'))) return
    setErr(null)
    try { await api('/gaps/fill', { method: 'POST', body: JSON.stringify({ ids }) }); onStarted() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <div className="border-t border-line">
      {HINT[kind] && <p className="px-4 pt-3 text-sm text-muted">{HINT[kind]}</p>}
      {fillable && can.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 px-4 pt-3">
          <button type="button" onClick={fill} disabled={busy}
            className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-accent-strong px-4 text-sm font-semibold text-on-accent disabled:opacity-50">
            <WandSparkles size={15} aria-hidden />{t('Von Audible ergänzen ({{v0}})', { v0: Math.min(can.length, max) })}
          </button>
          <span className="text-xs text-muted">{can.length > max ? t('Je Auftrag höchstens {{v0}} Bücher', { v0: max }) : t('Nur Bücher mit ASIN')}</span>
        </div>
      )}
      {err && <p role="alert" className="px-4 pt-2 text-sm" style={{ color: 'var(--bad)' }}>{err}</p>}
      {error && !data && <div className="p-4"><ErrorBox message={error} onRetry={reload} plain /></div>}
      {data && (
        <ul className="mt-3 divide-y divide-line border-t border-line text-sm">
          {data.map(g => (
            <li key={g.id} className="flex items-center gap-3 px-4 py-2">
              <Cover src={g.cover} alt={g.title} className="w-9 shrink-0 rounded" />
              <div className="min-w-0 flex-1">
                <Link to={g.link} className="block truncate font-medium hover:underline">{g.series && g.sequence ? `${g.series} ${g.sequence}: ` : ''}{g.title}</Link>
                <span className="block truncate text-xs text-muted">
                  {[g.author, g.asin ?? t('keine ASIN'),
                    g.source === 'audible' ? t('Angaben von Audible (Match {{v0}})', { v0: fmtDateTime(g.matched) }) : t('Angaben aus Ordner und Tags'),
                    g.fill?.startsWith('Fehler') ? g.fill : null].filter(Boolean).join(' · ')}
                </span>
              </div>
              {g.abs_url && (
                <a href={g.abs_url} target="_blank" rel="noreferrer" aria-label={t('«{{v0}}» in Audiobookshelf öffnen', { v0: g.title })} title={t('In Audiobookshelf öffnen')}
                  className="grid h-10 w-10 shrink-0 place-items-center rounded-lg text-muted hover:text-accent"><ExternalLink size={16} aria-hidden /></a>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
