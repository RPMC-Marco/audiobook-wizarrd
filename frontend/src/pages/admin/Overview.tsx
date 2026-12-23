import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, ArrowUpCircle, CheckCircle2, ClipboardCheck, FolderTree, HardDrive, Pause, Play, Wrench } from 'lucide-react'
import { api, fmtDateTime, useData } from '../../api'
import { Button, Page, Section } from '../../ui'
import { FeatureHint } from '../../Features'
import { locale, t } from '../../i18n'
import { Card, GroupLabel, Pill, Row, Toggle } from '../../settings/blocks'
import { Finder } from '../../settings/Finder'
import { PAUSABLE, taskFailed, useAutomation, type Automation, type SwitchKey } from '../../settings/automation'
import { href, PLACES, type PlaceKey } from '../../settings/registry'
import { Loading, sourceTone, useSettings } from './shared'
import { useMe } from '../../session'
import { VpnOverviewCard } from '../../vpn/card'

interface Overview {
  metrics: { downloads_active: number; review_open: number; missing_monitored: number; books_owned: number; next_release: { title: string; release_date: string; series: string | null } | null }
  paused: boolean; done_week: number
  update: { available: boolean; current: string; latest: string | null; url: string | null }
  failed_tasks: { key: string; name: string; started: string; message: string | null }[]
  recent: { id: number; state: string; source: string; updated: string; error: string | null; title: string; sequence: string | null; series: string | null; series_id: number | null }[]
}

const STATE: Record<string, [string, string]> = {
  done: [t('Abgelegt'), 'var(--ok)'], failed: [t('Fehlgeschlagen'), 'var(--bad)'], review: [t('Wartet auf Prüfen'), 'var(--review)'],
  queued: [t('Lädt'), 'var(--load)'], downloading: [t('Lädt'), 'var(--load)'], arrived: [t('In Prüfung'), 'var(--info)'], verified: [t('In Prüfung'), 'var(--info)'],
}

/** Alle Schalter der Automatik nach Thema; Name und Wirkung stehen auf der Themenseite. Aufgabe: Schlüssel des Laufs (für Fehler). */
export const SWITCHES: { place: PlaceKey; items: { sw: SwitchKey; label: string; task: string }[] }[] = [
  { place: 'bibliothek', items: [{ sw: 'auto_import', label: t('Bestandene Bücher selbst ablegen'), task: 'verify' }, { sw: 'auto_abs_lists', label: t('Wiedergabelisten in Audiobookshelf abbilden'), task: 'abs_lists' }, { sw: 'auto_abs_match', label: t('Nach der Ablage in Audiobookshelf matchen'), task: 'abs_match' }] },
  { place: 'laden', items: [
    { sw: 'auto_search', label: t('Automatische Suche'), task: 'auto' }, { sw: 'auto_upgrade', label: t('Qualitäts-Upgrade'), task: 'upgrade' },
    { sw: 'auto_ebook_listening', label: t('E-Books zu gehörten Serien und Wiedergabelisten'), task: 'ebook_auto' }, { sw: 'auto_ebook', label: t('E-Books zu allen übrigen Hörbüchern'), task: 'ebook_auto' },
    { sw: 'auto_ebook_upcoming', label: t('E-Books vorab zu angekündigten Bänden'), task: 'ebook_auto' }, { sw: 'auto_cleanup', label: t('Download-Reste aufräumen'), task: 'cleanup' },
  ] },
  { place: 'bestand', items: [
    { sw: 'auto_convert', label: t('MP3 zu M4B umwandeln'), task: 'convert' }, { sw: 'auto_chapters', label: t('Kapitel ergänzen'), task: 'chapters' },
    { sw: 'auto_asin', label: t('ASIN abgleichen'), task: 'asin' }, { sw: 'auto_embed', label: t('Metadaten in die Dateien schreiben'), task: 'embed' },
    { sw: 'auto_integrity', label: t('Bestand auf Schäden prüfen'), task: 'integrity' }, { sw: 'auto_libsplit', label: t('Sammelbände im Bestand aufteilen'), task: 'libsplit' },
  ] },
  { place: 'erweitern', items: [{ sw: 'auto_author_series', label: t('Serien gehörter Autoren aufnehmen'), task: 'author_series' }] },
  { place: 'system', items: [{ sw: 'notify', label: t('Meldungen über ntfy und Webhook'), task: 'notify' }, { sw: 'update_check', label: t('Neue ABW-Version melden'), task: 'updates' }] },
]
const ALL = SWITCHES.flatMap(g => g.items)

/** Neue Version überspringen (Hinweis weg, bis eine neuere erscheint) oder wieder anzeigen. */
export const skipUpdate = (version: string, skip: boolean) => api('/updates/skip', { method: 'POST', body: JSON.stringify({ version, skip }) })

export function PauseButton({ paused, onChange }: { paused: boolean; onChange: (v: boolean) => void }) {
  return (
    <Button variant={paused ? 'primary' : 'ghost'} onClick={() => onChange(!paused)}>
      {paused ? <Play size={15} aria-hidden /> : <Pause size={15} aria-hidden />}{paused ? t('Automatik fortsetzen') : t('Alles pausieren')}
    </Button>
  )
}

/** Zustand der Automatik mit dem Pause-Knopf. */
function PauseBar({ a }: { a: Automation }) {
  const on = ALL.filter(x => a.auto[x.sw]).length
  const paused = a.auto.paused
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-2xl border p-4"
      style={paused ? { borderColor: 'color-mix(in srgb, var(--warn) 45%, transparent)', background: 'color-mix(in srgb, var(--warn) 10%, transparent)' } : { borderColor: 'var(--line)', background: 'var(--surface)' }}>
      <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: paused ? 'var(--warn)' : 'var(--ok)' }} aria-hidden />
      <div className="min-w-0 flex-1 basis-56">
        <p className="font-semibold">{paused ? t('Automatik pausiert') : t('Automatik läuft')}</p>
        <p className="text-sm text-muted">{paused
          ? t('Die Schalter bleiben gespeichert und gelten wieder, sobald du fortsetzt. Abgleiche, Downloads und Meldungen laufen weiter.')
          : t('{{v0}} von {{v1}} Schaltern an', { v0: on, v1: ALL.length })}</p>
      </div>
      <PauseButton paused={paused} onChange={v => a.set({ paused: v })} />
    </div>
  )
}

/** Karte unter «Braucht dich»; eine Adresse mit https:// öffnet sich in einem neuen Tab. action: Knopf unter dem Text. */
function Attention({ to, tone, icon, title, text, action }: { to: string; tone: 'warn' | 'bad' | 'accent'; icon: ReactNode; title: string; text: string; action?: ReactNode }) {
  const style = { borderColor: `color-mix(in srgb, var(--${tone}) 40%, transparent)`, background: `color-mix(in srgb, var(--${tone}) 8%, transparent)` }
  const body = <>
    <span className="mt-0.5 shrink-0" style={{ color: `var(--${tone})` }}>{icon}</span>
    <span className="min-w-0"><span className="block font-semibold">{title}</span><span className="block text-sm text-muted">{text}</span></span>
  </>
  const className = `flex gap-3 p-4 hover:bg-surface-2 ${action ? 'rounded-t-2xl' : 'rounded-2xl border'}`
  const link = to.startsWith('https://')
    ? <a href={to} target="_blank" rel="noreferrer" className={className} style={action ? undefined : style}>{body}</a>
    : <Link to={to} className={className} style={action ? undefined : style}>{body}</Link>
  if (!action) return link
  return <div className="flex flex-col rounded-2xl border" style={style}>{link}<div className="flex justify-end gap-2 px-4 pb-3">{action}</div></div>
}

function Kpi({ label, value, sub, bar }: { label: string; value: string; sub: string; bar?: number }) {
  return (
    <div className="rounded-2xl border border-line bg-surface p-4">
      <p className="text-sm text-muted">{label}</p>
      <p className="tabular mt-1 font-[family-name:var(--font-display)] text-3xl font-bold">{value}</p>
      {bar !== undefined && <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-surface-2"><div className="h-full" style={{ width: `${Math.min(100, bar)}%`, background: bar > 90 ? 'var(--bad)' : bar > 80 ? 'var(--warn)' : 'var(--ok)' }} /></div>}
      <p className="mt-1 text-sm text-muted">{sub}</p>
    </div>
  )
}

/** Am Handy die Themen der Verwaltung als Liste (am Rechner stehen sie in der Seitenleiste). */
function Topics({ review, damaged, folders }: { review: number; damaged: number; folders: number }) {
  const vpn = !!useMe().vpn
  const sub: Partial<Record<PlaceKey, string>> = {
    pruefen: t('Entscheiden, Treffer wählen, Downloads'), bibliothek: t('Audiobookshelf, Ablage, Ordner, Papierkorb'), laden: t('Suche, Quellen, Upgrade, E-Books, Reste'),
    bestand: t('Umwandeln, Kapitel, ASIN, Schäden'), erweitern: t('Autoren-Serien, Wunschlisten, Kataloge'), benutzer: t('Zugänge, Einladungen, Weiterempfehlen'),
    system: t('Funktionen, Meldungen, Updates, KI, Aufgaben'), vpn: t('Verbindung, Routing, Kill-Switch'),
  }
  const count: Partial<Record<PlaceKey, number>> = { pruefen: review, bibliothek: folders, bestand: damaged }
  return (
    <div className="lg:hidden">
      <Card>
        {(Object.keys(sub) as PlaceKey[]).filter(k => k !== 'vpn' || vpn).map(k => (
          <Row key={k} title={PLACES[k].label} hint={sub[k]} to={PLACES[k].path}>{!!count[k] && <Pill tone="warn">{count[k]!.toLocaleString(locale())}</Pill>}</Row>
        ))}
      </Card>
    </div>
  )
}

/** Verwaltung › Übersicht: was ABW gerade tut, was dich braucht, und alle Schalter auf einen Blick. */
export default function AdminOverview() {
  const vpn = !!useMe().vpn
  const ov = useData<Overview>('/admin/overview', 15000)
  const { a, error, retry } = useAutomation()
  const sources = useSettings().data?.sources ?? []
  // Eigene Abfrage: die Ordnerprüfung liest den ganzen Bestand, der Server speichert die Zahlen eine Weile zwischen
  const folders = useData<{ ready_count: number; kinds: { name: number; group: number } }>('/folders/check/summary').data
  const [skipErr, setSkipErr] = useState<string | null>(null)
  if (!ov.data || !a) return <Loading title={t('Übersicht')} error={ov.error && !ov.data ? ov.error : error} retry={() => { ov.reload(); retry() }} />
  const o = ov.data, auto = a.auto
  const low = auto.space.filter(s => auto.min_free_gb > 0 && s.free_gb < auto.min_free_gb)
  const tight = [...auto.space].sort((x, y) => x.free_gb / (x.total_gb || 1) - y.free_gb / (y.total_gb || 1))[0]
  const gb = (v: number) => v >= 1000 ? t('{{v0}} TB', { v0: (v / 1000).toLocaleString(locale(), { maximumFractionDigits: 1 }) }) : t('{{v0}} GB', { v0: Math.round(v).toLocaleString(locale()) })
  const review = o.metrics.review_open + auto.unsure.length
  const attention = [
    review > 0 && <Attention key="review" to="/pruefen" tone="warn" icon={<ClipboardCheck size={20} aria-hidden />}
      title={t('{{v0}} Fälle in «Prüfen»', { v0: review })} text={t('Entscheiden und Treffer wählen')} />,
    ...o.failed_tasks.map(f => <Attention key={f.key} to={href('system', 'aufgaben')} tone="bad" icon={<AlertTriangle size={20} aria-hidden />}
      title={t('{{v0}}: Fehler', { v0: f.name })} text={`${f.message ?? ''} · ${fmtDateTime(f.started)}`} />),
    auto.integrity.damaged.length > 0 && <Attention key="damaged" to={href('bestand', 'schaeden')} tone="warn" icon={<Wrench size={20} aria-hidden />}
      title={t('{{v0}} beschädigte Bücher', { v0: auto.integrity.damaged.length })} text={auto.integrity.damaged.slice(0, 3).map(d => d.title).join(' · ')} />,
    ...low.map(s => <Attention key={s.name} to={href('laden', 'suche')} tone="bad" icon={<HardDrive size={20} aria-hidden />}
      title={t('Wenig Speicher: {{v0}}', { v0: s.name })} text={t('{{v0}} frei, Grenze {{v1}}. Neue Downloads starten nicht.', { v0: gb(s.free_gb), v1: gb(auto.min_free_gb) })} />),
    !!folders?.ready_count && <Attention key="folders" to={href('bibliothek', 'ordner')} tone="warn" icon={<FolderTree size={20} aria-hidden />}
      title={t('{{v0}} Bücher liegen nicht nach dem Ordnerschema', { v0: folders.ready_count.toLocaleString(locale()) })}
      text={t('{{v0}} mit anderem Buchordner, {{v1}} in einem anderen Serien- oder Autorenordner. Unter Bibliothek & Ablage ansehen und mit einem Klick alle verschieben.', { v0: folders.kinds.name.toLocaleString(locale()), v1: folders.kinds.group.toLocaleString(locale()) })} />,
    o.update.available && <Attention key="update" to={o.update.url ?? href('system', 'updates')} tone="accent" icon={<ArrowUpCircle size={20} aria-hidden />}
      title={t('AudioBook Wizarrd {{v0}} ist erschienen', { v0: o.update.latest })}
      text={t('Installiert ist {{v0}}. Zum Aktualisieren das Image neu ziehen und den Container neu starten.', { v0: o.update.current })}
      action={<Button variant="ghost" onClick={async () => { setSkipErr(null); try { await skipUpdate(o.update.latest as string, true); ov.reload(); a.reload() } catch (e) { setSkipErr((e as Error).message) } }}>{t('Überspringen')}</Button>} />,
  ].filter(Boolean)
  return (
    <Page title={t('Übersicht')} subtitle={t('Was ABW gerade tut und was dich braucht.')}>
      <div className="flex flex-col gap-5">
        <FeatureHint />
        <Finder admin />
        <PauseBar a={a} />
        {a.err && <p role="alert" className="text-sm text-bad">{a.err}</p>}
        <GroupLabel>{t('Braucht dich')}</GroupLabel>
        {skipErr && <p role="alert" className="text-sm" style={{ color: 'var(--bad)' }}>{skipErr}</p>}
        {attention.length ? <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">{attention}</div>
          : <p className="flex items-center gap-2 rounded-2xl border border-line bg-surface p-4 text-sm"><CheckCircle2 size={18} aria-hidden style={{ color: 'var(--ok)' }} />{t('Alles in Ordnung. Nichts wartet auf dich.')}</p>}
        <Topics review={review} damaged={auto.integrity.damaged.length} folders={folders?.ready_count ?? 0} />
        {vpn && (
          <>
            <GroupLabel>{t('Netzwerk')}</GroupLabel>
            <VpnOverviewCard />
          </>
        )}
        <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
          <Kpi label={t('Downloads aktiv')} value={o.metrics.downloads_active.toLocaleString(locale())} sub={t('laden oder werden geprüft')} />
          <Kpi label={t('Fällige Bände')} value={auto.due.toLocaleString(locale())} sub={t('{{v0}} im Suchbereich', { v0: auto.open.toLocaleString(locale()) })} />
          <Kpi label={t('Abgelegt, 7 Tage')} value={o.done_week.toLocaleString(locale())} sub={t('{{v0}} Bücher im Bestand', { v0: o.metrics.books_owned.toLocaleString(locale()) })} />
          {tight ? <Kpi label={t('Freier Speicher')} value={gb(tight.free_gb)} bar={tight.total_gb ? 100 - tight.free_gb / tight.total_gb * 100 : undefined} sub={t('{{v0}} von {{v1}}', { v0: tight.name, v1: gb(tight.total_gb) })} />
            : <Kpi label={t('Freier Speicher')} value="–" sub={t('unbekannt')} />}
        </div>
        <GroupLabel>{t('Automatik auf einen Blick')}</GroupLabel>
        <div className="grid grid-cols-1 items-start gap-4 md:grid-cols-2 2xl:grid-cols-3">
          {SWITCHES.map(g => {
            const on = g.items.filter(x => a.auto[x.sw]).length
            return (
              <Card key={g.place}>
                <Row title={<span className="font-semibold">{PLACES[g.place].label}</span>} hint={t('{{v0}} von {{v1}} an', { v0: on, v1: g.items.length })} to={PLACES[g.place].path} />
                {g.items.map(x => {
                  const failed = taskFailed(a.byKey.get(x.task))
                  return (
                    <Row key={x.sw} title={x.label} hint={failed ? <span style={{ color: 'var(--bad)' }}>{t('Letzter Lauf mit Fehler')}</span> : undefined}>
                      <Toggle on={a.auto[x.sw]} paused={a.auto.paused && a.auto[x.sw] && PAUSABLE.has(x.sw)} label={x.label} onChange={v => a.set({ [x.sw]: v })}
                        disabled={x.sw === 'notify' && !a.auto.notify_configured || (x.sw === 'auto_import' || x.sw === 'auto_ebook_upcoming') && !a.auto.import_enabled} />
                    </Row>
                  )
                })}
              </Card>
            )
          })}
          <Card>
            <Row title={<span className="font-semibold">{t('Dienste')}</span>} hint={t('{{v0}} von {{v1}} eingerichtet', { v0: sources.filter(s => s.ok).length, v1: sources.length })} />
            {sources.map(s => (
              <div key={s.key + s.name} className="flex min-h-11 items-center gap-3 border-t border-line px-4 text-sm">
                <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: sourceTone(s) === 'ok' ? 'var(--ok)' : 'var(--faint)' }} aria-hidden />
                <span className="min-w-0 flex-1 truncate">{s.name}</span>
                <span className="text-muted">{s.ok ? t('eingerichtet') : t('nicht eingerichtet')}</span>
              </div>
            ))}
          </Card>
        </div>
      </div>
      <Section title={t('Zuletzt')} hint={<Link to="/pruefen?tab=history" className="text-accent hover:underline">{t('Alle Downloads')}</Link>}>
        <ul className="overflow-hidden rounded-2xl border border-line bg-surface text-sm">
          {o.recent.map(r => {
            const [label, color] = STATE[r.state] ?? [r.state, 'var(--muted)']
            const name = [r.series ?? r.title, r.sequence && t('Band {{v0}}', { v0: r.sequence })].filter(Boolean).join(' · ')
            return (
              <li key={r.id} className="flex flex-wrap items-baseline gap-x-4 gap-y-0.5 border-b border-line px-4 py-2.5 last:border-b-0">
                <span className="tabular w-28 shrink-0 text-faint">{fmtDateTime(r.updated)}</span>
                <span className="w-32 shrink-0 font-semibold" style={{ color }}>{label}</span>
                <span className="min-w-0 flex-1">{r.series_id ? <Link to={`/serie/${r.series_id}`} className="hover:underline">{name}</Link> : name}
                  {r.state === 'failed' && r.error && <span className="text-muted"> · {r.error}</span>}</span>
              </li>
            )
          })}
        </ul>
      </Section>
    </Page>
  )
}
