import { useEffect, useMemo, useState } from 'react'
import { RefreshCw, Shield } from 'lucide-react'
import { fmtDateTime } from '../../api'
import { t } from '../../i18n'
import { Button } from '../../ui'
import { Card, Pill, Row, selectClass } from '../../settings/blocks'
import { AdminFrame, Loading } from './shared'
import { vpnLocation, vpnOff, vpnOn, vpnReconnect, vpnServers, useVpnStatus, type VpnLocation, type VpnServer, type VpnStatus } from '../../vpn/api'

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

function unique(values: string[]): string[] {
  return [...new Set(values.filter(Boolean))]
}

export default function VpnAdmin() {
  const st = useVpnStatus(12000)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [locations, setLocations] = useState<VpnLocation[]>([])
  const [servers, setServers] = useState<VpnServer[]>([])
  const [draft, setDraft] = useState<{ country: string; city: string; server: string } | null>(null)
  const [listErr, setListErr] = useState<string | null>(null)
  const prefCountry = st.data?.preference?.country || 'Canada'
  const prefCity = st.data?.preference?.city || 'Toronto'
  const prefServer = st.data?.preference?.server || 'auto'
  const country = draft?.country || prefCountry
  const city = draft?.city || prefCity
  const server = draft?.server || prefServer
  const connection = st.data?.connection

  useEffect(() => {
    if (!connection || connection === 'unavailable') return
    let cancelled = false
    vpnServers(country, city).then(got => {
      if (cancelled) return
      setLocations(got.locations || [])
      setServers(got.servers || [])
      setListErr(null)
    }).catch(e => {
      if (!cancelled) setListErr((e as Error).message)
    })
    return () => { cancelled = true }
  }, [country, city, connection])

  const countries = useMemo(() => unique(locations.map(x => x.country)), [locations])
  const cities = useMemo(() => unique(locations.filter(x => x.country === country).map(x => x.city)), [locations, country])
  const serverChoices = servers.length ? servers : [{ id: 'auto', label: t('Automatisch an diesem Ort'), selected: server === 'auto' }]

  if (!st.data) return <Loading title={t('VPN')} error={st.error} retry={st.reload} />
  const s = st.data
  const locked = busy || s.busy
  const run = async (fn: () => Promise<unknown>) => {
    setErr(null); setBusy(true)
    try { await fn(); setDraft(null); await st.reload() } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const pickCountry = (next: string) => {
    const nextCities = unique(locations.filter(x => x.country === next).map(x => x.city))
    setDraft({ country: next, city: nextCities.includes(city) ? city : (nextCities[0] || next), server: 'auto' })
  }
  const pickCity = (next: string) => {
    setDraft({ country, city: next, server: 'auto' })
  }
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
      <Card title={t('Serverwahl')} hint={t('Land, Stadt und optional ein bestimmter Server. Die Liste kommt aus dem Anbieterkatalog; Adressen werden aktuell aufgelöst.')}>
        <div className="flex flex-col gap-3 border-t border-line p-4">
          <label className="flex min-w-0 flex-col gap-1 text-sm">
            <span className="font-medium">{t('Land')}</span>
            <select className={`${selectClass} w-full`} disabled={locked || s.connection === 'unavailable'} value={countries.includes(country) ? country : (countries[0] || country)}
              onChange={e => pickCountry(e.target.value)} aria-label={t('Land')}>
              {(countries.length ? countries : [country]).map(x => <option key={x} value={x}>{x}</option>)}
            </select>
          </label>
          <label className="flex min-w-0 flex-col gap-1 text-sm">
            <span className="font-medium">{t('Stadt')}</span>
            <select className={`${selectClass} w-full`} disabled={locked || s.connection === 'unavailable'} value={cities.includes(city) ? city : (cities[0] || city)}
              onChange={e => pickCity(e.target.value)} aria-label={t('Stadt')}>
              {(cities.length ? cities : [city]).map(x => <option key={x} value={x}>{x}</option>)}
            </select>
          </label>
          <label className="flex min-w-0 flex-col gap-1 text-sm">
            <span className="font-medium">{t('Server')}</span>
            <span className="text-xs text-muted">{t('Automatisch wählt einen aktuell aufgelösten Endpunkt. Eine andere öffentliche IP ist nicht zugesichert.')}</span>
            <select className={`${selectClass} w-full`} disabled={locked || s.connection === 'unavailable'} value={serverChoices.some(x => x.id === server) ? server : 'auto'}
              onChange={e => setDraft({ country, city, server: e.target.value })} aria-label={t('Server')}>
              {serverChoices.map(x => <option key={x.id} value={x.id}>{x.id === 'auto' ? t('Automatisch an diesem Ort') : x.label}</option>)}
            </select>
          </label>
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" disabled={locked || s.connection === 'unavailable'}
              onClick={() => run(() => vpnLocation({ country, city, server }))}>{t('Ort übernehmen')}</Button>
          </div>
          {listErr && <p role="alert" className="text-sm text-bad">{listErr}</p>}
        </div>
      </Card>
      <p className="flex items-start gap-2 px-1 text-sm text-muted">
        <Shield size={16} aria-hidden className="mt-0.5 shrink-0" />
        {t('Zugangsdaten des VPN-Anbieters erscheinen weder hier noch in den Protokollen von AudioBook Wizarrd.')}
      </p>
    </AdminFrame>
  )
}
