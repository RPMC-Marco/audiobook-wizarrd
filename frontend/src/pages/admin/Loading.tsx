import { useState } from 'react'
import { Link } from 'react-router-dom'
import { locale, t } from '../../i18n'
import { UpgradePanel } from '../../Upgrade'
import { CleanupPanel } from '../../Cleanup'
import { Card, FieldRow, More, Need, Row, ServiceRow, SwitchRow, selectClass } from '../../settings/blocks'
import { TaskCard, useAutomation } from '../../settings/automation'
import { href } from '../../settings/registry'
import { PreflightCard } from '../../Preflight'
import { RssCard } from '../../Rss'
import { AdminFrame, GroupSheet, Loading, sourceHint, sourceTone, useCfg, useSettings } from './shared'

const BATCH = [3, 5, 10, 20, 30, 50]
const SPACE = [0, 5, 10, 20, 50, 100]

/** Verwaltung › Suchen & Laden: woher ABW fehlende Bände holt und was danach mit den Downloads passiert. */
export default function LoadingAdmin() {
  const { a, error, retry } = useAutomation()
  const settings = useSettings()
  const cfg = useCfg()
  const [sheet, setSheet] = useState<string | null>(null)
  if (!a) return <Loading title={t('Suchen & Laden')} error={error} retry={retry} />
  const auto = a.auto
  const src = (k: string) => settings.data?.sources.find(s => s.key === k)
  const ebookSrc = src('ebook_torrent')
  const order = cfg.data?.sources ?? []
  const custom = !!cfg.data?.fields.SOURCE_ORDER?.value && cfg.data.fields.SOURCE_ORDER.source !== 'default'
  const plugins = settings.data?.sources.filter(s => s.key === 'plugin') ?? []
  const n = (v: number) => v.toLocaleString(locale())
  const ebookPaused = (on: boolean) => auto.paused && on
  return (
    <AdminFrame title={t('Suchen & Laden')} subtitle={t('Woher ABW fehlende Bände holt und was danach mit den Downloads passiert.')}>
      <TaskCard id="suche" a={a} task="auto" sw="auto_search" title={t('Automatische Suche')}
        info={t('{{v0}} fällig · {{v1}} im Suchbereich · {{v2}} nie gesucht', { v0: n(auto.due), v1: n(auto.open), v2: n(auto.never) })}
        hint={t('Sucht fällige fehlende Bände überwachter Serien und lädt sichere Treffer sofort. Nach erfolgloser Suche wartet ein Band 1, 2, 4, dann 7 Tage.')}>
        <FieldRow label={t('Bände je Lauf')} hint={t('Wie viele fällige Bände ein Lauf höchstens sucht.')} htmlFor="batch">
          <select id="batch" className={selectClass} value={auto.batch} onChange={e => a.set({ batch: Number(e.target.value) })}>
            {[...new Set([...BATCH, auto.batch])].sort((x, y) => x - y).map(v => <option key={v} value={v}>{v}</option>)}
          </select>
        </FieldRow>
        <FieldRow label={t('Mindest-Speicherplatz')} htmlFor="minspace"
          hint={<>{t('Darunter startet kein neuer Download.')} {auto.space.map(s => t('{{v0}}: {{v1}} GB frei', { v0: s.name, v1: s.free_gb.toLocaleString(locale()) })).join(' · ')}</>}>
          <select id="minspace" className={selectClass} value={auto.min_free_gb} onChange={e => a.set({ min_free_gb: Number(e.target.value) })}>
            {[...new Set([...SPACE, auto.min_free_gb])].sort((x, y) => x - y).map(v => <option key={v} value={v}>{v === 0 ? t('aus') : t('{{v0}} GB', { v0: v })}</option>)}
          </select>
        </FieldRow>
      </TaskCard>

      <RssCard a={a} />

      <Card id="quellen" title={t('Quellen und Programme')} hint={t('Ein Tipp öffnet Zugang und Test.')}>
        <ServiceRow tone={sourceTone(src('prowlarr'))} title={t('Prowlarr')} hint={sourceHint(src('prowlarr'), t('Suche nach Hörbüchern und E-Books'))} onClick={() => setSheet('prowlarr')} />
        <ServiceRow tone={sourceTone(src('newznab'))} title={t('Newznab-Indexer')} hint={src('newznab')?.hint ?? t('optional, nicht eingerichtet')} onClick={() => setSheet('newznab')} />
        <ServiceRow tone={sourceTone(src('usenet'))} title={src('usenet')?.name ?? t('Usenet-Download')} hint={sourceHint(src('usenet'), t('Download aus dem Usenet'))} onClick={() => setSheet('sabnzbd')} />
        <ServiceRow tone={sourceTone(src('torrent'))} title={src('torrent')?.name ?? t('Torrent-Download')} hint={sourceHint(src('torrent'), t('Torrent-Suche und Download'))} onClick={() => setSheet('qbit')} />
        {plugins.map(p => <Row key={p.name + p.hint} title={p.name} hint={p.hint}><span className="text-xs text-muted">{p.ok ? t('eingerichtet') : t('nicht eingerichtet')}</span></Row>)}
        <Row title={t('Reihenfolge der Quellen')} onClick={() => setSheet('sources')}
          hint={`${custom ? t('eigene Reihenfolge') : t('Grundreihenfolge')} · ${order.filter(s => s.active).map(s => s.name).join(', ') || t('noch keine Quelle eingerichtet')}`} />
      </Card>

      <PreflightCard />

      <TaskCard id="upgrade" a={a} task="upgrade" sw="auto_upgrade" title={t('Qualitäts-Upgrade')}
        hint={t('Sucht stündlich für bis zu drei Bücher mit schwacher Tonqualität eine bessere Fassung und ersetzt nur, wenn die Prüfung sie eindeutig besser findet.')}>
        <More label={t('Schwelle und Kandidaten')}><UpgradePanel /></More>
      </TaskCard>

      <TaskCard id="ebooks" a={a} task="ebook_auto" title={t('E-Books suchen')} on={auto.auto_ebook || auto.auto_ebook_listening || auto.auto_ebook_upcoming}
        info={ebookSrc && !ebookSrc.ok ? t('Torrent für E-Books nicht eingerichtet') : undefined}
        hint={t('Sucht EPUBs in Stufen, je drei Bücher pro Lauf: gerade gehörte Serien, Wiedergabelisten, schon gehörte Serien, dann alle übrigen Hörbücher. Jedes EPUB wird geprüft und kommt in den Buchordner.')}>
        <SwitchRow label={t('Zu gehörten Serien und Wiedergabelisten')} on={auto.auto_ebook_listening} paused={ebookPaused(auto.auto_ebook_listening)} onChange={v => a.set({ auto_ebook_listening: v })} />
        <SwitchRow label={t('Zu allen übrigen Hörbüchern')} on={auto.auto_ebook} paused={ebookPaused(auto.auto_ebook)} onChange={v => a.set({ auto_ebook: v })} />
        {auto.import_enabled
          ? <SwitchRow label={t('Vorab zu angekündigten Bänden')} on={auto.auto_ebook_upcoming} paused={ebookPaused(auto.auto_ebook_upcoming)} onChange={v => a.set({ auto_ebook_upcoming: v })} />
          : <Need action={<Link to={href('bibliothek', 'ablage')} className="font-semibold text-accent hover:underline">{t('Zur Ablage')}</Link>}>{t('Vorab zu angekündigten Bänden braucht die Ablage in die Bibliothek.')}</Need>}
        <SwitchRow label={t('Melden, wenn ein E-Book abgelegt ist')} on={auto.notify_ebook} onChange={v => a.set({ notify_ebook: v })} />
      </TaskCard>

      <TaskCard id="reste" a={a} task="cleanup" sw="auto_cleanup" title={t('Download-Reste aufräumen')}
        hint={t('Verschiebt Download-Reste von Usenet und Torrent einen Tag nach Abschluss in den Papierkorb der Downloads. Frist und endgültiges Löschen stehen darunter.')}>
        <SwitchRow label={t('Verlauf im Usenet-Programm leeren')} on={a.auto.auto_sab_history} paused={a.auto.paused && a.auto.auto_sab_history}
          hint={t('Entfernt abgelegte, defekte und verworfene Aufträge von ABW stündlich aus dem Verlauf von SABnzbd oder NZBGet, wie Sonarr und Radarr. Nur die Aufträge von ABW, die Dateien bleiben.')}
          onChange={v => a.set({ auto_sab_history: v })} />
        <More label={t('Reste, Papierkorb und Frist')}><CleanupPanel /></More>
      </TaskCard>

      <TaskCard id="eingang" a={a} task="manual_auto" sw="auto_manual_import" title={t('Eingang automatisch übernehmen')}
        hint={t('Übernimmt Ordner aus dem Eingangsordner ohne Klick, wenn sie eindeutig zu einem fehlenden Band passen (Audible-Nummer im Namen, oder Titel und Autor klar vorn) oder als E-Book zu einem Hörbuch im Bestand. Danach laufen Prüfung und Ablage wie bei jedem Download. Ordner, an denen sich noch etwas ändert, warten 15 Minuten. Alles andere bleibt im Handimport.')}>
        <SwitchRow label={t('Originale im Eingang nach dem Import entfernen')} on={a.auto.auto_remove_originals} disabled={!a.auto.import_writable && !a.auto.auto_remove_originals}
          paused={a.auto.paused && a.auto.auto_remove_originals}
          hint={a.auto.import_writable
            ? t('Gilt für den Handimport von Hand und automatisch. Ist das Buch abgelegt und in Audiobookshelf, wandert der Quellordner in den Papierkorb des Eingangs (.abw-papierkorb) und wird mit dessen Frist gelöscht. Nur unveränderte Ordner im Eingang, nie aus den Download-Zielen. Achtung bei Syncthing mit «Senden und Empfangen» und bei Torrents, die aus dem Eingang seeden.')
            : t('Der Eingangsordner ist nur lesend eingebunden. Zum Einschalten in compose.yaml bei /import das «:ro» entfernen.')}
          onChange={v => a.set({ auto_remove_originals: v })} />
      </TaskCard>

      {sheet && <GroupSheet group={sheet} onClose={() => setSheet(null)} onSaved={() => { settings.reload(); cfg.reload() }} />}
    </AdminFrame>
  )
}
