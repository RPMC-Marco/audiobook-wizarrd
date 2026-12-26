import { api, useData } from '../api'

export type VpnConnection = 'connected' | 'disconnected' | 'unavailable' | 'connecting' | 'disconnecting' | 'reconnecting' | 'error'

export interface VpnPlace {
  country?: string
  city?: string
  region?: string
  server?: string
  hostname?: string
  mode?: string
}

export interface VpnServer {
  id: string
  label: string
  selected: boolean
  country?: string | null
  city?: string | null
  hostname?: string | null
}

export interface VpnLocation {
  country: string
  city: string
}

export interface VpnServers {
  servers: VpnServer[]
  locations: VpnLocation[]
  preference: VpnPlace | null
  connected: VpnPlace | null
  limitation?: string | null
}

export interface VpnStatus {
  enabled: boolean
  available: boolean
  busy: boolean
  connection: VpnConnection | string
  health: string
  provider: string | null
  protocol: string | null
  kill_switch: boolean
  routing_mode: string | null
  apps: string[]
  public_ip: string | null
  connected: VpnPlace | null
  preference: VpnPlace | null
  servers: VpnServer[]
  locations?: VpnLocation[]
  updated_at: string | null
  error: string | null
  warnings: string[]
}

export const useVpnStatus = (refreshMs = 15000) => useData<VpnStatus>('/vpn/status', refreshMs)

export const vpnOn = () => api<VpnStatus>('/vpn/on', { method: 'POST' })
export const vpnOff = () => api<VpnStatus>('/vpn/off', { method: 'POST' })
export const vpnReconnect = () => api<VpnStatus>('/vpn/reconnect', { method: 'POST' })
export const vpnLocation = (body: { country?: string; city?: string; server?: string }) =>
  api<VpnStatus>('/vpn/location', { method: 'POST', body: JSON.stringify(body) })
export const vpnServers = (country?: string, city?: string) => {
  const q = new URLSearchParams()
  if (country) q.set('country', country)
  if (city) q.set('city', city)
  const suffix = q.toString() ? `?${q}` : ''
  return api<VpnServers>(`/vpn/servers${suffix}`)
}
