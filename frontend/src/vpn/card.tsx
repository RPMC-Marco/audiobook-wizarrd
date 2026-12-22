import { Link } from 'react-router-dom'
import { Shield } from 'lucide-react'
import { t } from '../i18n'
import { useVpnStatus, type VpnStatus } from './api'

function toneOf(s: VpnStatus | null): { label: string; color: string } {
  if (!s || s.connection === 'unavailable') return { label: t('nicht verfügbar'), color: 'var(--warn)' }
  if (s.connection === 'connected' && s.health === 'healthy') return { label: t('verbunden'), color: 'var(--ok)' }
  if (s.connection === 'disconnected') return { label: t('aus'), color: 'var(--faint)' }
  if (s.connection === 'connecting' || s.connection === 'reconnecting' || s.busy) return { label: t('wechselt'), color: 'var(--load)' }
  return { label: t('Störung'), color: 'var(--bad)' }
}

function line(s: VpnStatus): string {
  const loc = [s.connected?.country, s.connected?.city].filter(Boolean).join(', ')
  const apps = s.apps.length ? s.apps.join(', ') : t('keine')
  const bits = [
    s.public_ip ? t('öffentliche IP {{v0}}', { v0: s.public_ip }) : t('keine öffentliche IP'),
    loc || t('Ort unbekannt'),
    s.routing_mode === 'vpn' ? t('Routing über VPN') : t('normales Internet'),
    t('Anwendungen: {{v0}}', { v0: apps }),
  ]
  return bits.join(' · ')
}

/** Kompakte Karte auf der Verwaltungsübersicht. Nur Information; Öffnen führt zur VPN-Seite. */
export function VpnOverviewCard() {
  const { data } = useVpnStatus(20000)
  const tone = toneOf(data)
  const warn = data && (data.connection === 'unavailable' || data.connection === 'error' || (data.warnings?.length ?? 0) > 0)
  return (
    <Link to="/verwaltung/vpn" className="flex gap-3 rounded-2xl border p-4 hover:bg-surface-2"
      style={warn ? { borderColor: 'color-mix(in srgb, var(--warn) 40%, transparent)', background: 'color-mix(in srgb, var(--warn) 8%, transparent)' }
        : { borderColor: 'var(--line)', background: 'var(--surface)' }}>
      <Shield size={20} aria-hidden className="mt-0.5 shrink-0" style={{ color: tone.color }} />
      <span className="min-w-0">
        <span className="flex flex-wrap items-baseline gap-x-2">
          <span className="font-semibold">{t('VPN')}</span>
          <span className="text-sm font-semibold" style={{ color: tone.color }}>{tone.label}</span>
        </span>
        <span className="mt-0.5 block text-sm text-muted">{data ? line(data) : t('Status wird geladen.')}</span>
        {data?.connection === 'unavailable' && (
          <span className="mt-1 block text-sm" style={{ color: 'var(--warn)' }}>{t('VPN-Schutz steht gerade nicht zur Verfügung.')}</span>
        )}
      </span>
    </Link>
  )
}
