import { useState } from 'react'
import { RefreshCw, Shield } from 'lucide-react'
import { fmtDateTime } from '../../api'
import { t } from '../../i18n'
import { Button } from '../../ui'
import { Card, Pill, Row, selectClass } from '../../settings/blocks'
import { AdminFrame, Loading } from './shared'
import { vpnLocation, vpnOff, vpnOn, vpnReconnect, useVpnStatus, type VpnStatus } from '../../vpn/api'

function connectionTone(s: VpnStatus): 'ok' | 'warn' | 'bad' | 'load' | 'off' {
  if (s.busy || s.connection === 'connecting' || s.connection === 'reconnecting') return 'load'
  if (s.connection === 'connected' && s.health === 'healthy') return 'ok'
  if (s.connection === 'disconnected') return 'off'
  if (s.connection === 'unavailable') return 'warn'
  return 'bad'
}

function connectionLabel(s: VpnStatus): string {
  if (s.busy) return t('läuft …')
  if (s.connection === 'connected') return s.health === 'healthy' ? t('verbunden') : t('verbunden, aber nicht gesund')
  if (s.connection === 'disconnected') return t('getrennt (VPN aus)')
  if (s.connection === 'unavailable') return t('Steuerung nicht erreichbar')
  if (s.connection === 'connecting') return t('verbindet')
  if (s.connection === 'disconnecting') return t('trennt')
  if (s.connection === 'reconnecting') return t('verbindet neu')
  return t('Störung')
}

function place(p: VpnStatus['connected']): string {
  if (!p) return t('unbekannt')
  const loc = [p.country, p.city || p.region].filter(Boolean).join(', ')
  const server = p.server || p.hostname
  return [loc || null, server].filter(Boolean).join(' · ') || t('unbekannt')
}

export default function VpnAdmin() {
  const st = useVpnStatus(12000)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (!st.data) return <Loading title={t('VPN')} error={st.error} retry={st.reload} />
  const s = st.data
  const locked = busy || s.busy
  const run = async (fn: () => Promise<unknown>) => {
    setErr(null); setBusy(true)
    try { await fn(); await st.reload() } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const servers = s.servers.length ? s.servers : [{ id: 'auto', label: t('Automatisch im bevorzugten Ort'), selected: (s.preference?.server || 'auto') === 'auto' }]
  const selected = servers.find(x => x.selected)?.id || s.preference?.server || 'auto'
  return (
    <AdminFrame title={t('VPN')} subtitle={t('On-Demand-Schutz für ausgewählte Anwendungen. AudioBook Wizarrd und der Indexer-Manager bleiben im normalen Internet.')}
      actions={<Button onClick={() => run(() => st.reload())} disabled={locked}><RefreshCw size={15} aria-hidden />{t('Status aktualisieren')}</Button>}>
      <Card title={t('Verbindung')} hint={t('Gewünschter Ort und tatsächlich verbundener Server können sich unterscheiden. Eine neue öffentliche IP nach jedem Neuverbinden ist nicht zugesichert.')}>
        <Row title={t('Status')} hint={s.health !== 'unknown' ? t('Gesundheit: {{v0}}', { v0: s.health }) : undefined}>
          <Pill tone={connectionTone(s)}>{connectionLabel(s)}</Pill>
        </Row>
        <Row title={t('Anbieter')} hint={s.protocol || undefined}><span className="text-sm">{s.provider || '–'}</span></Row>
        <Row title={t('Öffentliche IP')}><span className="tabular text-sm">{s.public_ip || '–'}</span></Row>
        <Row title={t('Verbunden mit')} hint={t('tatsächlicher Ort')}><span className="text-sm">{place(s.connected)}</span></Row>
        <Row title={t('Bevorzugter Ort')} hint={t('gespeicherte Vorgabe')}><span className="text-sm">{place(s.preference)}</span></Row>
        <Row title={t('Kill-Switch')} hint={t('Im VPN-Modus teilen die Anwendungen den Tunnel. Fällt er aus, geht kein Verkehr über das normale Internet.')}>
          <Pill tone={s.kill_switch ? 'ok' : 'off'}>{s.kill_switch ? t('aktiv') : t('nicht aktiv (VPN aus)')}</Pill>
        </Row>
        <Row title={t('Routing')}><span className="text-sm">{s.routing_mode === 'vpn' ? t('über VPN') : s.routing_mode === 'direct' ? t('normales Internet') : '–'}</span></Row>
        <Row title={t('Anwendungen über VPN')}><span className="text-sm">{s.apps.length ? s.apps.join(', ') : t('keine')}</span></Row>
        <Row title={t('Letzte Aktualisierung')}><span className="tabular text-sm">{fmtDateTime(s.updated_at)}</span></Row>
      </Card>
      {(s.error || s.warnings.length > 0 || s.connection === 'unavailable') && (
        <Card title={t('Hinweise')}>
          {s.connection === 'unavailable' && <p className="border-t border-line px-4 py-3 text-sm" style={{ color: 'var(--warn)' }}>{t('VPN-Schutz steht gerade nicht zur Verfügung.')}</p>}
          {s.error && <p role="alert" className="border-t border-line px-4 py-3 text-sm text-bad">{s.error}</p>}
          {s.warnings.map(w => <p key={w} className="border-t border-line px-4 py-3 text-sm" style={{ color: 'var(--warn)' }}>{w}</p>)}
        </Card>
      )}
      <Card title={t('Steuerung')} hint={t('Aus schaltet den Tunnel bewusst ab und stellt die Anwendungen auf das normale Internet. Ein laufender Wechsel lässt sich nicht überlappen.')}>
        <div className="flex flex-wrap gap-2 border-t border-line p-4">
          <Button variant="primary" disabled={locked || s.connection === 'unavailable'} onClick={() => run(vpnOn)}>{t('VPN ein')}</Button>
          <Button disabled={locked || s.connection === 'unavailable'} onClick={() => run(vpnOff)}>{t('VPN aus')}</Button>
          <Button disabled={locked || s.connection === 'unavailable' || s.connection === 'disconnected'} onClick={() => run(vpnReconnect)}>{t('Neu verbinden')}</Button>
        </div>
        {err && <p role="alert" className="border-t border-line px-4 py-2 text-sm text-bad">{err}</p>}
      </Card>
      <Card title={t('Serverwahl')} hint={t('Nur Orte mit geprüften Endpunkten stehen zur Auswahl. Andere Städte des Anbieters sind in dieser Fassung nicht verlässlich hinterlegt.')}>
        <Row title={t('Server im bevorzugten Ort')} hint={t('Automatisch wählt einen aktuell aufgelösten Endpunkt. Eine andere öffentliche IP ist nicht zugesichert.')}>
          <select className={selectClass} disabled={locked} value={selected}
            onChange={e => run(() => vpnLocation({ server: e.target.value }))} aria-label={t('Server im bevorzugten Ort')}>
            {servers.map(x => <option key={x.id} value={x.id}>{x.label}</option>)}
          </select>
        </Row>
      </Card>
      <p className="flex items-start gap-2 px-1 text-sm text-muted">
        <Shield size={16} aria-hidden className="mt-0.5 shrink-0" />
        {t('Zugangsdaten des VPN-Anbieters erscheinen weder hier noch in den Protokollen von AudioBook Wizarrd.')}
      </p>
    </AdminFrame>
  )
}
