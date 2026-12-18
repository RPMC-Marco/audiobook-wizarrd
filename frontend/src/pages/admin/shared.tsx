import { type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { api, useData } from '../../api'
import { GROUPS, GroupForm, type CfgView, type Group } from '../../Connections'
import { Sheet } from '../../player/ui'
import { ErrorBox, Page, tell } from '../../ui'
import { t } from '../../i18n'
import { BackToAdmin, Stack, SwitchRow, saved, type Tone } from '../../settings/blocks'

export interface Source { key: string; name: string; ok: boolean; hint: string }
export interface AdminUser { id: number; name: string; role: 'admin' | 'user'; created: string; goodreads: boolean; has_password: boolean; abs_user_id: string | null; abs_name: string | null; abs_active: boolean; app_version: string | null; app_seen: string | null; app_old: boolean }
export interface SettingsView { users: AdminUser[]; sources: Source[] }

/** Stand der Dienste und die Zugänge (eine Abfrage für alle Seiten der Verwaltung). */
export const useSettings = () => useData<SettingsView>('/settings', 30000)
export const useCfg = () => useData<CfgView>('/config')

export const sourceTone = (s?: Source): Tone => !s ? 'off' : s.ok ? 'ok' : 'off'
export const sourceHint = (s: Source | undefined, fallback: string) => s ? (s.ok ? s.hint : t('nicht eingerichtet')) : fallback

export const isOn = (v?: string) => ['1', 'true', 'ja', 'yes', 'on'].includes((v ?? '').toLowerCase())

/** Rahmen jeder Seite der Verwaltung: Titel, am Handy zurück zur Verwaltung, Karten in einer Spalte. */
export function AdminFrame({ title, subtitle, actions, children }: { title: string; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <Page title={title} subtitle={subtitle} actions={actions}>
      <BackToAdmin />
      <Stack>{children}</Stack>
    </Page>
  )
}

export function Loading({ title, error, retry }: { title: string; error?: string | null; retry?: () => void }) {
  return <Page title={title}>{error ? <ErrorBox message={error} onRetry={retry} /> : <div className="skeleton h-64 rounded-2xl" />}</Page>
}

/** Blatt mit dem Formular eines Abschnitts der Verbindungen (Zugang, Test, Speichern-Leiste). */
export function GroupSheet({ group, title, omit, onClose, onSaved }: { group: string | Group; title?: string; omit?: string[]; onClose: () => void; onSaved?: () => void }) {
  const cfg = useCfg()
  const g = typeof group === 'string' ? GROUPS.find(x => x.key === group) : group
  if (!g) return null
  return createPortal(
    <Sheet title={title ?? g.title} onClose={onClose} wide>
      {cfg.error && !cfg.data ? <ErrorBox message={cfg.error} onRetry={cfg.reload} />
        : cfg.data ? <GroupForm group={g} cfg={cfg.data} bar bare omit={omit} onSaved={() => { cfg.reload(); onSaved?.() }} />
        : <div className="skeleton h-48 rounded-xl" />}
    </Sheet>, document.body)
}

/** Schalter für einen Wert der Verbindungen (gespeichert wie die Formulare, aber sofort). */
export function ConfigSwitch({ cfg, name, label, hint, onSaved, disabled }: { cfg: CfgView; name: string; label: string; hint?: ReactNode; onSaved: () => void; disabled?: boolean }) {
  const set = async (v: boolean) => {
    try { await api('/config', { method: 'PUT', body: JSON.stringify({ values: { [name]: v ? '1' : '0' } }) }); saved(); onSaved() }
    catch (e) { await tell((e as Error).message) }
  }
  return <SwitchRow label={label} hint={hint} on={isOn(cfg.fields[name]?.value)} onChange={set} disabled={disabled} />
}
