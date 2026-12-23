import { useState } from 'react'
import { Bell, BellRing } from 'lucide-react'
import { api, useData } from './api'
import { Button, roundBtn, type Look } from './ui'
import { t } from './i18n'

/** Glocke: Serie oder Autor markieren. Zu Markiertem gibt es Benachrichtigungen (neuer Band, erschienen, im Bestand). */
export function FollowButton({ kind, id, look = 'button' }: { kind: 'series' | 'author'; id: string | number; look?: Exclude<Look, 'row'> }) {
  const { data, reload } = useData<{ series: number[]; authors: string[] }>('/follows')
  const [busy, setBusy] = useState(false)
  if (!data) return null
  const on = kind === 'series' ? data.series.includes(Number(id)) : data.authors.includes(String(id))
  const toggle = async () => {
    setBusy(true)
    try { await api('/follow', { method: 'POST', body: JSON.stringify({ kind, key: String(id), on: !on }) }); reload() } finally { setBusy(false) }
  }
  const what = kind === 'series' ? t('dieser Serie') : t('diesem Autor')
  const title = on ? t('Du bekommst Benachrichtigungen zu {{v0}}. Klicken zum Abstellen.', { v0: what }) : t('Benachrichtigungen zu {{v0}} einschalten: neue Bände, erschienene Hörbücher, Neues im Bestand', { v0: what })
  if (look === 'icon') return (
    <button type="button" onClick={toggle} disabled={busy} title={title} aria-label={title} aria-pressed={on} className={roundBtn}>
      {on ? <BellRing size={20} aria-hidden className="text-accent" /> : <Bell size={20} aria-hidden />}
    </button>
  )
  return (
    <Button onClick={toggle} disabled={busy} title={title}>
      {on ? <BellRing size={15} aria-hidden style={{ color: 'var(--accent)' }} /> : <Bell size={15} aria-hidden />}{on ? t('Markiert') : t('Markieren')}
    </Button>
  )
}
